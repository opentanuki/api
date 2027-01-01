"""Publish new measurements for a single map without opening the catalogue snapshot."""
from argparse import ArgumentParser
import math
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile

from .common import decode, digest, encode, inside, pinned, require
from .leaders import add, candidates
from .native import check_profile, measurements
from .storage import locked, record_change


def read(root, path):
    return decode(inside(root, path).read_bytes())


def identifier(value, prefixes):
    require(isinstance(value, str) and re.fullmatch(f"[{prefixes}][0-9]{{6,}}", value),
            f"Invalid identifier: {value}")
    return value


def reference(out, directory, mid, previous):
    """The website already compared all challengers. Only resolve its current leaders."""
    doc = read(directory, f"{mid}/profile.json")
    ids = doc.pop("leaders")
    doc.pop("source", None)  # The import cursor can advance without changing either winner.
    profile = doc["profile"]
    require(doc["map"] == mid and "fastest" in ids and set(ids) <= {"fastest", "most_accurate"}
            and type(profile["batch"]) is int and profile["batch"] > 0
            and all(profile[k] for k in ("dtype", "layout", "backend"))
            and doc["processor"] and doc["platform"] and doc["protocol"], "Invalid website profile")
    prior = (previous or {}).get("leaders", {})
    leaders = {}
    entries = {}
    for tag, key in ids.items():
        identifier(key, "CA")
        if key not in entries:
            entries[key] = read(directory, f"{mid}/{key}.json")
        entry = entries[key]
        fingerprint = digest(encode([doc, key, entry]))
        if prior.get(tag, {}).get("fingerprint") == fingerprint:
            leaders[tag] = prior[tag]
            continue
        kid = identifier(entry["kernel"], "K")
        kernel = read(out, f"kernels/{kid}.json")
        meta = kernel["_meta"]
        require(kernel["id"] == kid and not meta.get("retired") and meta["map"] == mid
                and entry["implementation"] == meta["implementation"]
                and entry["algorithm"] == meta["algorithm"]
                and key == meta["circuit" if key.startswith("C") else "algorithm"]
                and profile["dtype"] in kernel["data_types"]
                and Path(kernel["source"]["path"]).stem == profile["backend"],
                f"Website winner does not match published kernel {kid}")
        field = "median_ns" if tag == "fastest" else "max_relative"
        score = entry[field]
        require(type(score) in (int, float) and math.isfinite(score) and score >= 0
                and (tag != "fastest" or score > 0), f"Invalid {field}")
        require(pinned(entry["kernels_revision"]) and all(re.fullmatch("[a-f0-9]{64}", entry[k])
                for k in ("timing_digest", "stability_digest")), "Missing measurement provenance")
        leaders[tag] = dict(algorithm=meta["algorithm"], circuit=meta["circuit"],
                            implementation=meta["implementation"], kernel=kid,
                            backend=profile["backend"], score=score, fingerprint=fingerprint,
                            **{k: entry[k] for k in ("kernels_revision", "timing_digest", "stability_digest")})
    doc.pop("profile")
    return dict(profile={**doc, **profile}, leaders=leaders)


def append(out, board, kernels, rows):
    """The published candidate file is the trusted projection of verified signed exports."""
    index = candidates(kernels)
    metadata = {}
    for row in rows:
        kid = identifier(row["kernel"], "K")
        require(kid in index, f"Unknown kernel {kid}")
        impl, kernel = index[kid]
        artifact = next((a for a in kernel["artifacts"] if a["sha256"] == row["artifact"]), None)
        require(artifact and row["dtype"] in artifact["data_types"] and row["layout"] in artifact["layouts"]
                and row.get("instance", impl["instance"]) == impl["instance"],
                "Unmatched measurement or profile")
        check_profile(row, artifact)
        if kid not in metadata:
            metadata[kid] = read(out, f"kernels/{kid}.json")["_meta"]
        meta = metadata[kid]
        require(row["benchmark"] in meta.get("benchmarks", []) and meta["map"] == board["map"],
                "Benchmark does not cover this kernel")
        require(not row.get("guarantees"), "Publish verified guarantees through the catalogue")
        measurements(row)
        add(board, dict(row, instance=impl["instance"]), impl, kernel)


def publish(out, mid, *, website=None, report=None):
    """Commit only the new small projection. Keep the previous file on any failure."""
    identifier(mid, "M")
    with locked(out):
        root = out.resolve()
        require(not (root / "manifest.signed.json").exists(),
                "Append reports through the signed publisher on production trees")
        path = inside(root, f"maps/{mid}/leaders.json")
        raw = path.read_bytes()
        board = decode(raw)
        require(board["map"] == mid, "Wrong leaderboard")
        if website:
            board["reference"] = reference(root, website, mid, board["reference"])
        if report:
            kernels = read(root, f"maps/{mid}/kernels.json")
            require(kernels["map"] == mid and kernels["selection_id"] == board["selection_id"]
                    and kernels["revision"] == board["revision"], "Stale leaderboard")
            rows = decode(report.read_bytes())
            require(isinstance(rows, list) and rows, "Expected a nonempty report")
            append(root, board, kernels, rows)
        updated = encode(board)
        if updated == raw:
            return False
        tmp = NamedTemporaryFile(dir=path.parent, delete=False)
        try:
            with tmp:
                tmp.write(updated)
            os.chmod(tmp.name, 0o644)
            os.replace(tmp.name, path)
            # The spare tree catches up with this file at the next publication.
            record_change(out, f"maps/{mid}/leaders.json")
        finally:
            Path(tmp.name).unlink(missing_ok=True)
        return True


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path(__file__).resolve().parents[1] / "public/v1")
    parser.add_argument("--map", required=True)
    parser.add_argument("--website", type=Path, help="Trusted website content/measurements directory")
    parser.add_argument("--report", type=Path, help="Trusted normalized report with new rows only")
    args = parser.parse_args()
    if not args.website and not args.report:
        parser.error("Supply --website or --report")
    changed = publish(args.output, args.map, website=args.website, report=args.report)
    print("Updated" if changed else "Unchanged", args.map)


if __name__ == "__main__":
    main()
