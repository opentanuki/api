"""Create a complete set of v1 responses from a validated catalogue."""
from collections import defaultdict


import rfc8785

from .bounds import IMPLIES, PREDICATE_SEMANTICS, domain_facts, instance, intervals, specialization
from .catalogue import enrich, evidence_filter
from .common import digest, encode, require

SUMMARY = "id model measure relation domain parameters assumptions constraints asymptotic value problems".split()


def label(r):
    return r.get("name") or r.get("title") or r.get("statement") or r["id"]


def revise(row, before, update):
    meta = row["_meta"]
    if before:
        previous = dict(before)
        old = dict(before["_meta"])
        number = old.pop("revision")
        changed = old.pop("changed")
        previous["_meta"] = old
        if previous == row:
            meta.update(revision=number, changed=changed)
            return
    meta.update(revision=before["_meta"]["revision"] + 1 if before else 1, changed=update)


def identity(row):
    return row["id"] + ("/" + str(row["version"]) if row["id"].startswith(("MOD", "MEAS")) else "")


def previous_records(files):
    for path, data in files.items():
        if path in ("models.json", "measures.json"):
            for versions in data.values():
                yield from versions.values()
        elif path == "domains.json":
            yield from data.values()
        elif "id" in data and "_meta" in data:
            yield data
        elif path.startswith("maps/") and path.count("/") == 1:
            raise ValueError(f"Invalid map {path}")
    for path, data in files.items():
        if path.startswith("maps/") and path.count("/") == 1:
            yield from data["_meta"].get("problems", {}).values()


def build(records, kinds, paths, lint, nodes, attestations, vocabulary, native, old, update, contract, publication):
    previous = {identity(r): r for r in previous_records(old)}
    live, retired = evidence_filter(records, kinds, nodes, attestations, publication)
    for key, r in live.items():
        if kinds[key] == "object" and not r.get("properties"):
            r.pop("properties", None)
        schema = lint.SCHEMAS[kinds[key]]
        for field, ref, _ in lint.references(schema, r, schema):
            require(ref in live or ref in retired, f"{key}.{field}: unpublished target {ref}")
    tables = enrich(live, kinds, paths, lint)
    for k, life in retired.items():
        r = records[k]
        live[k] = {"id": r["id"], "name": label(r), "_meta": {"retired": life}}
        if kinds[k] in lint.VERSIONED:
            live[k]["version"] = r["version"]
    current = {identity(r) for r in live.values()}
    missing = previous.keys() - current
    require(not missing, f"Missing published records: {sorted(missing)[:10]}")
    domains = {k: r for k, r in live.items() if kinds[k] == "domain" and k not in retired}
    domain_facts(domains)
    vocabulary = dict(vocabulary, implies=IMPLIES, predicate_semantics=PREDICATE_SEMANTICS)
    files = {}

    def emit(path, schema, data):
        require(path not in files, f"Duplicate output {path}")
        files[path] = contract.check(schema, data)

    for name, schema in contract.schemas.items():
        files[f"schemas/{name}.schema.json"] = schema
    emit("vocabulary.json", "vocabulary", vocabulary)
    native.attach(live, emit, contract)
    groups = defaultdict(dict)
    stats = {name: dict(current=0, retired=0) for name in lint.DIRECTORIES.values()}
    indexes = {name: dict(collection=name, ids={}, slugs={}, aliases={}) for name in stats}
    changes = dict(added=set(), changed=set(), retired=set())
    seen = set()
    instances = defaultdict(dict)
    # Build dependent summaries after the revisions they cite have been assigned.
    for k in sorted(live, key=lambda key: (kinds[key] == "map", str(key))):
        r, kind = live[k], kinds[k]
        key, meta = r["id"], r["_meta"]
        collection = lint.DIRECTORIES[kind]
        index = indexes[collection]
        before = previous.get(identity(r))
        revise(r, before, update)
        if meta["changed"] == update:
            action = "retired" if k in retired else "added" if not before else "changed"
            changes[action].add(key)
        stats[collection]["retired" if k in retired else "current"] += int(key not in seen)
        seen.add(key)
        info = {"collection": collection, "name": label(r)}
        if k in retired:
            info["status"] = retired[k]["status"]
        else:
            if kind == "problem":
                live[r["map"]]["_meta"]["problems"][key] = r
                info["map"] = r["map"]
            if kind in ("result", "algorithm", "circuit"):
                mid = r.get("map", meta.get("map"))
                fixed = dict(live[r["algorithm"]].get("parameters", {})) if kind == "circuit" else {}
                fixed.update(r.get("parameters", {}))
                fixed = specialization(live[mid], fixed)
                token = instance(mid, fixed)
                instances[mid][token] = fixed
                if kind == "result":
                    summary = {f: r[f] for f in SUMMARY if f in r}
                    summary.update(revision=meta["revision"], instance=token)
                    live[mid]["_meta"]["results"].append(summary)
            if "slug" in r:
                require(index["slugs"].setdefault(r["slug"], key) == key, f"Ambiguous slug: {key}")
            for alias in r.get("aliases", []):
                ids = index["aliases"].setdefault(alias, [])
                if key not in ids:
                    ids.append(key)
        index["ids"][key] = info
        wire = "retired" if k in retired else kind
        if kind in lint.VERSIONED:
            groups[collection].setdefault(key, {})[str(r["version"])] = r
        elif kind == "domain":
            groups["domains"][key] = r
        elif kind != "problem":
            emit(f"{collection}/{key}.json", wire, r)
        else:
            contract.check(wire, r)
        if kind != "map" or k in retired:
            continue
        base = f"maps/{key}/"
        candidates, measurements = native.for_map(r, live)
        for candidate in candidates:
            instances[key][candidate["instance"]] = candidate["parameters"]
        instances[key].setdefault(key, {})
        for entry in r.get("featured_specializations", []):
            fixed = specialization(r, entry.get("parameters", {}))
            instances[key][instance(key, fixed)] = fixed
        shared = dict(map=key, revision=meta["revision"])
        best = intervals(r, domains, list(instances[key].values()), lint.checks.number)
        require(all(row["instance"] in instances[key] for row in measurements),
                f"{key}: performance row without a candidate instance")
        emit(base + "bounds.json", "bounds", dict(**shared, instances=instances[key],
                                                results=meta["results"], intervals=best))
        kernels = dict(**shared, implementations=candidates)
        perf = dict(**shared, measurements=measurements)
        token = digest(rfc8785.dumps([kernels, perf]))
        kernels["selection_id"] = perf["selection_id"] = token
        emit(base + "kernels.json", "candidates", kernels)
        emit(base + "performance.json", "performance", perf)

    for name in ("models", "measures", "domains"):
        emit(name + ".json", name, groups[name])
    directory = {}
    for collection, index in sorted(indexes.items()):
        path = f"index/{collection}.json"
        directory[collection] = path
        emit(path, "index", index)
    emit("index.json", "directory", {"collections": directory})
    return files, tables, dict(stats), {k: sorted(v) for k, v in changes.items()}
