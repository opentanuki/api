"""Transport the active static tree and two trusted checkpoints between disposable jobs."""
from base64 import b64decode
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from generator.common import decode, digest, encode, require
from generator.incremental import state_path

CONTEXT = b"opentanuki/api v1 Actions checkpoint"
MAX_RELEASE = (2 << 30) - 1
MAX_PAGES = 990_000_000


def cipher(key, salt):
    secret = HKDF(algorithm=hashes.SHA256(), length=32, salt=salt, info=CONTEXT).derive(
        key.private_bytes_raw())
    return AESGCM(secret)


def open_cursor(signer, envelope):
    require(envelope["key_id"] == signer.id, "Unexpected checkpoint key")
    data = b64decode(envelope["payload"], validate=True)
    signer.key.public_key().verify(b64decode(envelope["signature"], validate=True), data)
    return decode(data)


def seal(work, dest, signer, cursor):
    """Pack an explicit allowlist. Never archive signing keys, native assets or stale trees."""
    out = work / "web/v1"
    cache = work / "validation.sqlite3"
    state = state_path(out, cache)
    manifest = decode((out / "manifest.json").read_bytes())
    require(manifest["update"] == cursor["update"], "Checkpoint out of sync")
    with TemporaryDirectory(dir=work) as temp:
        archive = Path(temp) / "state.tar.zst"
        subprocess.run(["tar", "-ch", "--hard-dereference", "--zstd", "-f", archive, "--",
                        "validation.sqlite3", state.name, "inventory.json", "web/v1"], cwd=work, check=True)
        require(archive.stat().st_size < MAX_RELEASE - 64, "Checkpoint exceeds Release asset limit")
        salt, nonce = os.urandom(32), os.urandom(12)
        encrypted = cipher(signer.key, salt).encrypt(nonce, archive.read_bytes(), CONTEXT)
    raw = salt + nonce + encrypted
    dest.write_bytes(raw)
    print("Encrypted checkpoint bytes", len(raw), flush=True)
    return signer.envelope(encode(dict(cursor, sha256=digest(raw))))


def restore(work, src, signer, envelope):
    """Verify the signature, ciphertext and authentication tag before extracting any file."""
    cursor = open_cursor(signer, envelope)
    raw = src.read_bytes()
    require(digest(raw) == cursor["sha256"], "Invalid checkpoint digest")
    data = cipher(signer.key, raw[:32]).decrypt(raw[32:44], raw[44:], CONTEXT)
    require(not work.exists(), "Restore into an empty workspace")
    work.mkdir(mode=0o700, parents=True)
    subprocess.run(["tar", "--no-same-owner", "--zstd", "-xf", "-"], cwd=work, input=data, check=True)
    out = work / "web/v1"
    cache = work / "validation.sqlite3"
    db, = work.glob("publication-*.sqlite3")
    db.rename(state_path(out, cache))
    require(cache.is_file() and (work / "inventory.json").is_file(), "Incomplete checkpoint")
    manifest = decode((out / "manifest.json").read_bytes())
    require(manifest["update"] == cursor["update"] and manifest["sequence"] == cursor["sequence"],
            "Checkpoint does not match its cursor")
    # Only the active tree travels. The generator can reconstruct a spare via hard links.
    out.rename(out.parent / ".v1-build-restored")
    out.symlink_to(".v1-build-restored", target_is_directory=True)
    return cursor


def pages(work, destination):
    """Materialize an ordinary, link-free Pages tree, separately from the private state."""
    src = (work / "web/v1").resolve(strict=True)
    require((src / "manifest.signed.json").is_file(), "Missing signed manifest")
    destination.mkdir(parents=True, exist_ok=False)
    # GitHub Pages accepts a complete tree. Never include a checkpoint or a native library.
    size = 0
    for base, dirs, files in os.walk(src):
        for name in dirs + files:
            path = Path(base) / name
            require(not path.is_symlink() and not name.startswith(".")
                    and path.suffix not in {".sqlite3", ".so", ".pem"}, "Invalid Pages entry")
            if path.is_file():
                size += path.stat().st_size
    print("Static Pages bytes", size, flush=True)
    require(size <= MAX_PAGES, "Pages size limit. Nothing was deployed.")
    subprocess.run(["cp", "-R", "--", src, destination / "v1"], check=True)
