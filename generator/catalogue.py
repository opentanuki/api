"""Filter evidence first. Derive all navigation from the surviving records."""
from dataclasses import asdict
from fractions import Fraction

from .common import digest, inside, require


def target_id(target):
    return next((target[k] for k in ("result", "algorithm", "circuit", "implementation", "kernel",
                                     "benchmark", "problem") if k in target), None)


def checked_nodes(root):
    from tools.publication import proof_graph_nodes

    return proof_graph_nodes(root)


def evidence_filter(records, kinds, nodes, attestations, publication):
    retired = {}
    for key, row in records.items():
        life = row.get("lifecycle", {})
        if life.get("status") in ("merged", "deprecated"):
            retired[key] = life
        if kinds[key] == "result" and row.get("review") in ("disputed", "withdrawn"):
            retired[key] = {"status": row["review"], "reason": row.get("notes", row["review"])}
    live = {k: r for k, r in records.items() if k not in retired}
    verifications = {k: v for k, v in live.items() if kinds[k] == "verification"}
    results = publication.release_results([r for k, r in live.items() if kinds[k] == "result"],
                                          verifications.values())

    for key, r in list(live.items()):
        kind = kinds[key]
        if kind == "result":
            if key in results:
                live[key] = results[key]
            else:
                del live[key]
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


def load_catalogue(db, lint):
    records, errors, warnings = lint.lint(db)
    require(not errors, "\n".join(errors[:30]))
    print(f"Catalogue validated: {len(records)} records, {len(warnings)} warnings", flush=True)
    paths, kinds = {}, {}
    labels = {k for k in records if isinstance(k, str)}
    slug_ids = {(k.rstrip("0123456789"), r["slug"]): k for k, r in records.items()
                if isinstance(k, str) and "slug" in r}
    prefixes = {kind: lint.SCHEMAS["common"]["$defs"][kind + "Id"]["pattern"][1:].split("(")[0]
                for kind in lint.KINDS if kind not in lint.VERSIONED}
    for path in lint.data_files(db):
        kind = lint.record_type(path.relative_to(db))
        if kind:
            if kind in lint.VERSIONED:
                key = (path.parent.name, int(path.stem[1:]))
            else:
                # The ID is not always part of the path.
                name = path.parent.name if path.stem == kind else path.stem
                key = name if name in labels else slug_ids[prefixes[kind], name]
            paths[key], kinds[key] = path, kind
    require(records.keys() == kinds.keys(), "Catalogue file index disagrees with linter")
    return records, kinds, paths


def enrich(live, kinds, paths, lint):
    links = lint.realization_links(live)
    tables = {}
    for key, r in live.items():
        meta = r["_meta"] = links.get(key, {})
        kind = kinds[key]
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
        if kind == "map":
            if r["definition"]["type"] == "straight-line-program":
                meta["program"] = lint.program(r["definition"], paths[key])
            meta.update(arity=len(r["inputs"]), problems={}, results=[])
        if kind == "circuit":
            meta["program"] = normalized(asdict(lint.circuit_program(r, paths[key])))
        if kind == "family" and r.get("censuses"):
            folder = paths[key].parent
            for path in folder.rglob("*"):
                if path.is_file() and path != paths[key]:
                    relative = path.relative_to(folder)
                    tables[f"families/{key}/{relative}"] = inside(folder, relative)
            for c in r["censuses"]:
                require(digest(inside(folder, c["table"]).read_bytes()) == c["sha256"],
                        f"{key}: census digest mismatch")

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
