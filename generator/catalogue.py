"""Filter evidence first. Derive all navigation from the surviving records."""
from dataclasses import asdict
from fractions import Fraction

from .common import digest, inside, require
from .incremental import results_for_append


def target_id(target):
    return next((target[k] for k in ("result", "algorithm", "circuit", "implementation", "kernel",
                                     "benchmark", "problem") if k in target), None)


def checked_nodes(root):
    from tools.publication import proof_graph_nodes

    return proof_graph_nodes(root)


def evidence_filter(records, kinds, nodes, attestations, publication, plan=None, previous=None):
    retired = {}
    for key, row in records.items():
        life = row.get("lifecycle", {})
        if life.get("status") in ("merged", "deprecated"):
            retired[key] = life
        if kinds[key] == "result" and row.get("review") in ("disputed", "withdrawn"):
            retired[key] = {"status": row["review"], "reason": row.get("notes", row["review"])}
    live = {k: r for k, r in records.items() if k not in retired}
    verifications = {k: v for k, v in live.items() if kinds[k] == "verification"}
    if plan is None:
        results = publication.release_results([r for k, r in live.items() if kinds[k] == "result"],
                                              verifications.values())
    else:
        results = results_for_append(live, kinds, previous, plan, publication)

    for key, r in list(live.items()):
        kind = kinds[key]
        if kind == "result":
            if key in results:
                live[key] = results[key]
            else:
                del live[key]
        if plan and plan.proofs and key not in plan.added and kind in ("object", "theorem"):
            if key in previous:
                live[key] = {k: v for k, v in previous[key].items() if k != "_meta"}
            else:
                del live[key]
            continue
        if kind == "theorem":
            if not publication.theorem_verified(r, attestations):
                del live[key]
        if kind == "object":
            if "properties" in r:
                r["properties"] = [a for a in r["properties"]
                                   if publication.property_verified(a.get("proof", {}), key, live, nodes, attestations)]
            if "relationships" in r:
                r["relationships"] = [edge for edge in r["relationships"] if "proof" not in edge
                                      or publication.property_verified(edge["proof"], key, live, nodes, attestations)]

    for key, v in verifications.items():
        if "targets" in v:
            v["targets"] = [t for t in v["targets"] if target_id(t) in live]
            if not v["targets"]:
                del live[key]
                continue
            for run in v.get("runs", []):
                run["outcomes"] = {k: x for k, x in run["outcomes"].items() if k in live}
        elif target_id(v["target"]) not in live:
            del live[key]
    return live, retired


def normalized(value):
    if isinstance(value, Fraction):
        return str(value)
    if isinstance(value, (tuple, list)):
        return [normalized(v) for v in value]
    if isinstance(value, dict):
        if any(not isinstance(k, str) for k in value):
            return [[normalized(k), normalized(v)] for k, v in value.items()]
        return {k: normalized(v) for k, v in value.items()}
    return value


def load_catalogue(db, lint, *, cache=None, full=False, append_only=False):
    from tools.incremental import default_cache, validate
    cache = (cache or default_cache(db)).resolve()
    batch = validate(db, cache, full=full, append_only=append_only)
    require(not batch.errors, "\n".join(batch.errors[:30]))
    print(f"Validated {len(batch.added)} records, reused {len(batch.records) - len(batch.added)}, "
          f"{len(batch.warnings)} warnings", flush=True)
    return batch


def enrich(live, kinds, paths, lint, previous=None, reuse_links=False):
    previous = previous or {}
    links = {} if reuse_links else lint.realization_links(live)
    tables = {}
    for key, r in live.items():
        kind = kinds[key]
        if reuse_links:
            prior = previous.get(key, {}).get("_meta", {})
            r["_meta"] = {k: v for k, v in prior.items() if k not in ("revision", "changed")}
            if kind == "map":
                r["_meta"].update(problems={}, results=[])
            if kind != "family":
                continue
        meta = r["_meta"] = r.get("_meta", links.get(key, {}))
        fields = {
            "family": "families objects", "object": "maps incoming", "question": "theorems",
            "map": "objects algorithms circuits implementations kernels software benchmarks",
            "algorithm": "circuits implementations", "circuit": "implementations",
            "implementation": "kernels benchmarks", "kernel": "artifacts",
        }
        for field in fields.get(kind, "").split():
            meta.setdefault(field, [])
        if kind == "object":
            meta["operations"] = {}
        before = previous.get(key, {}).get("_meta", {})
        if kind == "map":
            if r["definition"]["type"] == "straight-line-program":
                meta["program"] = before["program"] if "program" in before else lint.program(r["definition"], paths[key])
            meta.update(arity=len(r["inputs"]), problems={}, results=[])
        if kind == "circuit":
            meta["program"] = before["program"] if "program" in before else normalized(asdict(lint.circuit_program(r, paths[key])))
        if kind == "family" and r.get("censuses"):
            folder = paths[key].parent
            for path in folder.rglob("*"):
                if path.is_file() and path != paths[key]:
                    relative = path.relative_to(folder)
                    tables[f"families/{key}/{relative}"] = inside(folder, relative)
            if key in previous:
                continue
            for c in r["censuses"]:
                require(digest(inside(folder, c["table"]).read_bytes()) == c["sha256"],
                        f"{key}: census digest mismatch")

    if reuse_links:
        return tables

    def meta(k):
        return live[k]["_meta"]

    for key in sorted(live, key=str):
        r = live[key]
        kind = kinds[key]
        if kind == "map" and r["definition"]["type"] == "object-operation":
            d = r["definition"]
            meta(d["object"])["operations"].setdefault(d["operation"], []).append(key)
        if kind == "object":
            for f in r.get("families", []):
                meta(f)["objects"].append(key)
            for edge in r.get("relationships", []):
                meta(edge["object"])["incoming"].append({**edge, "object": key})
        if kind == "family" and "parent" in r:
            meta(r["parent"])["families"].append(key)
        if kind == "theorem":
            meta(r["question"])["theorems"].append(key)
    return tables
