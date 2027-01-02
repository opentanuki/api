"""Plan a publication from the private publication state, separately from lint's cache."""
from dataclasses import dataclass, field
import os
import subprocess

from . import logstar
from .common import digest, encode, require
from .state import State, content, fingerprint


@dataclass
class Append:
    """What changed since the last publication, and which reusable work is still valid.

    `added` holds records whose source file is new or edited and `removed`
    the identities of records whose source disappeared. `full` means there is
    no usable state, so every output is regenerated and validated.
    """
    added: set
    passed: dict
    native: bool
    proofs: bool
    registry_unchanged: bool = False
    registry_append: bool = False
    registry_base: str | None = None
    full: bool = False
    removed: set = field(default_factory=set)
    sources: dict = field(default_factory=dict)
    policy_same: bool = False
    codes: dict = field(default_factory=dict)
    saved_codes: dict = field(default_factory=dict)
    passed_rows: dict = field(default_factory=dict)
    passed_removed: set = field(default_factory=set)
    append_only: bool = False

    def same(self, group):
        """True when the code behind an output kind is unchanged since the last publication."""
        return not self.full and self.saved_codes.get(group) == self.codes.get(group)


def state_path(out, cache):
    # Never publish this state (it can include evidence for embargoed claims).
    return cache.parent / ("publication-" + digest(os.fsencode(out.absolute())) + ".sqlite3")


def prepare(out, batch, previous, inputs, publication, codes, full=False, append_only=False):
    """Compare the validated catalogue with the state of the live publication.

    Source digests come from the database inventory, so finding the edited
    records costs no reads. Passing verification targets are cached by the
    content of each verification and the digest of the publication policy.
    """
    state = State(state_path(out, batch.cache))
    try:
        return _prepare(state, batch, previous, inputs, publication, codes, full, append_only)
    except BaseException:
        state.close()
        raise


def _prepare(state, batch, previous, inputs, publication, codes, full, append_only):
    usable = bool(previous) and not full and state.bound_to(previous)
    require(usable or not append_only, "No compatible publication checkpoint")
    rows = state.records() if usable else {}
    sources = {key: batch.files.get(source.relative_to(batch.root).as_posix())
               for key, (_, source) in batch.sources.items()}
    idents = {key: f"{key[0]}/{key[1]}" if isinstance(key, tuple) else key for key in sources}
    added = {k for k, i in idents.items() if i not in rows or rows[i].src != sources[k]}
    removed = set(rows) - set(idents.values())
    migrating = isinstance(batch, logstar.Migration)
    if migrating:
        require(append_only and logstar.applies(previous.get("database_revision"), inputs["database_revision"])
                and state.meta.get("policy") == batch.previous_policy and not removed
                and added == logstar.CHANGED and added.intersection(rows) == logstar.EDITED,
                "Incompatible logstar publication checkpoint")
        # All changed citations are already explicit in the delta. Keep the
        # reference's new source digest for publication without invalidating
        # unrelated proof decisions via general reference dependency expansion.
        added.remove(logstar.REFERENCE)
    else:
        require(not append_only or (not removed and all(idents[k] not in rows for k in added)),
                "Edits and removals need a publication without --append-only")
    stored = state.passed() if usable else {}
    passed, passed_rows = {}, {}
    for key, (kind, _) in batch.sources.items():
        if kind != "verification":
            continue
        tag = fingerprint(codes["evidence"], content(batch.records[key]))
        if key in stored and stored[key][0] == tag:
            passed[key] = stored[key][1]
        else:
            require(not migrating, "Missing cached verification during logstar migration")
            passed[key] = [list(item) for item in publication.passed_targets(batch.records[key])]
            passed_rows[key] = (tag, passed[key])
    data = {k: state.meta[k] for k in ("inventory", "registry", "withheld") if usable and k in state.meta}
    plan = Append(added, passed, False, False, full=not usable, removed=removed, sources=sources,
                  policy_same=migrating or (usable and state.meta.get("policy") == batch.policy), codes=codes,
                  saved_codes=state.meta.get("codes", {}) if usable else {}, passed_rows=passed_rows,
                  passed_removed=set(stored) - set(passed), append_only=append_only)
    if usable:
        def unchanged(*names):
            return all(inputs[k] == previous[k] for k in names)
        changed = {batch.sources[k][0] for k in added} | {rows[i].kind for i in removed}
        plan.proofs = unchanged("proof_graphs_revision", "attestations_revision")
        same_registry = unchanged("kernels_revision") and (
            not inputs["kernels_revision"] or not changed.intersection({"implementation", "kernel"}))
        plan.native = (same_registry and unchanged("native_index", "trust_revision") and plan.same("native")
                       and changed.isdisjoint({"kernel", "implementation", "benchmark"}))
        plan.registry_unchanged = plan.registry_append = same_registry
        plan.registry_base = previous["kernels_revision"]
    if migrating:
        require(plan.proofs and plan.saved_codes == codes and not passed_rows and not plan.passed_removed,
                "Unexpected proof or generator change during logstar migration")
    return plan, (state, data), rows


def check_response(contract, schema, current, prior):
    """Reuse independently validated entries in the two unbounded collection indexes."""
    if prior == current:
        return prior
    if prior and "_meta" in current and "_meta" in prior and schema != "retired":
        if ({k: v for k, v in current.items() if k != "_meta"}
                == {k: v for k, v in prior.items() if k != "_meta"}):
            return contract.check_metadata(schema, current, prior)
    if schema == "map" and prior:
        # Edited assessments still share most result and problem summaries.
        old = prior["_meta"]
        meta = dict(current["_meta"])
        known = {r["id"]: r for r in old["results"]}
        meta["results"] = [r for r in meta["results"] if r != known.get(r["id"])]
        meta["problems"] = {k: v for k, v in meta["problems"].items() if v != old["problems"].get(k)}
        contract.check(schema, dict(current, _meta=meta))
    elif schema in ("performance", "candidates") and prior:
        field = "measurements" if schema == "performance" else "implementations"
        seen = {encode(row) for row in prior[field]}
        contract.check(schema, dict(current, **{field: [r for r in current[field] if encode(r) not in seen]}))
    elif schema == "bounds" and prior:
        # Each summary, instance and interval is independently constrained.
        changed = dict(current)
        for field in ("results", "intervals"):
            known = {encode(row) for row in prior[field]}
            changed[field] = [row for row in current[field] if encode(row) not in known]
        changed["instances"] = {k: v for k, v in current["instances"].items()
                                if k not in prior["instances"] or v != prior["instances"][k]}
        contract.check(schema, changed)
    elif schema == "index" and prior:
        changed = dict(current)
        for field in ("ids", "slugs", "aliases"):
            changed[field] = {k: v for k, v in current[field].items() if prior[field].get(k) != v}
        contract.check(schema, changed)
    else:
        contract.check(schema, current)
    return current


NATIVE_SOURCES = {"algorithm", "circuit", "implementation", "kernel", "benchmark"}


def native_reset(plan, prior, records, kinds):
    """True when an edit could move native candidates or measurements between instances.

    Such edits, and changes to the native code, rebuild the native indexes from
    the full inventory, as an audit does. Additions, and map edits that keep the
    input count and scalar ring, reuse the native checkpoint.
    """
    if plan.full:
        return False
    if not plan.same("native"):
        return True
    rows = prior.rows
    if any(rows[i].kind in NATIVE_SOURCES | {"map"} for i in plan.removed):
        return True
    for key in plan.added:
        ident = f"{key[0]}/{key[1]}" if isinstance(key, tuple) else key
        row = rows.get(ident)
        if row is None or not row.locator:
            continue
        kind = kinds[key]
        if kind in NATIVE_SOURCES:
            return True
        if kind == "map" and not row.retired:
            before, r = prior.record(ident), records[key]
            if (len(before["inputs"]), before.get("base_ring")) != (len(r["inputs"]), r.get("base_ring")):
                return True
    return False


def registry(folder, kernels, source, plan, receipt, append_only, *, quarantine=False):
    """Compare new native manifests with new IDs against the combined source lookup."""
    from .common import inside
    from yaml import safe_load

    data = receipt[1]
    prior = data.get("registry")
    withheld = data.setdefault("withheld", {})
    require(quarantine or not withheld, "Withheld native implementations require review")
    if plan and plan.native:
        return {}
    if plan and plan.registry_unchanged and prior is not None:
        return {row["id"]: row for _, row in prior.values() if row["id"] not in withheld}
    # The CLI has pinned a clean tree. A Git diff detects edits and
    # removals without statting, reading or parsing old implementation files.
    if (append_only and plan and getattr(plan, "registry_base", None) and prior is not None
            and (folder / ".git").exists()):
        diff = subprocess.check_output(["git", "diff", "--no-renames", "--name-status", "-z",
                                        plan.registry_base, "HEAD", "--", "kernels/*/*/implementation.yml"],
                                       cwd=folder).decode().split("\0")
        require(all(status == "A" for status in diff[:-1:2]), "Existing manifests changed")
        entries = prior.copy()
        paths = [folder / p for p in diff[1::2]]
    else:
        entries = {}
        paths = sorted((folder / "kernels").glob("*/*/implementation.yml"))
    for p in paths:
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
    if errors and quarantine:
        # A catalogue can reclassify a circuit ahead of a new native release.
        # Keep checking every other field. Never relabel a library or expose
        # a candidate under the wrong algorithm, including on a warm start.
        for directory, m in selected:
            iid = m["id"]
            impl = source.get(iid, {})
            old, new = m["algorithm"], impl.get("algorithm")
            if (old == new or impl.get("circuit") != m["circuit"]
                    or any(source.get(a, {}).get("map") != m["map"] for a in (old, new))):
                continue
            reason = f"{iid}: algorithm {new} differs from {old} in {directory}/implementation.yml"
            if reason in errors:
                withheld[iid] = reason
                print("Withholding native candidate", reason, flush=True)
                errors.remove(reason)
    require(not errors, "\n".join(errors[:20]))
    data["registry"] = entries
    return {row["id"]: row for _, row in entries.values() if row["id"] not in withheld}
