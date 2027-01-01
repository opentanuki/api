"""Generate a signed v1 Pages artifact without running native builds in the signing job."""
from pathlib import Path
import subprocess
import sys

from generator.common import decode, encode, require
from signing.keys import load_private, public_base64
from signing.publication import Signer
from .queue import collect, git
from .state import restore

ROOT = Path(__file__).resolve().parents[1]
REPOS = ("database", "kernels", "proof-graphs")
KEY_ID = "ot-v1-a"


def identity(pem):
    public = public_base64(load_private(pem))
    trust = dict(keys={KEY_ID: public}, revocations=dict(keys=[], artifacts=[]))
    return Signer(KEY_ID, pem, trust), trust


def publish(root, work, selection, builds, pem, prior=None, sealed=None):
    signer, trust = identity(pem)
    heads = {name: git(root / name, "rev-parse", "HEAD") for name in REPOS}
    require(heads == selection["heads"], "Build inputs changed")
    if prior is None:
        require(selection["previous"] is None and sealed is None, "Missing previous state")
        work.mkdir(mode=0o700, parents=True)
        inventory = dict(artifacts=[], reports=[])
    else:
        previous = restore(work, sealed, signer, prior)
        require(previous["update"] == selection["previous"], "Stale selection")
        inventory = decode((work / "inventory.json").read_bytes())
    assets = work / "assets"
    new = collect(root, selection, builds, signer, assets)
    inventory["artifacts"].extend(new)
    index = work / "inventory.json"
    index.write_bytes(encode(inventory))
    policy = work / "trust.json"
    policy.write_bytes(encode(trust))
    out = work / "web/v1"
    cmd = [sys.executable, "-m", "generator", "--output", out, "--cache", work / "validation.sqlite3",
           "--trust", policy, "--signing-key", pem, "--key-id", signer.id, "--inventory", index,
           "--append-only" if prior is not None else "--full"]
    for name in REPOS:
        cmd.extend(["--" + name, root / name])
    subprocess.run(cmd, cwd=ROOT, check=True)
    manifest = decode((out / "manifest.json").read_bytes())
    print("Published", len(new), "new libraries. Total", len(inventory["artifacts"]), flush=True)
    cursor = {k: selection[k] for k in ("heads", "pending", "failed", "unsupported")}
    cursor.update({k: manifest[k] for k in ("update", "sequence", "renew_after", "api_revision")})
    cursor["generation"] = (previous["generation"] if prior else 0) + 1
    return cursor
