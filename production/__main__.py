"""Single-writer v1 publisher on persistent Linux storage. See PRODUCTION.md."""
import argparse
from base64 import b64decode
from datetime import datetime, timezone
import fcntl
import os
from pathlib import Path
import platform
import re
import subprocess
import sys
from tempfile import NamedTemporaryFile

import yaml

from generator.common import decode, digest, encode, inside, pinned, require
from generator.incremental import state_path
from generator.schemas import Contract
from signing.publication import Signer
from .build import library

ROOT = Path(__file__).resolve().parents[1]
REPOS = ("database", "proof-graphs", "kernels")


def write(path, raw):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        tmp.write(raw)
        tmp.flush()
        os.fsync(tmp.fileno())
    os.replace(tmp.name, path)


def git(repo, *args):
    return subprocess.check_output(["git", *args], cwd=repo, text=True).strip()


def additions(repo, old, new):
    """Read only new implementation manifests, never all the old YAML files."""
    if old == new:
        return []
    if old:
        require(pinned(old), "Invalid queue cursor")
        subprocess.run(["git", "merge-base", "--is-ancestor", old, new], cwd=repo, check=True)
        paths = git(repo, "diff", "--name-only", "--no-renames", "--diff-filter=A", old, new, "--", "kernels")
    else:
        paths = git(repo, "ls-tree", "-r", "--name-only", new, "--", "kernels")
    return [p.removesuffix("/implementation.yml") for p in paths.splitlines()
            if re.fullmatch(r"kernels/[^/]+/[^/]+/implementation.yml", p)]


def enqueue(repo, queue, head):
    new = []
    for path in additions(repo, queue["head"], head):
        m = yaml.safe_load(inside(repo, path + "/implementation.yml").read_bytes())
        require(re.fullmatch(r"I[0-9]{6,}", m["id"]), "Unexpected implementation ID")
        if m["abi_version"] != 3 or m["layout"] != "row-major" or not set(m["symbols"]) <= {"float32", "float64"}:
            queue["unsupported"][m["id"]] = path
            continue
        new.append([m["id"], path])
    # Put fresh arrivals ahead of an initial backfill, with quaternions first.
    new.sort(key=lambda item: (item[1].split("/")[1] != "quaternion-multiplication", item[0]))
    queue["pending"] = new + queue["pending"]
    queue["head"] = head


def build_one(repo, out, folder, iid, directory, signer, jobs, contract):
    manifest = yaml.safe_load(inside(repo, directory + "/implementation.yml").read_bytes())
    require(manifest["id"] == iid and not manifest.get("placeholder_references"), "Invalid build selection")
    revisions = set()
    for v in manifest["variants"].values():
        kid = v["kernel"]
        require(re.fullmatch("K[0-9]{6,}", kid), "Bad kernel ID")
        k = decode(inside(out, f"kernels/{kid}.json").read_bytes())
        require(k["id"] == kid and k["implementation"] == iid and not k["_meta"].get("retired")
                and k["source"]["path"] == directory + "/" + v["source"], "Unpublished kernel")
        require(k["_meta"]["algorithm"] == manifest["algorithm"] and k["circuit"] == manifest["circuit"],
                "Withheld native candidate. Reconcile the algorithm and circuit before building.")
        revisions.add(k["source"]["revision"])
    require(len(revisions) == 1, "Mixed source revisions for " + iid)
    raw, descriptor, report = library(repo, directory, manifest, revisions.pop(), jobs)
    contract.check("descriptor", descriptor)
    sha = digest(raw)
    require(sha == descriptor["sha256"], "Library changed after testing")
    report = encode(dict(report, artifact=sha))
    file, check = f"assets/{sha}.so", f"checks/{digest(report)}.json"
    write(folder / file, raw)
    write(folder / check, report)
    return dict(file=file, envelope=signer.envelope(encode(descriptor)),
                check=dict(file=check, sha256=digest(report)))


def run(args, folder, out):
    key, trust = folder / "publisher.pem", folder / "trust.json"
    signer = Signer(args.key_id, key, decode(trust.read_bytes()))
    repos = {n: args.sources / n for n in REPOS}
    if args.fetch:
        for name, repo in repos.items():
            require(git(repo, "remote", "get-url", "origin").removesuffix(".git") ==
                    f"https://github.com/opentanuki/{name}", "Unexpected remote")
            require(not git(repo, "status", "--porcelain"), "Uncommitted changes in " + name)
            subprocess.run(["git", "fetch", "--no-tags", "origin", "main"], cwd=repo, check=True)
            subprocess.run(["git", "merge", "--ff-only", "FETCH_HEAD"], cwd=repo, check=True)
            require(git(repo, "rev-parse", "HEAD") == git(repo, "rev-parse", "FETCH_HEAD"), "Local commits")
    current = decode((out / "manifest.json").read_bytes()) if out.exists() else {}
    cache = folder / "validation.sqlite3"
    index, work = folder / "inventory.json", folder / "queue.json"
    if args.action == "bootstrap":
        require(not current and not out.is_symlink() and (not index.exists() or
                decode(index.read_bytes()) == dict(artifacts=[], reports=[])), "Already initialized")
        write(index, encode(dict(artifacts=[], reports=[])))
        write(work, encode(dict(head=None, pending=[], complete={}, failed={}, unsupported={})))
    else:
        require(current and current.get("sequence") and index.is_file() and work.is_file(),
                "Missing publication state. Restore from backup.")
        if args.action != "audit":
            require(cache.is_file() and state_path(out, cache).is_file(), "Restore private checkpoints")
    queue = decode(work.read_bytes())
    # An idle timer should not deserialize the inventory, open SQLite or
    # scan the catalogue. This cursor is written only after a successful run.
    cursor = folder / "current.json"

    def inputs():
        files = (trust, folder / "attestations.json", index, work)
        return dict(commits=[git(repo, "rev-parse", "HEAD") for repo in (ROOT, *repos.values())],
                    publisher=args.key_id,
                    files=[(p.stat().st_ino, p.stat().st_size, p.stat().st_mtime_ns)
                           if p.exists() else None for p in files])

    if (args.action == "update" and not args.retry_failed and (not args.limit or not queue["pending"])
            and cursor.exists() and cursor.read_bytes() == encode(inputs())
            and not signer.due(current, datetime.now(timezone.utc))):
        print("Already current", current["update"])
        return
    inventory = decode(index.read_bytes())
    # The inventory is a write-ahead log. A crash after appending a batch but
    # before switching the API is recovered by publishing that same prefix.
    def publish(mode):
        cmd = [sys.executable, "-m", "generator", "--output", out, "--cache", cache, "--trust", trust,
               "--signing-key", key, "--key-id", args.key_id, "--inventory", index, mode]
        for name, repo in repos.items():
            cmd.extend(["--" + name, repo])
        receipts = folder / "attestations.json"
        if receipts.exists():
            cmd.extend(["--attestations", receipts])
        subprocess.run(cmd, cwd=ROOT, check=True)

    mode = "--full" if args.action in ("bootstrap", "audit") else "--append-only"
    # Publish new results first. A slow or failed build cannot hold up metadata.
    publish(mode)
    manifest = decode((out / "manifest.json").read_bytes())
    repo = repos["kernels"]
    require(git(repo, "rev-parse", "HEAD") == manifest["kernels_revision"], "Registry moved")
    enqueue(repo, queue, manifest["kernels_revision"])
    if args.retry_failed:
        queue["pending"].extend([iid, v["directory"]] for iid, v in queue["failed"].items())
        queue["failed"].clear()
    completed = {f["file"] for f in inventory["artifacts"]}
    # Reconcile the tiny crash window between the inventory and queue renames.
    for item in inventory["artifacts"][len(queue["complete"]):]:
        d = decode(b64decode(item["envelope"]["payload"], validate=True))
        queue["complete"][d["exports"][0]["implementation"]] = item["file"]
    require(set(queue["complete"].values()) == completed, "Inventory and queue disagree")
    queue["pending"] = [job for job in queue["pending"] if job[0] not in queue["complete"]]
    write(work, encode(queue))
    contract = Contract() if queue["pending"] and args.limit else None
    built = failed = 0
    for _ in range(min(len(queue["pending"]), args.limit)):
        iid, path = queue["pending"].pop(0)
        try:
            item = build_one(repo, out, folder, iid, path, signer, args.jobs, contract)
            require(item["file"] not in completed, "Duplicate binary")
        except (KeyError, ValueError, OSError, subprocess.SubprocessError) as exc:
            print(f"{iid} withheld: {exc}", file=sys.stderr)
            queue["failed"][iid] = dict(directory=path, error=str(exc))
            failed += 1
            continue
        inventory["artifacts"].append(item)
        completed.add(item["file"])
        queue["complete"][iid] = item["file"]
        built += 1
    if built:
        write(index, encode(inventory))
    write(work, encode(queue))
    if built:
        publish("--append-only")
    write(cursor, encode(inputs()))
    print(f"Published {built} binaries.", {k: len(queue[k]) for k in ("pending", "complete", "failed", "unsupported")})
    if failed:
        raise SystemExit("Some builds were withheld. See private queue.json.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("bootstrap", "update", "audit"))
    parser.add_argument("--sources", type=Path, default=ROOT.parent)
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--key-id", required=True)
    parser.add_argument("--limit", type=int, default=4)
    parser.add_argument("--jobs", type=int, default=2)
    parser.add_argument("--fetch", action="store_true")
    parser.add_argument("--retry-failed", action="store_true")
    args = parser.parse_args()
    require(args.limit >= 0 and args.jobs >= 1, "Invalid work limit")
    require(sys.platform == "linux" and platform.machine() in ("x86_64", "aarch64")
            and platform.libc_ver()[0] == "glibc", "Use a Linux glibc build host")
    folder, out = args.state.resolve(), args.output.parent.resolve() / args.output.name
    args.sources = args.sources.resolve()
    require(not folder.is_relative_to(out.parent.resolve()) and not out.parent.resolve().is_relative_to(folder),
            "Separate private state and web root")
    require(folder.is_dir() and not folder.stat().st_mode & 0o077, "Private state needs mode 0700")
    with (folder / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        run(args, folder, out)


if __name__ == "__main__":
    main()
