"""Generate the static v1 tree from trusted, pinned checkouts."""
import argparse
import subprocess
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

from .catalogue import Proofs, load_catalogue
from . import logstar
from .common import decode, digest, encode, pinned, require
from .native import Native
from .incremental import native_reset, prepare, registry
from .publish import build, identity, previous_records
from .schemas import Contract
from .state import VERSION, Prior, code_fingerprints, schema_fingerprints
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
    parser.add_argument("--signing-key", type=Path)
    parser.add_argument("--key-id")
    parser.add_argument("--cache", type=Path, help="Private database checkpoint shared with tools.lint")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--full", action="store_true", help="Audit all inputs and regenerate every response")
    mode.add_argument("--append-only", action="store_true", help="Require compatible prior validation and publication")
    args = parser.parse_args()
    out = args.output.parent.resolve() / args.output.name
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
        from tools import publication
        previous = decode((out / "manifest.json").read_bytes()) if out.exists() else {}
        native = Native(inventory=inventory, trust=policy,
                        folder=args.inventory.resolve().parent if args.inventory else None)
        trust = native.trust
        inputs.update(native_index=digest(encode(inventory)) if inventory else None,
                      signing_keys=sorted(set(trust["keys"]) - set(trust["revocations"]["keys"])),
                      revocations=trust["revocations"], trust_revision=digest(encode(trust)),
                      attestations_revision=digest(encode(proofs)))
        signer = None
        if args.signing_key or args.key_id:
            from signing.publication import Signer
            require(args.signing_key and not args.signing_key.resolve().is_relative_to(out.resolve()),
                    "Keep the signing key outside the served tree")
            signer = Signer(args.key_id, args.signing_key, trust)
        if previous:
            require(signer or "sequence" not in previous, "Missing production signing key")
            for field in ("keys", "artifacts"):
                require(set(previous["revocations"][field]) <= set(inputs["revocations"][field]),
                        "Cannot undo a revocation")
            if (not args.full and all(previous.get(k) == v for k, v in inputs.items())
                    and not (signer and signer.due(previous, datetime.now(timezone.utc)))):
                print("Already current:", previous["update"])
                return
            require(not previous["kernels_revision"] or args.kernels, "Missing prior kernel registry")
            require(not previous["native_index"] or inventory, "Supply the native inventory")
        from tools import lint, kernels
        require(Path(lint.ROOT) == db, "Loaded a different catalogue validator")
        migrating = args.append_only and logstar.applies(previous.get("database_revision"), inputs["database_revision"])
        if migrating:
            batch = logstar.migrate(db, args.cache and args.cache.resolve(), lint)
        else:
            batch = load_catalogue(db, lint, cache=args.cache, full=args.full, append_only=args.append_only)
        codes = code_fingerprints(lint)
        plan, receipt, rows = prepare(out, batch, previous, inputs, publication, codes, args.full,
                                      args.append_only)
        state, data = receipt
        try:
            if signer and args.append_only:
                require(plan.policy_same and plan.saved_codes == codes,
                        "Publication rules changed. Review the change before an explicit audit.")
            records = batch.records
            kinds = {k: s[0] for k, s in batch.sources.items()}
            paths = {k: s[1] for k, s in batch.sources.items()}
            if plan.full:
                # An audit reads and verifies the whole previous snapshot.
                _, old = load_state(out)
                prior = Prior.from_snapshot(out.resolve() if out.exists() else None, old,
                                            {identity(r): r for r in previous_records(old)})
            else:
                prior = Prior(out.resolve(), state.outputs(), rows)
            if native_reset(plan, prior, records, kinds):
                plan.native = False
                incremental = None
            else:
                incremental = None if plan.full else plan
            if args.kernels and not (incremental and incremental.native):
                source = {} if incremental and incremental.registry_unchanged else {
                    k: v for k, v in records.items() if kinds[k] + "s" in kernels.DIRECTORIES.values()}
                native.manifests = registry(args.kernels, kernels, source, incremental, receipt, args.append_only,
                                            quarantine=bool(signer))
            native.checkpoint(incremental, receipt, previous, inputs, prior, args.append_only)
            require((args.proof_graphs / "graphs").is_dir(), "Missing proof graphs")
            contract = Contract()
            print("Building and validating v1 responses", flush=True)
            uid = uuid.uuid4().hex
            result = build(records, kinds, paths, lint, Proofs(args.proof_graphs, proofs, publication),
                           lint.load(db / "vocabulary/terms.yml"), native, prior, uid, contract, publication,
                           plan, batch.root, batch.files, codes, schema_fingerprints(contract.schemas),
                           leader_delta=native.delta if native.prior is not None else None)
            require(all(inputs[k] == v for k, v in sources().items()), "Sources moved during build")
            data["inventory"]["unbound"] = sorted(native.unbound)
            saved = dict(meta=dict(version=VERSION, codes=codes, policy=batch.policy, **data),
                         passed_rows=plan.passed_rows, passed_removed=plan.passed_removed)
            manifest = stage(out, contract, previous, result, inputs, uid, datetime.now(timezone.utc),
                             state, saved, signer=signer)
            if migrating:
                logstar.verify(out)
        finally:
            state.close()
        print(f"Rebuilt {result.materialized} records and rewrote {len(result.writes)} of "
              f"{len(result.outputs)} snapshot files", flush=True)
        print("Built", uid, "in", out)
        print(manifest["statistics"])


if __name__ == "__main__":
    main()
