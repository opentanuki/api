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


def stage(output, contract, state, old, files, tables, stats, changes, inputs, update, now):
    prefix = "." + output.name + "-build-"
    old_root = output.resolve() if output.is_symlink() else None
    output.parent.mkdir(parents=True, exist_ok=True)
    root = Path(tempfile.mkdtemp(dir=output.parent, prefix=prefix))
    link = output.parent / ("." + uuid.uuid4().hex)
    try:
        attrs = dict(update=update, previous_update=state.get("update"), generated_at=now.isoformat())
        refresh = [p for p, v in files.items() if v != old.get(p)]
        for path, data in files.items():
            write(root, path, encode(data))
        for path, source in tables.items():
            write(root, path, source.read_bytes())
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
        doc = contract.check("snapshot", dict(update=update, files=files))
        raw = gzip.compress(encode(doc), compresslevel=5, mtime=0)
        path = f"snapshots/{update}/catalogue.json.gz"
        write(root, path, raw)
        manifest = dict(**inputs, **attrs, api_version="1.0.0", publication_policy="lean-verified",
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
