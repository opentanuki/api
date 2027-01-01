"""Stage a publication under a lock and atomically switch the public symlink.

The generator keeps two trees beside the symlink: the live tree and a spare
that holds the publication before it. A new publication brings the spare up
to date by touching only the paths that changed in the last two publications,
then switches the symlink, so the spare becomes live and the old live tree
becomes the next spare. Unchanged files are shared between the trees as hard
links and are never read or rewritten. Without a usable spare, for example on
the first publication or after an audit, the tree is staged afresh.

The snapshot remains one gzip member holding the whole catalogue. Its deflate
stream is a sequence of independently compressed segments, each covering a
fixed run of paths, so a publication recompresses only the segments with a
changed file and copies the others from the previous snapshot.
"""
from contextlib import contextmanager
from datetime import datetime, timedelta
import fcntl
import gzip
import hashlib
import os
from pathlib import Path
import shutil
import struct
import tempfile
import uuid
import zlib

from .common import decode, digest, encode, inside, require
from .schemas import VERSION
from .state import Output, fingerprint

HEADER = b"\x1f\x8b\x08\x00\x00\x00\x00\x00\x00\xff"
SEGMENT = 64  # Expected number of files per compressed segment.
LEVEL = 5
CRC = 0xedb88320


def load_state(out):
    """Read the current manifest and the complete verified snapshot. Used for audits and recovery."""
    if not out.exists():
        return {}, {}
    manifest = decode((out / "manifest.json").read_bytes())
    snap = manifest["snapshot"]
    raw = inside(out, snap["url"]).read_bytes()
    require(len(raw) == snap["size_bytes"] and digest(raw) == snap["sha256"], "Corrupt previous snapshot")
    state = decode(gzip.decompress(raw))
    require(state["update"] == manifest["update"], "Stale snapshot")
    return manifest, state["files"]


@contextmanager
def locked(output):
    output.parent.mkdir(parents=True, exist_ok=True)
    with (output.parent / ("." + output.name + ".lock")).open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        require(output.is_symlink() or not output.exists(), f"{output} must be absent or a generated symlink")
        yield


def journal(output):
    """Paths changed in the live tree between publications, such as standalone leaderboards."""
    return output.parent / ("." + output.name + ".journal")


def record_change(output, path):
    """Note an out-of-band change to the live tree. Call while holding the publisher lock."""
    with journal(output).open("a") as stream:
        stream.write(path + "\n")


def _multiply(a, b):
    """Multiply two CRC-32 polynomials modulo the generator, as zlib's crc32_combine does."""
    m, p = 1 << 31, 0
    while True:
        if a & m:
            p ^= b
            if not a & (m - 1):
                return p
        m >>= 1
        b = (b >> 1) ^ CRC if b & 1 else b >> 1


_POWERS = [1 << 30]
for _ in range(31):
    _POWERS.append(_multiply(_POWERS[-1], _POWERS[-1]))


def crc32_combine(crc1, crc2, length2):
    """The CRC-32 of A + B from the CRC-32 of A, the CRC-32 of B and the length of B."""
    p, k, n = 1 << 31, 3, length2
    while n:
        if n & 1:
            p = _multiply(_POWERS[k & 31], p)
        n >>= 1
        k += 1
    return _multiply(p, crc1) ^ crc2


def _deflate(raw, final=False):
    stream = zlib.compressobj(LEVEL, zlib.DEFLATED, -15)
    return stream.compress(raw) + stream.flush(zlib.Z_FINISH if final else zlib.Z_FULL_FLUSH)


def _anchor(path):
    return int.from_bytes(hashlib.blake2b(path.encode(), digest_size=8).digest(), "big") % SEGMENT == 0


def segments(paths):
    """Split sorted paths into runs that start at anchor paths, so an edit elsewhere keeps a run intact."""
    runs = []
    for path in paths:
        if not runs or _anchor(path):
            runs.append([path])
        else:
            runs[-1].append(path)
    return runs


def write_snapshot(dest, update, outputs, content, previous, old_segments, code):
    """Write the gzip snapshot of all files, reusing unchanged segments of the previous snapshot.

    `content(path)` returns the bytes of one file. The decompressed snapshot is
    the canonical JSON object with `files` and `update`, byte for byte.
    """
    old = {row[0]: row[1:] for row in old_segments}
    sha = hashlib.sha256()
    rows = []
    source = previous.open("rb") if previous is not None and previous.is_file() else None
    try:
        with dest.open("xb") as stream:
            def put(raw):
                stream.write(raw)
                sha.update(raw)

            put(HEADER)
            head = b'{"files":{'
            put(_deflate(head))
            crc, total = zlib.crc32(head), len(head)
            for i, run in enumerate(segments(sorted(outputs))):
                ident = fingerprint(code, i == 0, [[p, outputs[p].sha256] for p in run])
                hit = old.get(ident) if source else None
                if hit:
                    offset, length, part_crc, size, check = hit
                    source.seek(offset)
                    seg = source.read(length)
                    require(hashlib.blake2b(seg, digest_size=16).hexdigest() == check, "Corrupt snapshot segment")
                else:
                    raw = (b"," if i else b"") + b",".join(encode(p) + b":" + content(p) for p in run)
                    seg, part_crc, size = _deflate(raw), zlib.crc32(raw), len(raw)
                rows.append((ident, stream.tell(), len(seg), part_crc, size,
                             hashlib.blake2b(seg, digest_size=16).hexdigest()))
                put(seg)
                crc, total = crc32_combine(crc, part_crc, size), total + size
            tail = b'},"update":' + encode(update) + b"}"
            put(_deflate(tail, final=True))
            crc, total = crc32_combine(crc, zlib.crc32(tail), len(tail)), total + len(tail)
            put(struct.pack("<II", crc, total & 0xffffffff))
            size = stream.tell()
    finally:
        if source:
            source.close()
    return size, sha.hexdigest(), rows


LIVE = object()  # The path keeps the bytes of the live tree.


def _safe(path):
    relative = Path(path)
    require(not relative.is_absolute() and ".." not in relative.parts and relative.parts, f"Unsafe path {path}")
    return relative


def _put(root, path, source, live_root, made):
    """Place one path in a staging tree, replacing whatever is there."""
    dest = root / _safe(path)
    parent = dest.parent
    if parent not in made:
        parent.mkdir(parents=True, exist_ok=True)
        made.add(parent)
    tmp = parent / (".tmp-" + uuid.uuid4().hex)
    if source is LIVE:
        origin = live_root / path
        require(not origin.is_symlink() and origin.is_file(), f"Missing live file {path}")
        try:
            os.link(origin, tmp)
        except OSError:
            shutil.copyfile(origin, tmp)
    elif isinstance(source, Path):
        shutil.copyfile(source, tmp)
    else:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o666)
        with os.fdopen(fd, "wb") as stream:
            stream.write(source)
    os.replace(tmp, dest)


def _drop(root, path):
    dest = root / _safe(path)
    dest.unlink(missing_ok=True)
    parent = dest.parent
    while parent != root and parent.is_dir() and not any(parent.iterdir()):
        parent.rmdir()
        parent = parent.parent


def _same(live_root, path, source):
    """In an audit, keep sharing a file whose bytes did not change."""
    origin = live_root / path
    try:
        if origin.is_symlink() or not origin.is_file():
            return False
        if isinstance(source, Path):
            return origin.stat().st_size == source.stat().st_size and origin.read_bytes() == source.read_bytes()
        return origin.stat().st_size == len(source) and origin.read_bytes() == source
    except OSError:
        return False


def _walk(root):
    for folder, _, names in os.walk(root):
        for name in names:
            yield (Path(folder) / name).relative_to(root).as_posix()


def stage(output, contract, previous, result, inputs, update, now, state, saved, *, signer=None):
    """Publish one update and return its manifest.

    `result` comes from publish.build. `saved` holds the state values to store
    with this publication: `meta` (code digests, policy and native receipts),
    `passed_rows` and `passed_removed`. The state commits only after the switch.
    """
    prefix = "." + output.name + "-build-"
    live_root = output.resolve() if output.is_symlink() else None
    full = result.full or live_root is None
    prior = {} if full else state.outputs()
    attrs = dict(update=update, previous_update=previous.get("update"), generated_at=now.isoformat())

    require(signer or "sequence" not in previous, "Refusing to replace a signed publication without a key")
    if signer:
        attrs_signed = signer.boards(result, previous, prior, live_root, now)
    # Every path of the new tree, with LIVE for unchanged files.
    tree = {}
    for path, info in result.outputs.items():
        tree[path] = result.writes.get(path, LIVE)
    for path, (source, _) in result.tables.items():
        tree[path] = source if path in result.table_writes else LIVE
    for path in result.leaders:
        tree[path] = result.leader_writes.get(path, LIVE)

    log = dict(**attrs, **result.changes, refresh=result.refresh, remove=result.remove)
    tree[f"changes/{update}.json"] = encode(contract.check("change", log))
    updates = [update]
    stamps = {update: attrs["generated_at"]}
    if previous:
        known = {} if full else state.history()
        history = decode((output / "changes.json").read_bytes())
        require(history["updates"][0] == previous["update"], "History does not match previous update")
        replaced = now
        for uid in history["updates"]:
            path = f"changes/{uid}.json"
            stamp = known.get(uid) or decode(inside(output, path).read_bytes())["generated_at"]
            published = datetime.fromisoformat(stamp)
            if now - published > timedelta(days=90):
                break
            updates.append(uid)
            stamps[uid] = stamp
            tree[path] = LIVE
            # On Pages only the current and immediately preceding snapshots
            # travel with the site. Older signed snapshots have a Release URL.
            if now - replaced <= timedelta(days=1) and (not signer or uid == previous["update"]):
                snap = f"snapshots/{uid}/catalogue.json.gz"
                if (output / snap).is_file():
                    tree[snap] = LIVE
            replaced = published
    tree["changes.json"] = encode(contract.check("changes", dict(update=update, updates=updates)))

    if result.full:
        contract.check("snapshot", dict(update=update, files=result.docs))
    else:
        contract.check("snapshot", dict(update=update, files={p: result.docs[p] for p in result.refresh}))
    snapshot = f"snapshots/{update}/catalogue.json.gz"

    def content(path):
        if path in result.writes:
            return result.writes[path]
        raw = inside(live_root, path).read_bytes()
        info = result.outputs[path]
        require(len(raw) == info.size and digest(raw) == info.sha256, f"Published file differs: {path}")
        return raw

    previous_snapshot = (live_root / previous["snapshot"]["url"]) if previous and not full else None
    old_segments = [] if full or not state.meta.get("codes") else state.segments()

    # Choose the staging tree: the spare when it holds the publication before the live one.
    spare_name = state.meta.get("spare")
    spare = output.parent / spare_name if spare_name else None
    usable = (not full and spare is not None and spare.is_dir() and not spare.is_symlink()
              and spare != live_root and spare.name.startswith(prefix) and state.meta.get("spare_clean")
              and state.meta.get("spare_update") == previous.get("previous_update"))
    changed_live = set()
    if journal(output).exists():
        changed_live = {line for line in journal(output).read_text().splitlines() if line}
    obsolete = []
    if usable:
        root = spare
        state.begin()
        state.set_meta("spare_clean", False)
        state.commit()
        touched = state.delta() | changed_live
    else:
        root = Path(tempfile.mkdtemp(dir=output.parent, prefix=prefix))
        if spare is not None and spare.is_dir() and spare != live_root and spare.name.startswith(prefix):
            obsolete.append(spare)
        touched = None
    link = output.parent / ("." + uuid.uuid4().hex)
    try:
        made = set()
        if full and live_root is not None:
            # An audit compares every file with the live tree, so unchanged files stay shared.
            live_paths = set(_walk(live_root))
            delta = set(live_paths - tree.keys())
            for path, source in tree.items():
                if source is not LIVE and _same(live_root, path, source):
                    source = LIVE
                if source is not LIVE:
                    delta.add(path)
                _put(root, path, source, live_root, made)
        else:
            live_paths = set(prior) | {"manifest.json"}
            delta = {p for p, source in tree.items() if source is not LIVE} | (live_paths - tree.keys())
            delta |= {p for p in tree if p not in live_paths}
            apply = tree.keys() if touched is None else (touched | delta | changed_live)
            for path in sorted(apply):
                if path == snapshot or path == "manifest.json":
                    continue
                if path in tree:
                    _put(root, path, tree[path], live_root, made)
                elif touched is not None:
                    _drop(root, path)
        delta |= changed_live
        dest = root / snapshot
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.unlink(missing_ok=True)
        size, sha, seg_rows = write_snapshot(dest, update, result.outputs, content, previous_snapshot,
                                             old_segments, saved["meta"]["codes"]["snapshot"])
        manifest = dict(**inputs, **attrs, api_version=VERSION, publication_policy="lean-verified",
                        statistics=result.stats, snapshot=dict(url=snapshot, size_bytes=size, sha256=sha))
        if signer:
            manifest.update(attrs_signed)
            manifest["snapshot"]["archive_url"] = (
                "https://github.com/opentanuki/api/releases/download/v1-publication-state/"
                f"snapshot-{update}.json.gz")
        manifest_raw = encode(contract.check("manifest", manifest))
        _put(root, "manifest.json", manifest_raw, live_root, made)
        delta |= {snapshot, "manifest.json"}
        if signer:
            signed = encode(signer.envelope(manifest_raw))
            _put(root, "manifest.signed.json", signed, live_root, made)
            delta.add("manifest.signed.json")
        root.chmod(0o755)
        link.symlink_to(root.name, target_is_directory=True)
        os.replace(link, output)
    except BaseException:
        link.unlink(missing_ok=True)
        if not usable:
            shutil.rmtree(root, ignore_errors=True)
        raise

    # Record the new publication. A failure here leaves a state that no longer matches the
    # manifest, so the next publication rebuilds from the verified snapshot.
    extra = {p: Output("extra", "", 0) for p in tree if p.startswith(("changes", "snapshots/"))}
    extra[snapshot] = Output("extra", sha, size)
    extra["manifest.json"] = Output("extra", digest(manifest_raw), len(manifest_raw))
    if signer:
        extra["manifest.signed.json"] = Output("extra", digest(signed), len(signed))
    state.begin()
    if full:
        state.reset()
    rows = {p: o for p, o in result.outputs.items() if full or prior.get(p) != o}
    rows.update({p: Output("table", "", 0, fp=sha_) for p, (_, sha_) in result.tables.items()
                 if full or p in result.table_writes or p not in prior})
    rows.update({p: o for p, o in result.leaders.items() if full or prior.get(p) != o})
    rows.update({p: o for p, o in extra.items() if full or prior.get(p) != o})
    state.put_outputs(rows, () if full else set(prior) - tree.keys() - extra.keys())
    state.put_records(result.rows, () if full else result.removed_rows)
    state.put_passed(saved["passed_rows"], () if full else saved["passed_removed"])
    state.put_segments(seg_rows)
    state.put_history({u: stamps[u] for u in updates}, () if full else set(state.history()) - set(updates))
    state.put_delta(delta)
    for key, value in saved["meta"].items():
        if state.meta.get(key) != value:
            state.set_meta(key, value)
    state.set_meta("manifest", digest(encode(manifest)))
    state.set_meta("live", root.name)
    state.set_meta("spare", live_root.name if live_root and live_root.name.startswith(prefix) else None)
    state.set_meta("spare_update", previous.get("update"))
    state.set_meta("spare_clean", True)
    state.commit()
    journal(output).unlink(missing_ok=True)
    for folder in obsolete:
        shutil.rmtree(folder, ignore_errors=True)
    return manifest
