"""Stage a complete site under a lock and atomically switch the public symlink."""
import fcntl
import gzip
import os
import shutil
import tempfile
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .leaders import project
from .schemas import VERSION
from .common import decode, digest, encode, inside, require


def load_state(out):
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


def write(root, path, raw):
    dest = root / path
    require(dest.resolve().is_relative_to(root.resolve()), f"Unsafe path {path}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(raw)


def stage(output, contract, state, old, files, tables, stats, changes, inputs, update, now, *,
          incremental=False, leader_delta=None):
    prefix = "." + output.name + "-build-"
    old_root = output.resolve() if output.is_symlink() else None
    output.parent.mkdir(parents=True, exist_ok=True)
    root = Path(tempfile.mkdtemp(dir=output.parent, prefix=prefix))
    link = output.parent / ("." + uuid.uuid4().hex)

    parents = set()

    def stage_file(path, raw):
        # Never rewrite a linked file. A corrupt/missing loose copy can be
        # reconstructed from the verified snapshot without trusting its bytes.
        relative = Path(path)
        require(not relative.is_absolute() and ".." not in relative.parts, f"Unsafe path {path}")
        dest = root / relative
        if relative.parent not in parents:
            dest.parent.mkdir(parents=True, exist_ok=True)
            if old_root:
                require((old_root / relative.parent).resolve().is_relative_to(old_root), f"Unsafe path {path}")
            parents.add(relative.parent)
        if old_root:
            source = old_root / relative
            if not source.is_symlink() and source.is_file() and source.read_bytes() == raw:
                try:
                    os.link(source, dest)
                    return
                except FileExistsError:
                    raise
                except OSError:
                    pass
        with dest.open("xb") as stream:
            stream.write(raw)

    try:
        attrs = dict(update=update, previous_update=state.get("update"), generated_at=now.isoformat())
        refresh = [p for p, v in files.items() if v != old.get(p)]
        for path, data in files.items():
            stage_file(path, encode(data))
        # Leaders are a separately refreshable projection outside the immutable snapshot.
        for path, kernels in files.items():
            if not (path.startswith("maps/") and path.endswith("/kernels.json")):
                continue
            base = path.removesuffix("kernels.json")
            target = base + "leaders.json"
            before = None
            if leader_delta is not None and path in old:
                source = inside(old_root, target)
                if kernels == old[path] and not leader_delta.get(kernels["map"]):
                    try:
                        os.link(source, root / target)
                    except OSError:
                        shutil.copyfile(source, root / target)
                    continue
                before = decode(source.read_bytes())
                require(before["selection_id"] == old[path]["selection_id"], "Stale leaderboard")
            rows = (leader_delta.get(kernels["map"], []) if before else
                    files[base + "performance.json"]["measurements"])
            board = project(kernels, rows, before)
            if not before:
                contract.check("leaders", board)
            stage_file(target, encode(board))
        for path, source in tables.items():
            stage_file(path, source.read_bytes())
        log = dict(**attrs, **changes, refresh=sorted(refresh), remove=sorted(old.keys() - files.keys()))
        write(root, f"changes/{update}.json", encode(contract.check("change", log)))
        updates = [update]
        replaced = now
        if state:
            history = decode((output / "changes.json").read_bytes())
            require(history["updates"][0] == state["update"], "History does not match previous update")
            for uid in history["updates"]:
                path = f"changes/{uid}.json"
                entry = decode(inside(output, path).read_bytes())
                published = datetime.fromisoformat(entry["generated_at"])
                if now - published > timedelta(days=90):
                    break
                updates.append(uid)
                write(root, path, encode(contract.check("change", entry)))
                if now - replaced <= timedelta(days=1):
                    path = f"snapshots/{uid}/catalogue.json.gz"
                    if (output / path).is_file():
                        write(root, path, inside(output, path).read_bytes())
                replaced = published
        history = contract.check("changes", dict(update=update, updates=updates))
        write(root, "changes.json", encode(history))
        doc = dict(update=update, files=files)
        if incremental:
            # The snapshot schema checks the envelope and each file independently.
            contract.check("snapshot", dict(update=update, files={path: files[path] for path in refresh}))
        else:
            contract.check("snapshot", doc)
        raw = gzip.compress(encode(doc), compresslevel=5, mtime=0)
        path = f"snapshots/{update}/catalogue.json.gz"
        write(root, path, raw)
        manifest = dict(**inputs, **attrs, api_version=VERSION, publication_policy="lean-verified",
                        statistics=stats, snapshot=dict(url=path, size_bytes=len(raw), sha256=digest(raw)))
        write(root, "manifest.json", encode(contract.check("manifest", manifest)))
        root.chmod(0o755)
        link.symlink_to(root.name, target_is_directory=True)
        os.replace(link, output)
    except BaseException:
        link.unlink(missing_ok=True)
        shutil.rmtree(root)
        raise
    if old_root and old_root.parent == root.parent and old_root.name.startswith(prefix):
        shutil.rmtree(old_root)
    return manifest
