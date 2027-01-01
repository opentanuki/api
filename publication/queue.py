"""One append cursor for the registry, independent work queues per Linux target."""
from pathlib import Path
import platform
import re
import subprocess
import uuid

import yaml

from generator.common import decode, digest, encode, inside, pinned, require
from generator.checks import RELEASES
from generator.schemas import Contract
from .build import REFERENCE_FIXES, library

TARGETS = ("x86_64", "aarch64")
MAX_BATCH_SIZE = 64


def check_limit(limit):
    require(0 <= limit <= MAX_BATCH_SIZE,
            f"Select 0 to {MAX_BATCH_SIZE} new implementations per architecture")


def load(path):
    return yaml.load(path.read_bytes(), Loader=getattr(yaml, "CSafeLoader", yaml.SafeLoader))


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
        m = load(inside(repo, path + "/implementation.yml"))
        require(re.fullmatch(r"I[0-9]{6,}", m["id"]), "Unexpected implementation ID")
        if m["abi_version"] != 3 or m["layout"] != "row-major" or not set(m["symbols"]) <= {"float32", "float64"}:
            queue["unsupported"][m["id"]] = path
            continue
        new.append([m["id"], path])
    # Put fresh arrivals ahead of an initial backfill, with quaternions first.
    new.sort(key=lambda item: (item[1].split("/")[1] != "quaternion-multiplication", item[0]))
    queue["pending"] = new + queue["pending"]
    queue["head"] = head


def plan(repo, heads, old, limit, retry=False, targets=TARGETS):
    """No private checkpoint or previous binary is needed to plan a build."""
    check_limit(limit)
    q = dict(head=old.get("heads", {}).get("kernels"), pending=[], unsupported={})
    enqueue(repo, q, heads["kernels"])
    todo, pending, failed = {}, {}, {}
    for target in targets:
        previous = old.get("failed", {}).get(target, [])
        jobs = q["pending"] + old.get("pending", {}).get(target, []) + (previous if retry else [])
        todo[target], pending[target] = jobs[:limit], jobs[limit:]
        failed[target] = [] if retry else previous
    return dict(heads=heads, todo=todo, pending=pending, failed=failed,
                unsupported={**old.get("unsupported", {}), **q["unsupported"]},
                tag="v1-native-" + uuid.uuid4().hex, previous=old.get("update"))


def source(root, iid, directory):
    repo = root / "kernels"
    manifest = load(inside(repo, directory + "/implementation.yml"))
    require(manifest["id"] == iid and not manifest.get("placeholder_references"), "Invalid selection")
    impl = load(inside(root / "database", f"implementations/{iid}.yml"))
    require(all(impl[k] == manifest[k] for k in ("id", "algorithm", "circuit")),
            "Implementation and kernel registry disagree")
    revisions = set()
    for v in manifest["variants"].values():
        kid = v["kernel"]
        require(re.fullmatch("K[0-9]{6,}", kid), "Invalid kernel ID")
        record = load(inside(root / "database", f"kernels/{kid}.yml"))
        require(record["id"] == kid and record["implementation"] == iid
                and record["circuit"] == manifest["circuit"]
                and record["source"]["path"] == directory + "/" + v["source"], "Wrong kernel")
        revisions.add(record["source"]["revision"])
    require(len(revisions) == 1, "Mixed source revisions")
    return manifest, revisions.pop()


def worker(root, selection, dest):
    """Run only on an isolated builder with read-only access and no signing key."""
    machine = platform.machine()
    require(machine in TARGETS and platform.libc_ver()[0] == "glibc", "Unsupported build host")
    dest.mkdir(parents=True, exist_ok=False)
    results = {}
    for iid, directory in selection["todo"][machine]:
        try:
            manifest, revision = source(root, iid, directory)
            raw, descriptor, report = library(root / "kernels", directory, manifest, revision)
            sha = digest(raw)
            require(sha == descriptor["sha256"], "Changed library")
            (dest / (iid + ".so")).write_bytes(raw)
            (dest / (iid + ".json")).write_bytes(encode(dict(report, artifact=sha)))
            results[iid] = descriptor
        except (KeyError, ValueError, OSError, subprocess.SubprocessError) as exc:
            print(f"::warning::{iid} on {machine} withheld: {exc}")
            results[iid] = None
    (dest / "results.json").write_bytes(encode(results))


def collect(root, selection, builds, signer, assets):
    """Sign only matching selected builds. The generator verifies every new export and measurement."""
    new = []
    contract = Contract()
    assets.mkdir(parents=True, exist_ok=False)
    for machine, jobs in selection["todo"].items():
        if not jobs:
            continue
        folder = builds / machine
        results = decode(inside(folder, "results.json").read_bytes())
        require(set(results) == {iid for iid, _ in jobs}, "Wrong batch")
        for iid, directory in jobs:
            d = results[iid]
            if d is None:
                selection["failed"][machine].append([iid, directory])
                continue
            m, revision = source(root, iid, directory)
            raw = inside(folder, iid + ".so").read_bytes()
            sha = digest(raw)
            require(d["architecture"] == machine and d["os"] == "linux" and d["libc"] == "glibc"
                    and d["format"] == "so" and d["source_revision"] == revision
                    and d["sha256"] == sha and d["size_bytes"] == len(raw) and 0 < len(raw) <= 64 << 20
                    and d["exports"] and all(e["implementation"] == iid for e in d["exports"])
                    and m["variants"]["scalar"]["kernel"] in {e["kernel"] for e in d["exports"]},
                    "Unexpected builder output")
            d["url"] = RELEASES + selection["tag"] + "/" + sha + ".so"
            contract.check("descriptor", d)
            report = inside(folder, iid + ".json").read_bytes()
            check_report = decode(report)
            require(check_report["artifact"] == sha and check_report["commit"] == revision
                    and check_report.get("reference_override") == REFERENCE_FIXES.get((revision, directory)),
                    "Wrong stability report")
            check = digest(report)
            for name, data in ((sha + ".so", raw), (check + ".json", report)):
                with (assets / name).open("xb") as f:
                    f.write(data)
            new.append(dict(file=f"assets/{sha}.so", envelope=signer.envelope(encode(d)),
                            check=dict(file=f"assets/{check}.json", sha256=check)))
    return new
