"""Filter evidence first. Derive all navigation from the surviving records."""
from collections import defaultdict
from dataclasses import asdict
from fractions import Fraction

from .common import require

# Reverse links that every record of a kind carries, even when empty.
NAV_FIELDS = {
    "family": "families objects", "object": "maps incoming", "question": "theorems",
    "map": "objects algorithms circuits implementations kernels software benchmarks",
    "algorithm": "circuits implementations", "circuit": "implementations",
    "implementation": "kernels benchmarks",
}
# Generated `_meta` fields that are not navigation links.
DERIVED = {"revision", "changed", "program", "arity", "problems", "results", "artifacts", "retired"}


def target_id(target):
    return next((target[k] for k in ("result", "algorithm", "circuit", "implementation", "kernel",
                                     "benchmark", "problem") if k in target), None)


def checked_nodes(root):
    from tools.publication import proof_graph_nodes

    return proof_graph_nodes(root)


class Proofs:
    """Proof-graph nodes and reviewed attestations, read only when a claim needs them."""

    def __init__(self, root, receipts, publication):
        self.root, self.receipts, self.publication = root, receipts, publication
        self._nodes = self._attestations = None

    @property
    def nodes(self):
        if self._nodes is None:
            self._nodes = checked_nodes(self.root)
        return self._nodes

    @property
    def attestations(self):
        if self._attestations is None:
            self._attestations = self.publication.checked_attestations(self.receipts)
        return self._attestations


def result_delta(records, kinds, plan, rows):
    """Only new evidence can change the selection of an unchanged result on append.

    A newly proved result may also unblock other previously withheld results.
    Previously published dependencies remain known without reopening their proofs.
    """
    if not plan.append_only or not plan.same("evidence") or not plan.policy_same:
        return set(), set()
    affected = {k for k in plan.added if kinds[k] == "result"}
    references = {k for k in plan.added if kinds[k] == "reference"}
    for key in plan.added:
        if kinds[key] == "verification":
            affected.update(target for target, _ in plan.passed.get(key, ()))
    known, hidden, dependents = set(), set(), defaultdict(list)
    for key, kind in kinds.items():
        if kind != "result" or key in affected:
            continue
        r = records[key]
        if references and any((e.get("citation") or {}).get("reference") in references
                              for e in r.get("evidence", []) if e.get("role") == "formalization"):
            affected.add(key)
        elif rows[key].locator and not rows[key].retired:
            known.add(key)
        else:
            hidden.add(key)
            for dep in r.get("dependencies", []):
                dependents[dep].append(key)
    pending = list(affected)
    while pending:
        for key in dependents.get(pending.pop(), ()):
            if key in hidden:
                hidden.remove(key)
                pending.append(key)
    return known, hidden


def evidence_filter(records, kinds, publication, passed, proofs, reuse=frozenset(), *, hidden=frozenset()):
    """Select the published claims and return them with the retired records.

    `passed` maps each verification to its passing targets. Items in `reuse`
    keep their published bodies and proof decisions. Previously omitted results
    in `hidden` have no new evidence or newly available dependencies.
    """
    retired = {}
    for key, row in records.items():
        life = row.get("lifecycle", {})
        if life.get("status") in ("merged", "deprecated"):
            retired[key] = life
        if kinds[key] == "result" and row.get("review") in ("disputed", "withdrawn"):
            retired[key] = {"status": row["review"], "reason": row.get("notes", row["review"])}
    live = {k: r for k, r in records.items() if k not in retired}
    verifications = {k: v for k, v in live.items() if kinds[k] == "verification"}
    evidence = defaultdict(lambda: defaultdict(set))
    for key, items in passed.items():
        if key in verifications:
            for target, proof in items:
                evidence[target][tuple(proof)].add(key)
    accepted = publication.accepted_formalizations({k: r for k, r in live.items() if kinds[k] == "reference"})
    known = {k for k in reuse if kinds[k] == "result"}
    pending = [r for k, r in live.items() if kinds[k] == "result" and k not in known and k not in hidden]
    results = (publication.release_results(pending, (), passed=evidence, known=known, accepted=accepted)
               if pending else {})

    for key, r in list(live.items()):
        kind = kinds[key]
        if kind == "result" and key not in known:
            if key in results:
                live[key] = results[key]
            else:
                del live[key]
        if key in reuse:
            continue
        if kind == "theorem":
            if not publication.theorem_verified(r, proofs.attestations, accepted):
                del live[key]
        if kind == "object":
            if "properties" in r:
                r["properties"] = [a for a in r["properties"] if publication.property_verified(
                    a.get("proof", {}), key, live, proofs.nodes, proofs.attestations)]
            if "relationships" in r:
                r["relationships"] = [edge for edge in r["relationships"] if "proof" not in edge
                                      or publication.property_verified(edge["proof"], key, live,
                                                                       proofs.nodes, proofs.attestations)]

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
    if append_only:
        from .additions import validate_additions
        batch = validate_additions(db, cache, lint)
    else:
        batch = validate(db, cache, full=full)
    require(not batch.errors, "\n".join(batch.errors[:30]))
    print(f"Validated {len(batch.added)} records, reused {len(batch.records) - len(batch.added)}, "
          f"{len(batch.warnings)} warnings", flush=True)
    return batch


def navigation(live, kinds, lint):
    """Links for every live record, as `_meta` without revisions, programs, summaries or artifacts."""
    links = lint.realization_links(live)
    nav = {}
    for key in live:
        kind = kinds[key]
        meta = nav[key] = links.get(key, {})
        for field in NAV_FIELDS.get(kind, "").split():
            meta.setdefault(field, [])
        if kind == "object":
            meta["operations"] = {}
    for key in sorted(live, key=str):
        r = live[key]
        kind = kinds[key]
        if kind == "map" and r["definition"]["type"] == "object-operation":
            d = r["definition"]
            nav[d["object"]]["operations"].setdefault(d["operation"], []).append(key)
        if kind == "object":
            for f in r.get("families", []):
                nav[f]["objects"].append(key)
            for edge in r.get("relationships", []):
                nav[edge["object"]]["incoming"].append({**edge, "object": key})
        if kind == "family" and "parent" in r:
            nav[r["parent"]]["families"].append(key)
        if kind == "theorem":
            nav[r["question"]]["theorems"].append(key)
    return nav


def program_file(kind, record):
    """The separate program file of a circuit or of a map defined by a straight-line program."""
    if kind == "circuit":
        return record["file"]
    if kind == "map" and record["definition"]["type"] == "straight-line-program":
        return record["definition"]["file"]
    return None


def program(kind, record, path, lint):
    if kind == "map":
        return lint.program(record["definition"], path)
    return normalized(asdict(lint.circuit_program(record, path)))
