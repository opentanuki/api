"""Bind private build state to the last successful public snapshot, separately from lint's cache."""
from collections import defaultdict
from dataclasses import dataclass
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from .common import decode, digest, encode, require


@dataclass
class Append:
    added: set
    passed: dict
    native: bool
    proofs: bool
    registry_unchanged: bool = False
    registry_append: bool = False


def generator_version():
    root = Path(__file__).resolve().parents[1]
    return digest(encode({str(p.relative_to(root)): digest(p.read_bytes())
                          for pattern in ("generator/*.py", "schemas/*.json", "requirements.txt")
                          for p in root.glob(pattern)}))


def prepare(out, batch, previous, inputs, publication, full=False, append_only=False):
    # Never publish validation state (it can include evidence for embargoed claims).
    path = batch.cache.parent / ("publication-" + digest(os.fsencode(out.absolute())) + ".json")
    version = generator_version()
    saved = decode(path.read_bytes()) if previous and not full and path.exists() else {}
    before = saved.get("files", {})
    reuse = (saved and saved["manifest"] == digest(encode(previous))
             and saved["generator"] == version and saved["rules"] == batch.policy
             and batch.appendable(before))
    require(reuse or not append_only, "No compatible publication checkpoint")
    prior = saved["passed"] if reuse else {}
    passed = {}
    added = set()
    for key, (kind, source) in batch.sources.items():
        if not reuse or source.relative_to(batch.root).as_posix() not in before:
            added.add(key)
        if kind == "verification":
            passed[key] = prior[key] if key in prior else list(publication.passed_targets(batch.records[key]))
    data = dict(generator=version, files=batch.files, rules=batch.policy, passed=passed)
    plan = None
    if reuse:
        if "inventory" in saved:
            data["inventory"] = saved["inventory"]
        if "registry" in saved:
            data["registry"] = saved["registry"]

        def unchanged(*names):
            return all(inputs[k] == previous[k] for k in names)
        additions = {batch.sources[k][0] for k in added}
        proofs = unchanged("proof_graphs_revision", "attestations_revision")
        same_registry = unchanged("kernels_revision") and (
            not inputs["kernels_revision"] or not additions.intersection({"implementation", "kernel"}))
        native = (same_registry and unchanged("native_index", "trust_revision")
                  and additions.isdisjoint({"kernel", "implementation", "benchmark"}))
        plan = Append(added, passed, native, proofs, same_registry, same_registry)
    return plan, (path, data)


def save(receipt, manifest):
    path, data = receipt
    with NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        tmp.write(encode(dict(data, manifest=digest(encode(manifest)))))
    os.replace(tmp.name, path)


def results_for_append(live, kinds, previous, plan, publication):
    """Only a new verification, or a dependency it unlocks, can promote an older claim."""
    todo = {k for k in plan.added if k in live and kinds[k] == "result"}
    dependents = defaultdict(set)
    results = {}
    for key, row in live.items():
        if kinds[key] != "result":
            continue
        if key in previous:
            results[key] = {k: v for k, v in previous[key].items() if k != "_meta"}
        else:
            for dependency in row.get("dependencies", []):
                dependents[dependency].add(key)
    for key in plan.added:
        for target, _ in plan.passed.get(key, ()):
            if target in live and kinds[target] == "result":
                todo.add(target)
    queue = list(todo)
    while queue:
        for child in dependents[queue.pop()] - todo:
            todo.add(child)
            queue.append(child)
    evidence = defaultdict(lambda: defaultdict(set))
    for key, items in plan.passed.items():
        if key in live:
            for target, proof in items:
                if target in todo:
                    evidence[target][tuple(proof)].add(key)
    if todo:
        results.update(publication.release_results([live[k] for k in sorted(todo)], (),
                                                  passed=evidence, known=results.keys() - todo))
    return results


def check_response(contract, schema, current, prior):
    """Reuse independently validated entries in the two unbounded collection indexes."""
    if prior == current:
        return prior
    if prior and "_meta" in current and "_meta" in prior and schema != "retired":
        if ({k: v for k, v in current.items() if k != "_meta"}
                == {k: v for k, v in prior.items() if k != "_meta"}):
            return contract.check_metadata(schema, current, prior)
    if schema in ("performance", "candidates") and prior:
        field = "measurements" if schema == "performance" else "implementations"
        seen = {encode(row) for row in prior[field]}
        contract.check(schema, dict(current, **{field: [r for r in current[field] if encode(r) not in seen]}))
    elif schema == "index" and prior:
        changed = dict(current)
        for field in ("ids", "slugs", "aliases"):
            changed[field] = {k: v for k, v in current[field].items() if prior[field].get(k) != v}
        contract.check(schema, changed)
    else:
        contract.check(schema, current)
    return current


def registry(folder, kernels, source, plan, receipt, append_only):
    """Compare new native manifests with new IDs against the combined source lookup."""
    from .common import inside
    from yaml import safe_load

    data = receipt[1]
    prior = data.get("registry")
    if plan and plan.native:
        return {}
    if plan and plan.registry_unchanged and prior is not None:
        return {row["id"]: row for _, row in prior.values()}
    entries = {}
    for p in sorted((folder / "kernels").glob("*/*/implementation.yml")):
        name = p.parent.relative_to(folder).as_posix()
        raw = inside(folder, p.relative_to(folder)).read_bytes()
        sha = digest(raw)
        old = (prior or {}).get(name)
        entries[name] = old if old and old[0] == sha else [sha, safe_load(raw)]
    delta = prior is not None and all(entries.get(p) == v for p, v in prior.items())
    require(delta or not append_only, "Registry changed outside the append batch")
    if plan:
        plan.registry_append = delta
    selected = [(p, row) for p, (_, row) in entries.items() if not delta or p not in prior]
    errors = kernels.compare(source, folder, entries=selected, added=plan.added if delta else None)
    require(not errors, "\n".join(errors[:20]))
    data["registry"] = entries
    return {row["id"]: row for _, row in entries.values()}
