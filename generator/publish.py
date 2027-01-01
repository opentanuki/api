"""Create the v1 responses from a validated catalogue, recomputing only what changed.

Every record has a fingerprint built from the digests of its parts: the
published body, its links, its parsed program, its map summaries and its
native artifacts, together with the digest of the code that assembles them.
Derived files have fingerprints of the same kind. A publication materializes,
validates and encodes only the outputs whose fingerprints differ from the
private publication state, and compares each of them with the published file
to decide its revision. Everything else is carried over without being read.
"""
from bisect import bisect_left
from collections import defaultdict
from dataclasses import dataclass, replace
import os
import re
from pathlib import Path

import rfc8785

from .bounds import IMPLIES, PREDICATE_SEMANTICS, domain_facts, instance, intervals, specialization
from .catalogue import DERIVED, evidence_filter, navigation, program, program_file, result_delta
from .common import digest, encode, inside, require
from .incremental import check_response
from .leaders import project
from .state import Output, Row, content, fingerprint

SUMMARY = "id model measure relation domain parameters assumptions constraints asymptotic value problems".split()
# Kinds whose published body differs from the source record because of the proof filter.
PROOF_KINDS = {"result", "object", "verification", "theorem"}
# Kinds whose `_meta` holds no links.
NO_LINKS = {"result", "verification", "reference", "problem", "model", "measure", "domain", "theorem"}
# Kinds whose changes cannot alter the links of any record.
INERT = {"result", "verification", "reference", "problem", "model", "measure", "question", "domain"}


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


# Why a published record of each kind can leave the selection while the database still holds it.
UNSELECTED = {
    "result": ("It no longer meets the lean-verified publication policy: no passing Lean check covers the whole "
               "claim, or a result that it depends on is not published."),
    "theorem": "It no longer meets the lean-verified publication policy: no reviewed receipt attests its proof.",
    "verification": "None of the statements that it checks is published.",
}


def identity(row):
    return row["id"] + ("/" + str(row["version"]) if row["id"].startswith(("MOD", "MEAS")) else "")


def ident_of(key):
    """The identity of a source key: versioned records use (id, version) keys."""
    return f"{key[0]}/{key[1]}" if isinstance(key, tuple) else key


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


def locate(kind, key, r, lint):
    """The published file that holds a record, with its position inside that file."""
    collection = lint.DIRECTORIES[kind]
    if kind in lint.VERSIONED:
        return f"{collection}.json#{r['id']}/{r['version']}"
    if kind == "domain":
        return f"domains.json#{key}"
    if kind == "problem":
        return f"maps/{r['map']}.json#_meta/problems/{key}"
    return f"{collection}/{key}.json"


@dataclass
class Result:
    """Everything that staging needs, with bytes only for the files that changed."""
    outputs: dict
    writes: dict
    docs: dict
    tables: dict
    table_writes: set
    leaders: dict
    leader_writes: dict
    rows: dict
    removed_rows: set
    stats: dict
    changes: dict
    refresh: list
    remove: list
    full: bool
    materialized: int = 0


class Builder:
    """One publication. Holds the fresh fingerprints and the outputs that differ from the live tree."""

    def __init__(self, records, kinds, paths, lint, proofs, vocabulary, native, prior, update, contract,
                 publication, plan, root, inventory, codes, schema_fps):
        self.records, self.kinds, self.paths, self.lint = records, kinds, paths, lint
        self.proofs, self.vocabulary, self.native, self.prior = proofs, vocabulary, native, prior
        self.update, self.contract, self.publication, self.plan = update, contract, publication, plan
        self.root, self.inventory, self.codes, self.schema_fps = root, inventory, codes, schema_fps
        self.full = plan.full
        self.rows = prior.rows
        self.outputs, self.writes, self.docs = {}, {}, {}
        self.new_rows = {}
        self.materialized = {}

    # Outputs

    def keep(self, path):
        """Carry a published file over unchanged, revalidating it only if its schema changed."""
        info = self.prior.output[path]
        if info.schema:
            sfp = self.schema_fps[info.schema]
            if info.sfp != sfp:
                self.contract.check(info.schema, self.prior.get(path))
                info = replace(info, sfp=sfp)
        self.outputs[path] = info

    def emit(self, path, schema, data, fp=None):
        require(path not in self.outputs, f"Duplicate output {path}")
        raw = encode(data)
        sha = digest(raw)
        old = None if self.full else self.prior.output.get(path)
        sfp = self.schema_fps[schema] if schema else None
        if old and old.sha256 == sha and old.sfp == sfp:
            self.outputs[path] = replace(old, fp=fp)
            return data
        if schema:
            if self.full or not old or old.sha256 == sha:
                self.contract.check(schema, data)
            else:
                check_response(self.contract, schema, data, self.prior.get(path))
        self.outputs[path] = Output("file", sha, len(raw), schema, sfp, fp)
        if self.full or not old or old.sha256 != sha:
            self.writes[path] = raw
            self.docs[path] = data
        return data

    def unchanged(self, path, fp):
        """True when a derived file with this fingerprint is already published."""
        old = self.prior.output.get(path)
        return not self.full and old is not None and old.fp == fp

    # Records

    def source_digest(self, key):
        return self.plan.sources.get(key)

    def program_fp(self, key, kind, r):
        name = program_file(kind, r)
        if name is None:
            return None
        rel = Path(os.path.normpath(self.paths[key].parent / name)).relative_to(self.root).as_posix()
        found = self.inventory.get(rel)
        if found is None:
            found = digest(inside(self.root, rel).read_bytes())
        return fingerprint(self.codes["programs"], rel, found)

    def prior_meta(self, before):
        return {k: v for k, v in before["_meta"].items() if k not in DERIVED}

    def process(self, key, extras=None):
        """Fingerprint one record and materialize it if the fingerprint changed. Returns its document or None."""
        kind, r = self.kinds[key], self.live.get(key)
        ident = ident_of(key)
        row = self.rows.get(ident)
        stale = row if row and row.locator else None
        if key in self.retired:
            life = self.retired[key]
            source = self.records[key]
            stub = {"id": source["id"], "name": label(source)}
            if kind in self.lint.VERSIONED:
                stub["version"] = source["version"]
            body_fp = content(stub)
            parts = dict(body=body_fp, nav=None, prog=None, extra=fingerprint(life), art=None)
        else:
            body_fp = (row.body if key in self.reuse else
                       row.body if (kind not in PROOF_KINDS and self.plan.policy_same and row and row.body
                                    and row.src is not None and row.src == self.source_digest(key))
                       else content(r))
            if self.nav is not None or kind in NO_LINKS:
                nav_fp = fingerprint(self.nav[key] if self.nav is not None and kind not in NO_LINKS else {})
            else:
                nav_fp = row.nav
            if kind == "kernel":
                art_fp = (row.art if self.reuse_artifacts(key) else fingerprint(self.artifacts.get(key, [])))
            else:
                art_fp = None
            parts = dict(body=body_fp, nav=nav_fp, prog=self.program_fp(key, kind, r),
                         extra=fingerprint(extras) if extras is not None else None, art=art_fp)
        fp = fingerprint(self.codes["records"], kind, key in self.retired, *parts.values())
        locator = None if kind == "problem" and key in self.retired else locate(kind, key, self.records[key], self.lint)
        if stale and stale.fp == fp and stale.locator == locator and not self.full:
            self.new_rows[ident] = replace(stale, src=self.source_digest(key), **parts)
            return None
        before = self.prior.record(ident)
        if key in self.retired:
            doc = dict(stub, _meta={"retired": self.retired[key]})
        else:
            body = {k: v for k, v in before.items() if k != "_meta"} if key in self.reuse else r
            if self.nav is not None and kind not in NO_LINKS:
                meta = dict(self.nav[key])
            elif kind in NO_LINKS:
                meta = {}
            else:
                meta = self.prior_meta(before)
            if parts["prog"] is not None:
                if stale and stale.prog == parts["prog"] and "program" in before["_meta"]:
                    meta["program"] = before["_meta"]["program"]
                else:
                    meta["program"] = program(kind, r, self.paths[key], self.lint)
            if kind == "kernel":
                meta["artifacts"] = (before["_meta"]["artifacts"] if self.reuse_artifacts(key)
                                     else self.artifacts.get(key, []))
            if extras is not None:
                meta.update(extras)
            if key not in self.reuse:
                schema = self.lint.SCHEMAS[kind]
                for path, ref, _ in self.lint.references(schema, r, schema):
                    # The v1 assessment records the editor's sources in the
                    # database. A citation is not a published complexity bound.
                    editorial = (kind in ("object", "map", "problem") and self.kinds.get(ref) == "result"
                                 and re.fullmatch(r"(?:complexity_assessment|assessment|specialized_assessments\[\d+\])"
                                                  r"\.based_on\[\d+\]", path))
                    require(editorial or ref in self.live or ref in self.retired,
                            f"{key}.{path}: unpublished target {ref}")
            doc = dict(body)
            doc["_meta"] = meta
        revise(doc, before, self.update)
        self.materialized[ident] = (doc, before)
        self.new_rows[ident] = Row(kind, locator, key in self.retired, doc["_meta"]["revision"],
                                   doc["_meta"]["changed"], fp, self.source_digest(key), **parts)
        return doc

    def revision(self, key):
        row = self.new_rows[ident_of(key)]
        return row.revision, row.changed

    # Publication

    def retire_unselected(self):
        """Retire the published records that the database still holds but that no longer meet the policy.

        A published identifier must always resolve, so such a record keeps its file as a retired record, with the
        status `unverified`, and returns once it is selected again. A published record whose source is gone stops
        the build, since the database retires records instead of deleting them. The previous publication is read
        from the publication state, or from the verified snapshot during an audit. Returns the new identities."""
        if self.prior.docs is not None:
            before = set(self.prior.docs)
        else:
            before = {ident for ident, row in self.rows.items() if row.locator}
        keys = {ident_of(key): key for key in self.kinds}
        gone = sorted(ident for ident in before if ident not in keys)
        require(not gone, f"Published records are missing from the database, which must retire them instead: "
                          f"{gone[:10]}")
        newly = []
        for ident in sorted(before):
            key = keys[ident]
            if key in self.live or key in self.retired:
                continue
            reason = UNSELECTED.get(self.kinds[key], "It no longer meets the publication policy.")
            self.retired[key] = {"status": "unverified", "reason": reason}
            newly.append(ident)
        return newly

    def run(self):
        plan, prior, lint, kinds = self.plan, self.prior, self.lint, self.kinds
        self.skip_links = self.links_unchanged()
        self.reuse, hidden = result_delta(self.records, kinds, plan, self.rows)
        reuse_proofs = (plan.append_only and plan.proofs and plan.same("evidence")
                        and not any(kinds[k] == "reference" for k in plan.added))
        if self.skip_links or reuse_proofs:
            for key, kind in kinds.items():
                row = self.rows.get(ident_of(key))
                if kind in ("object", "theorem") and key not in plan.added and row and row.locator and not row.retired:
                    self.reuse.add(key)
        self.live, self.retired = evidence_filter(self.records, kinds, self.publication, plan.passed,
                                                  self.proofs, self.reuse, hidden=hidden)
        newly = self.retire_unselected()
        require(not (newly and plan.append_only),
                f"Retiring published records needs a publication without --append-only: {newly[:10]}")
        if newly:
            print(f"Retired {len(newly)} published records that no longer meet the publication policy:",
                  ", ".join(newly[:20]) + (" ..." if len(newly) > 20 else ""), flush=True)
        live, retired = self.live, self.retired
        for key, r in live.items():
            if kinds[key] == "object" and key not in self.reuse and not r.get("properties"):
                r.pop("properties", None)
        for key, kind in kinds.items():
            if key not in live and key not in retired:
                self.new_rows[ident_of(key)] = Row(kind, None, False, None, None, None,
                                                   self.source_digest(key), None, None, None, None, None)
        self.nav = None if self.skip_links else navigation(live, kinds, lint)
        if self.nav is not None:
            linked = sorted({kinds[k] for k, links in self.nav.items() if links and kinds[k] in NO_LINKS})
            require(not linked, f"Links for {linked} need a generator update")
        published = {ident_of(k) for k in live} | {ident_of(k) for k in retired}
        missing = {i for i, row in self.rows.items() if row.locator} - published
        require(not missing, f"Missing published records: {sorted(missing)[:10]}")

        views = {k: dict(r, _meta={}) for k, r in live.items() if kinds[k] == "domain"}
        domain_facts(views)
        self.domain_extras = {k: v["_meta"] for k, v in views.items()}
        self.domains_fp = fingerprint(sorted([k, content(live[k]), self.domain_extras[k]] for k in views))

        for name, schema in self.contract.schemas.items():
            self.emit(f"schemas/{name}.schema.json", None, schema)
        vocabulary = dict(self.vocabulary, implies=IMPLIES, predicate_semantics=PREDICATE_SEMANTICS)
        self.emit("vocabulary.json", "vocabulary", vocabulary)
        self.attach_native()
        self.revised_circuits = defaultdict(dict)

        # Assign every revision before the summaries that cite it.
        summaries, problems, instances = defaultdict(list), defaultdict(dict), defaultdict(dict)
        changes = dict(added=set(), changed=set(), retired=set())
        order = sorted(list(live) + list(retired), key=lambda k: (kinds[k] == "map", str(k)))
        maps = [k for k in order if kinds[k] == "map"]
        for key in order[:len(order) - len(maps)]:
            kind = kinds[key]
            doc = self.process(key, self.domain_extras.get(key))
            rev, changed = self.revision(key)
            if kind == "circuit" and doc is not None and changed == self.update and key in live:
                # Native candidates cite circuit revisions.
                self.revised_circuits[self.map_of(key)][key] = rev
            if key in retired:
                if kind not in lint.VERSIONED and kind not in ("domain", "problem"):
                    path = f"{lint.DIRECTORIES[kind]}/{key}.json"
                    self.emit(path, "retired", doc) if doc is not None else self.keep(path)
                continue
            r = live[key]
            if kind == "problem":
                problems[r["map"]][key] = doc if doc is not None else dict(r, _meta={"revision": rev, "changed": changed})
            if kind in ("result", "algorithm", "circuit"):
                mid = r["map"] if kind != "circuit" else live[r["algorithm"]]["map"]
                fixed = dict(live[r["algorithm"]].get("parameters", {})) if kind == "circuit" else {}
                fixed.update(r.get("parameters", {}))
                fixed = specialization(live.get(mid, {}), fixed)
                token = instance(mid, fixed)
                instances[mid][token] = fixed
                if kind == "result":
                    summary = {f: r[f] for f in SUMMARY if f in r}
                    summary.update(revision=rev, instance=token)
                    summaries[mid].append(summary)
            if doc is not None and kind not in lint.VERSIONED and kind not in ("domain", "problem"):
                self.emit(f"{lint.DIRECTORIES[kind]}/{key}.json", kind, doc)
            elif doc is not None and kind == "problem":
                if self.full or doc != self.materialized[ident_of(key)][1]:
                    self.contract.check(kind, doc)
            elif doc is None and kind not in lint.VERSIONED and kind not in ("domain", "problem"):
                self.keep(f"{lint.DIRECTORIES[kind]}/{key}.json")
        for key in maps:
            extras = None if key in retired else dict(
                arity=len(live[key]["inputs"]), problems=problems[key], results=summaries[key])
            doc = self.process(key, extras)
            path = f"maps/{key}.json"
            if doc is not None:
                self.emit(path, "retired" if key in retired else "map", doc)
            else:
                self.keep(path)
            if key not in retired:
                self.map_files(key, extras, instances[key])
        for ident, (doc, before) in self.materialized.items():
            if doc["_meta"]["changed"] == self.update:
                action = "retired" if doc["_meta"].get("retired") else "added" if not before else "changed"
                changes[action].add(doc["id"])

        self.aggregates()
        stats = self.indexes(order)
        self.census()
        return self.result(stats, changes)

    def links_unchanged(self):
        """Links can be reused when only records that never affect links changed."""
        plan = self.plan
        if self.full or not plan.native or not plan.proofs or not plan.same("links") or not plan.same("evidence"):
            return False
        kinds = {self.kinds[k] for k in plan.added} | {self.rows[i].kind for i in plan.removed}
        if not kinds <= INERT:
            return False
        references = {k for k in plan.added if self.kinds[k] == "reference"}
        references |= {i for i in plan.removed if self.rows[i].kind == "reference"}
        for key, kind in self.kinds.items():
            if kind == "object" and references:
                r = self.records[key]
                cited = {a.get("proof", {}).get("reference") for a in r.get("properties", [])}
                cited |= {e.get("proof", {}).get("reference") for e in r.get("relationships", [])}
                if cited & references:
                    return False
        return True

    def reuse_artifacts(self, key):
        return self.plan.native or (self.native.prior is not None and key not in self.plan.added
                                    and self.nav[key]["map"] not in self.native.touched)

    def attach_native(self):
        """Reuse every artifact while the native inputs are unchanged. Otherwise verify the new ones."""
        self.artifacts = {}
        if self.plan.native or self.native.prior is not None:
            for path in self.prior.paths("artifacts/"):
                self.keep(path)
        if self.plan.native:
            return
        if self.native.prior is not None:
            for key in self.plan.added:
                if key in self.live and self.kinds[key] in ("kernel", "implementation"):
                    self.native.touched.add(self.nav[key]["map"])
        holders = {}
        for key, r in self.live.items():
            if self.kinds[key] == "kernel":
                holders[key] = r.get("_meta")
                r["_meta"] = {"artifacts": [], "benchmarks": self.nav[key].get("benchmarks", [])}
        self.native.attach(self.live, self.emit, self.contract)
        for key, previous in holders.items():
            self.artifacts[key] = self.live[key].pop("_meta")["artifacts"]
            if previous is not None:
                self.live[key]["_meta"] = previous

    def map_of(self, key):
        """The map of a live algorithm, circuit, implementation or kernel, as the realization links find it."""
        live = self.live
        r = live.get(key)
        if r is None:
            return None
        kind = self.kinds[key]
        if kind == "kernel":
            r = live.get(r.get("circuit"), {})
        if kind != "algorithm":
            r = live.get(r.get("algorithm"), {})
        return r.get("map")

    def map_files(self, key, extras, found):
        """Bounds, candidates and measurements of one map, each recomputed only when its inputs changed."""
        plan, prior, live = self.plan, self.prior, self.live
        base = f"maps/{key}/"
        rev, changed = self.revision(key)
        meta = dict(self.nav[key]) if self.nav is not None else None
        pending = self.native.delta.get(key, ())
        revised = self.revised_circuits.get(key, {})
        had = prior.exists(base + "kernels.json") and not self.full
        # Edits that could move candidates or measurements reset the native checkpoint before the build.
        reuse = had and (plan.native or (
            self.native.prior is not None and key not in self.native.touched
            and plan.added.isdisjoint(meta["implementations"]) and plan.added.isdisjoint(meta["kernels"])))
        candidates = measurements = None
        if reuse and changed != self.update and not pending and not revised:
            for name in ("kernels.json", "performance.json"):
                self.keep(base + name)
            candidate_fp = prior.output[base + "kernels.json"].fp
        else:
            if reuse:
                candidates = prior.get(base + "kernels.json")["implementations"]
                measurements = prior.get(base + "performance.json")["measurements"]
                if pending:
                    measurements = sorted(measurements + pending, key=encode)
                if any(c["circuit"] in revised for c in candidates):
                    candidates = [dict(c, circuit_revision=revised.get(c["circuit"], c["circuit_revision"]))
                                  for c in candidates]
            else:
                mapping = dict(live[key], _meta=dict(meta, revision=rev))
                self.circuit_revisions(mapping)
                candidates, measurements = self.native.for_map(mapping, live)
            candidate_fp = fingerprint({c["instance"]: c["parameters"] for c in candidates})
            shared = dict(map=key, revision=rev)
            kernels = dict(**shared, implementations=candidates)
            perf = dict(**shared, measurements=measurements)
            token = digest(rfc8785.dumps([kernels, perf]))
            kernels["selection_id"] = perf["selection_id"] = token
            self.emit(base + "kernels.json", "candidates", kernels, fp=candidate_fp)
            self.emit(base + "performance.json", "performance", perf)

        mapping = live[key]
        known = dict(found)
        known.setdefault(key, {})
        for entry in mapping.get("featured_specializations", []):
            fixed = specialization(mapping, entry.get("parameters", {}))
            known[instance(key, fixed)] = fixed
        bounds_fp = fingerprint(self.codes["bounds"], rev, self.new_rows[key].body, extras["results"], known,
                                self.domains_fp, candidate_fp)
        if self.unchanged(base + "bounds.json", bounds_fp):
            self.keep(base + "bounds.json")
            if pending:
                bounds = prior.get(base + "bounds.json")
                require(all(row["instance"] in bounds["instances"] for row in pending),
                        f"{key}: performance row without a candidate instance")
        else:
            if candidates is None:
                candidates = prior.get(base + "kernels.json")["implementations"]
            for candidate in candidates:
                known[candidate["instance"]] = candidate["parameters"]
            view = dict(mapping, _meta={"results": extras["results"]})
            best = intervals(view, self.domain_views(), list(known.values()), self.lint.checks.number)
            bounds = dict(map=key, revision=rev, instances=known, results=extras["results"], intervals=best)
            require(all(row["instance"] in bounds["instances"] for row in pending),
                    f"{key}: performance row without a candidate instance")
            self.emit(base + "bounds.json", "bounds", bounds, fp=bounds_fp)

    def circuit_revisions(self, mapping):
        """Native candidates cite circuit revisions, which the record pass has already assigned."""
        for key in mapping["_meta"].get("circuits", []):
            if key in self.live:
                rev, _ = self.revision(key)
                meta = self.live[key].setdefault("_meta", {})
                meta["revision"] = rev

    def domain_views(self):
        if not hasattr(self, "_domains"):
            self._domains = {k: dict(r, _meta=dict(self.domain_extras[k])) for k, r in self.live.items()
                             if self.kinds[k] == "domain"}
        return self._domains

    def aggregates(self):
        """Models, measures and domains, rebuilt only when a member changed."""
        members = defaultdict(list)
        for key in list(self.live) + list(self.retired):
            kind = self.kinds[key]
            if kind in self.lint.VERSIONED or kind == "domain":
                members[self.lint.DIRECTORIES[kind]].append(key)
        for name in ("models", "measures", "domains"):
            keys = sorted(members[name], key=str)
            fp = fingerprint(self.codes["records"], [[ident_of(k), self.new_rows[ident_of(k)].fp] for k in keys])
            path = name + ".json"
            if self.unchanged(path, fp):
                self.keep(path)
                continue
            group = {}
            for key in keys:
                ident = ident_of(key)
                doc = self.materialized[ident][0] if ident in self.materialized else self.prior.record(ident)
                if name == "domains":
                    group[key] = doc
                else:
                    group.setdefault(doc["id"], {})[str(doc["version"])] = doc
            self.emit(path, name, group, fp=fp)

    def indexes(self, order):
        """Collection indexes, rebuilt only for collections with a changed record."""
        lint, kinds, live, retired = self.lint, self.kinds, self.live, self.retired
        stats = {name: dict(current=0, retired=0) for name in lint.DIRECTORIES.values()}
        changed = {lint.DIRECTORIES[self.rows[i].kind] for i in self.plan.removed if self.rows[i].locator}
        for ident in self.materialized:
            changed.add(lint.DIRECTORIES[self.new_rows[ident].kind])
        for ident, row in self.new_rows.items():
            old = self.rows.get(ident)
            if old is None or old.locator != row.locator or old.retired != row.retired:
                changed.add(lint.DIRECTORIES[row.kind])
        seen = set()
        build = {name: dict(collection=name, ids={}, slugs={}, aliases={}) for name in stats
                 if self.full or name in changed or not self.prior.exists(f"index/{name}.json")}
        for key in order:
            kind = kinds[key]
            r = self.records[key]
            rid = r["id"]
            collection = lint.DIRECTORIES[kind]
            stats[collection]["retired" if key in retired else "current"] += int(rid not in seen)
            seen.add(rid)
            index = build.get(collection)
            if index is None:
                continue
            info = {"collection": collection, "name": label(r)}
            if key in retired:
                info["status"] = retired[key]["status"]
            else:
                if kind == "problem":
                    info["map"] = r["map"]
                if "slug" in r:
                    require(index["slugs"].setdefault(r["slug"], rid) == rid, f"Ambiguous slug: {rid}")
                for alias in r.get("aliases", []):
                    ids = index["aliases"].setdefault(alias, [])
                    if rid not in ids:
                        ids.append(rid)
            index["ids"][rid] = info
        directory = {}
        for collection in sorted(stats):
            path = f"index/{collection}.json"
            directory[collection] = path
            if collection in build:
                self.emit(path, "index", build[collection])
            else:
                self.keep(path)
        self.emit("index.json", "directory", {"collections": directory})
        return stats

    def census(self):
        """Census files come straight from the validated inventory, checked when they or their family change."""
        self.tables, self.table_writes = {}, set()
        names = sorted(self.inventory)
        for key, r in self.live.items():
            if self.kinds[key] != "family" or not r.get("censuses"):
                continue
            own = self.paths[key].relative_to(self.root).as_posix()
            folder = own.rsplit("/", 1)[0] + "/"
            changed = ident_of(key) in self.materialized
            for rel in names[bisect_left(names, folder):]:
                if not rel.startswith(folder):
                    break
                if rel == own:
                    continue
                path = f"families/{key}/{rel[len(folder):]}"
                sha = self.inventory[rel]
                self.tables[path] = (self.root / rel, sha)
                old = self.prior.output.get(path)
                if self.full or old is None or old.fp != sha:
                    self.table_writes.add(path)
                    changed = True
            if changed or self.full:
                folder_path = self.paths[key].parent
                for c in r["censuses"]:
                    require(digest(inside(folder_path, c["table"]).read_bytes()) == c["sha256"],
                            f"{key}: census digest mismatch")

    def result(self, stats, changes):
        if self.plan.native or self.native.prior is not None:
            for prefix in ("binaries/", "checks/"):
                for path in self.prior.paths(prefix):
                    self.tables[path] = (None, self.prior.output[path].fp)
        for path, asset in self.native.assets.items():
            self.tables[path] = asset
            self.table_writes.add(path)
        removed_rows = set(self.rows) - set(self.new_rows)
        rows = {i: row for i, row in self.new_rows.items() if self.full or self.rows.get(i) != row}
        old_files = {p for p, o in self.prior.output.items() if o.kind == "file"} if not self.full else \
            set(self.prior.paths())
        remove = sorted(old_files - self.outputs.keys())
        if self.full:
            refresh = sorted(p for p, raw in self.writes.items()
                             if not self.prior.exists(p) or encode(self.prior.get(p)) != raw)
        else:
            refresh = sorted(self.writes)
        return Result(outputs=self.outputs, writes=self.writes, docs=self.docs, tables=self.tables,
                      table_writes=self.table_writes, leaders={}, leader_writes={}, rows=rows,
                      removed_rows=removed_rows, stats=stats,
                      changes={k: sorted(v) for k, v in changes.items()}, refresh=refresh, remove=remove,
                      full=self.full, materialized=len(self.materialized))


def leaderboards(outputs, writes, docs, prior, contract, leader_delta, rebuild):
    """Recompute a map's leaderboard only when its candidates changed or new rows arrived.

    With `rebuild`, for an audit or without a compatible native checkpoint,
    every board is rebuilt from the measurements, which drops standalone picks
    absent from the inputs. Returns the outputs of all boards and the bytes of
    the recomputed ones.
    """
    leaders, fresh_boards = {}, {}
    for path in sorted(outputs):
        if not (path.startswith("maps/") and path.endswith("/kernels.json")):
            continue
        base = path.removesuffix("kernels.json")
        target = base + "leaders.json"
        mid = path.split("/")[1]
        fresh = path in writes
        had = not rebuild and prior.exists(path)
        if had and not fresh and not leader_delta.get(mid) and target in prior.output:
            leaders[target] = prior.output[target]
            continue
        kernels = docs[path] if fresh else prior.get(path)
        before = None
        if had:
            before = prior.get(target, verify=False)
            require(before["selection_id"] == prior.get(path)["selection_id"], "Stale leaderboard")
        if before:
            rows = leader_delta.get(mid, [])
        else:
            perf = base + "performance.json"
            rows = (docs[perf] if perf in writes else prior.get(perf))["measurements"]
        board = project(kernels, rows, before)
        if not before:
            contract.check("leaders", board)
        raw = encode(board)
        leaders[target] = Output("leaders", digest(raw), len(raw))
        fresh_boards[target] = raw
    return leaders, fresh_boards


def build(records, kinds, paths, lint, proofs, vocabulary, native, prior, update, contract, publication, plan,
          root, inventory, codes, schema_fps, leader_delta=None):
    builder = Builder(records, kinds, paths, lint, proofs, vocabulary, native, prior, update, contract,
                      publication, plan, root, inventory, codes, schema_fps)
    result = builder.run()
    rebuild = plan.full or leader_delta is None or not plan.same("leaders")
    result.leaders, result.leader_writes = leaderboards(result.outputs, result.writes, result.docs, prior,
                                                        contract, leader_delta, rebuild)
    return result
