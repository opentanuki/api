"""Generate the static v1 tree from trusted, pinned checkouts."""
import argparse
import subprocess
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

from .catalogue import checked_nodes, load_catalogue
from .common import decode, digest, encode, pinned, require
from .native import Native
from .publish import build
from .schemas import Contract
from .storage import load_state, locked, stage


def revision(path, provided):
    require(path.is_dir(), f"Missing checkout {path}")
    if (path / ".git").exists():
        def git(*args):
            return subprocess.check_output(["git", *args], cwd=path, text=True).strip()
        head = git("rev-parse", "HEAD")
        require(not provided or head == provided, f"Wrong commit in {path}")
        require(not git("status", "--porcelain"), f"Uncommitted inputs in {path}")
        return head
    require(pinned(provided), f"Supply a full commit ID for archive {path}")
    return provided


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    root = Path(__file__).resolve().parents[1]
    for name in ("database", "proof-graphs", "kernels", "api"):
        if name != "api":
            parser.add_argument("--" + name, type=Path, default=None if name == "kernels" else root.parent / name)
        parser.add_argument("--" + name + "-revision")
    for name in ("inventory", "trust", "attestations"):
        parser.add_argument("--" + name, type=Path)
    parser.add_argument("--output", type=Path, default=root / "public/v1")
    args = parser.parse_args()
    out = args.output.absolute()
    db = args.database.resolve()
    sys.path.insert(0, str(db))
    with locked(out):
        def sources():
            return dict(database_revision=revision(db, args.database_revision),
                        proof_graphs_revision=revision(args.proof_graphs, args.proof_graphs_revision),
                        api_revision=revision(root, args.api_revision),
                        kernels_revision=revision(args.kernels, args.kernels_revision) if args.kernels else None)
        inputs = sources()
        print("Checking sources", inputs, flush=True)
        policy = decode(args.trust.read_bytes()) if args.trust else None
        inventory = decode(args.inventory.read_bytes()) if args.inventory else None
        require(not inventory or (policy and args.kernels), "Native inventory requires trust and kernels")
        proofs = decode(args.attestations.read_bytes()) if args.attestations else []
        attest = {(x["reference"], x["revision"], x["declaration"], x["target"]) for x in proofs
                  if x["outcome"] == "passed" and pinned(x["revision"]) and x.get("correspondence")}
        previous, old = load_state(out)
        native = Native(inventory=inventory, trust=policy,
                        folder=args.inventory.resolve().parent if args.inventory else None)
        trust = native.trust
        inputs.update(native_index=digest(encode(inventory)) if inventory else None,
                      signing_keys=sorted(set(trust["keys"]) - set(trust["revocations"]["keys"])),
                      revocations=trust["revocations"], trust_revision=digest(encode(trust)),
                      attestations_revision=digest(encode(proofs)))
        if previous:
            for field in ("keys", "artifacts"):
                require(set(previous["revocations"][field]) <= set(inputs["revocations"][field]),
                        "Cannot undo a revocation")
            if all(previous.get(k) == v for k, v in inputs.items()):
                print("Already current:", previous["update"])
                return
            require(not previous["kernels_revision"] or args.kernels, "Missing prior kernel registry")
            require(not previous["native_index"] or inventory, "Supply the native inventory")
        from tools import lint, kernels
        require(Path(lint.ROOT) == db, "Loaded a different catalogue validator")
        records, kinds, paths = load_catalogue(db, lint)
        if args.kernels:
            source = {k: v for k, v in records.items() if kinds[k] + "s" in kernels.DIRECTORIES.values()}
            errors = kernels.compare(source, args.kernels)
            require(not errors, "\n".join(errors[:20]))
            native.manifests = {m["id"]: m for _, m in kernels.manifests(args.kernels)}
        require((args.proof_graphs / "graphs").is_dir(), "Missing proof graphs")
        contract = Contract()
        print("Building and validating v1 responses", flush=True)
        uid = uuid.uuid4().hex
        result = build(records, kinds, paths, lint, checked_nodes(args.proof_graphs), attest,
                       lint.load(db / "vocabulary/terms.yml"), native, old, uid, contract)
        require(all(inputs[k] == v for k, v in sources().items()), "Sources moved during build")
        manifest = stage(out, contract, previous, old, *result, inputs, uid, datetime.now(timezone.utc))
        print("Built", uid, "in", out)
        print(manifest["statistics"])


if __name__ == "__main__":
    main()
