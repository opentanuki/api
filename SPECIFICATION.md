# Open TANUKI API, version 1

The Open TANUKI API publishes the catalogue as static JSON files under
`https://api.opentanuki.com/v1/`, so that programs can read the same records
that the [catalogue website](https://opentanuki.com) shows. This page
provides the full documentation for the Open TANUKI API.

## Terms

**Records and identifiers.** Every entry of the catalogue is a record with a
permanent identifier, whose prefix names its collection: `O` (objects), `M`
(maps), `R` (results), `Q` (problems), `F` (families), `D` (domains), `MOD`
(models), `MEAS` (measures), `A` (algorithms), `C` (circuits), `I`
(implementations), `B` (benchmarks), `P` (references), or `V` (verifications),
followed by at least six digits. Programs store identifiers rather than names or
slugs, since identifiers never change and are never reused.

**Objects and maps.** An object is a structure on which maps are defined, either
a family with parameters, such as the quaternions over a commutative ring, or a
single structure, such as the Monster group, and its field `structure` gives its
kind, such as algebra, group, loop, ring, or representation. A map is a
multilinear or polynomial map with typed inputs, an output, and parameters, and
most maps are operations of an object, such as its multiplication. Complexity
questions about a structure S usually concern multiplication in its algebra
R[S], so that algebra is an object of its own, linked to S.

**Results.** A result is a claim about the cost of computing a map: an exact
value, a lower or upper bound, an asymptotic comparison, or a frontier of
attainable costs, for a measure such as tensor rank. The claim holds in a stated
model of computation, over a stated domain of scalars, and for stated parameter
values and assumptions. Models and measures are versioned, so that refining a
definition does not change what earlier results mean. A problem is a question of
the same form, which may be recorded before any result answers it.

**Properties.** Whereas results concern maps, property assertions concern
objects: each states whether a property such as associativity holds for an
object under stated assumptions, and it links to the Lean proof of that
statement.

**Evidence.** Every published claim has been checked in Lean. The evidence of a
result cites its sources, the Lean declaration that states it, and the
verification record of the run that checked that declaration at a pinned
revision.

**Releases and revisions.** A release is the published state of the catalogue
after an accepted change, and each record carries a revision number that
increases whenever its published content changes.

## Fetching files

Because every file is static, a client fetches it with a plain `GET` relative to
the base URL `https://api.opentanuki.com/v1/`, at a case-sensitive path, and
receives JSON encoded in UTF-8. There are no query parameters, so a client
filters records itself. A path that was never published returns HTTP 404, which
a client checks before decoding, whereas an empty list inside a file is an
answer: the release has no matching entries.

The files are the following, where `{id}` is the identifier of a record and
`{release}` the identifier of a release.

| Path | Contents |
|---|---|
| `manifest.json` | The current release and its predecessor, the source revisions, the record counts, and the snapshot. |
| `index.json` | Identifiers, names, slugs, and aliases, by collection. |
| `domains.json` | Domains of scalars, keyed by identifier. |
| `models.json` | Models of computation, keyed by identifier and then by version. |
| `measures.json` | Measures of cost, keyed by identifier and then by version. |
| `vocabulary.json` | Definitions of the terms used in records, such as properties, predicates, and relationship types. |
| `families/{id}.json` | Family definition, immediate subfamilies, and direct members. |
| `families/{id}/{file}` | Census tables, generators, and certificate files of a census family. |
| `objects/{id}.json` | Construction, parameters, properties, relationships, and associated maps. |
| `maps/{id}.json` | Definition, input and output bindings, result summaries, problems, and related software. |
| `results/{id}.json` | One claim with its hypotheses, evidence, and dependencies. |
| `algorithms/{id}.json` | Procedure, costs, circuits, and implementations. |
| `circuits/{id}.json` | Circuit description and any recorded straight-line program. |
| `implementations/{id}.json` | Software, supported platforms, entry points, and benchmarks. |
| `benchmarks/{id}.json` | Implementations compared, workload, environment, and measurements. |
| `references/{id}.json` | A cited publication, repository, or other source. |
| `verifications/{id}.json` | Checked statements, scope, replay instructions, and run outcomes. |
| `changes.json` | The releases of the last 90 days, newest first. |
| `changes/{release}.json` | The identifiers that one release added, changed, and retired. |
| `releases/{release}/catalogue.json.gz` | Gzip-compressed snapshot of the current or a just-replaced release. |

## Releases and updates

The catalogue changes whenever a contribution is accepted, possibly several
times a day, and each accepted change is published as a new release. A release
is named by the UTC time of its publication in the basic format of ISO 8601,
such as `20261224T153000Z`, so that identifiers sort in the order of
publication. The ordinary paths always show the current release. The manifest
names it and is published last, after all of the release's files are in place,
so it never points to files that are missing.

Revisions tell the versions of a record apart. The field `_meta.revision` starts
at 1 and increases whenever the record's published content changes, and
`_meta.changed` names the release of that change, so a file changes only when
its record does and caches of unchanged records stay valid. Shared files such as
`index.json` change with almost every release and carry `_meta.release` instead.

A client that keeps a local copy updates it from the changelogs instead of
downloading everything again. Each changelog `changes/{release}.json` names the
previous release and lists the identifiers that the release added, changed, and
retired, and `changes.json` lists the releases of the last 90 days, so a client
fetches only the records named since its own release. A copy older than 90 days
is replaced by the current snapshot.

Since clients may keep identifiers in caches, code, and citations, a published
identifier never disappears and is never reused. A record that leaves the
catalogue, because it is merged into another, deprecated, or, for a result,
withdrawn or disputed, is retired instead: its file keeps its identifier and
name and gains `_meta.retired`, which gives the status, the reason, and the
`replaced_by` identifier when there is one. A retired record no longer counts as
evidence or appears in summaries, slugs, or aliases, although a disputed result
can return once the dispute is resolved. HTTP 404 therefore means only that an
identifier was never published.

A client that fetches several current files may receive them from different
releases, since a release can be published between requests and files may be
cached for up to five minutes. Links still resolve, but a map's result summaries
may briefly lag behind its result files, so a client that needs one consistent
view reads the snapshot of the current release instead. The snapshot is a single
gzip-compressed JSON document that holds the index, the vocabulary, the domains,
models, and measures, and every record, retired ones included, but not the
census files. It stays available for one day after a later release replaces it,
long enough for a download to finish. Older releases are not kept, since their
records can be rebuilt from the source commits that their manifests record.

Releases add vocabulary as well as records, such as new kinds of structure or
new properties, so a client ignores fields it does not know and treats
unrecognized values as unknown rather than failing. The format itself is
versioned separately in `api_version`, starting at 1.0.0. Its minor version
increases when the format gains a field, and only a change to a path or to the
meaning of a field requires a new major version, under a new base path such as
`/v2/`.

### The manifest

A client should read the manifest first, since it names the current release and
leads to everything else.

| Field | Meaning |
|---|---|
| `api_version` | Version of the response format, which starts at `1.0.0`. |
| `release` | Identifier of the current release. |
| `previous_release` | Identifier of the release before it. |
| `generated_at` | UTC time of publication in ISO 8601 format. |
| `database_revision`, `proof_graphs_revision`, `api_revision` | Full Git commit identifiers of the three source repositories. |
| `publication_policy` | `lean-verified` for this release series. |
| `statistics` | Numbers of current and of retired identifiers in each collection. |
| `snapshot` | Path `url`, compressed size `size_bytes`, and lowercase hexadecimal `sha256` of the snapshot of the current release. |

## Example lookups

The first lookup goes from an algebra to a checked bound. The second goes from a
group to a bound on its algebra, since complexity questions about a structure
are questions about its algebra.

### The tensor rank of real quaternion multiplication

Quaternion multiplication over the real numbers has tensor rank 8, and a client
finds this value and its proof by reading these files in order.

| File | What to read |
|---|---|
| `index.json` | `objects.quaternions` gives `O000004`, and the entry for `real-numbers` in `domains` gives `D000001`. |
| `objects/O000004.json` | `_meta.operations.multiplication` lists the product map `M000001`. |
| `maps/M000001.json` | `_meta.results` includes the exact rank 8 over `D000001` under the model `MOD000001` and the measure `MEAS000001`, both at version 1. |
| `results/R000003.json` | The statement and evidence identify the sources, the Lean declaration, and the verification `V000002`. |
| `verifications/V000002.json` | The target for `R000003` explains what Lean checked, and the run gives the outcome for that target. |

### The border rank of an elementary abelian group algebra

Multiplication in the group algebra of C_2^4 over the field with two elements
has border rank 16, and a client that starts from the group reads these files in
order.

| File | What to read |
|---|---|
| `index.json` | `objects.elementary-abelian-groups` gives `O000704`, and the entry for `finite-field-2` in `domains` gives `D000003`. |
| `objects/O000704.json` | `_meta.incoming` lists `O000009`, the group algebras of the elementary abelian 2-groups, with the type `algebra-of`. |
| `objects/O000009.json` | `_meta.operations.multiplication` lists the product map `M000015`, the dyadic convolution. |
| `maps/M000015.json` | `_meta.results` includes the exact value 16 over `D000003` for `n = 4`, under the model `MOD000002` and the measure `MEAS000002`, both at version 1. |
| `results/R003551.json` | The evidence names the Lean declaration and the verification `V000007`. |

The algebra states its relationship to the group, which is why the group finds
it in `_meta.incoming`.

## Finding records

The index `index.json` maps the canonical slugs of each collection, such as
`quaternion-multiplication`, to identifiers. Since not every record has a slug,
`ids` lists every published identifier with its collection, its name or title,
its status if it is retired, and, for a problem, its map, while `aliases` maps
other names to arrays of candidate identifiers. The following excerpt shows the
entries for quaternion multiplication.

```json
{
  "maps": {"quaternion-multiplication": "M000001"},
  "ids": {
    "M000001": {"collection": "maps", "name": "Quaternion multiplication"}
  },
  "aliases": {
    "maps": {"Hamilton product": ["M000001"]}
  }
}
```

An alias may have several candidates, because different parts of mathematics
reuse names, and a client then lists them or asks rather than choosing one
silently. Slugs and aliases point only to current records.

A reference to a model or a measure gives an identifier and a version, so that
`{"id": "MOD000001", "version": 1}` selects `models["MOD000001"]["1"]` in
`models.json`. Any parameter values in a reference belong to it and are kept
with it.

## Reading records

Published records keep the field names and meanings of the [database
schemas](https://github.com/opentanuki/database/tree/main/schemas). The API adds
generated fields under `_meta`, which spare a client from computing relations
that would otherwise require reading every record, such as the maps that use an
object. Every record has `_meta.revision` and `_meta.changed` and may have
`_meta.website`, its page on the website, and the other generated fields are the
following.

| Record | Additional fields under `_meta` |
|---|---|
| Family | `families` and `objects` list the immediate subfamilies and the direct members. |
| Object | `maps` lists the maps that use the object, `operations` groups its defining operations by name, and `incoming` lists the relationships that other objects state about it. |
| Map | `arity` counts the independent inputs, `objects` lists the associated objects, `results` holds the result summaries, `problems` maps problem identifiers to their records, and `algorithms`, `circuits`, `implementations`, and `benchmarks` list the records for the map. |
| Algorithm | `circuits` and `implementations` list the realizations of the procedure. |
| Circuit | `program` holds the decoded straight-line program when it is stored in a separate file. |
| Implementation | `benchmarks` lists the comparisons in which the implementation took part. |

So that an unchanged record produces the same file in every release, lists of
identifiers are sorted and free of duplicates, empty lists and dictionaries are
written out as `[]` and `{}`, and ordered data such as inputs and circuit gates
keeps its order.

### Objects and their operations

A map is a defining operation of an object when its `definition.type` is
`object-operation` and its `definition.object` is that object, with
`definition.operation` naming the operation and `definition.bindings` fixing the
object's parameters. The field `_meta.operations` groups these maps by operation
name and so answers a question such as which map multiplies octonions, whereas
`_meta.maps` lists every map that refers to the object, including maps that only
take its elements as inputs.

### Relationships

The field `relationships` records how an object is related to others, each entry
giving a type, the target, the target's parameters in terms of this object's,
and a one-sentence description. `specialization-of` fixes parameters of the
target, as the quaternions are the Cayley-Dickson algebras at n = 2;
`subalgebra-of` and `subfield-of` place the object inside the target;
`isomorphic-to` and `derived-from` relate different constructions; and
`algebra-of`, `lie-algebra-of`, and `representation-of` lead from an algebra, a
Lie algebra, or a representation to the structure it comes from.

A relationship points from the object that states it to its target, and
`_meta.incoming` gives the reverse direction by listing the relationships that
point to an object. An entry with a `proof` field links to the proof-graph node
whose Lean theorem proves it.

### Properties

A property has three possible answers, because the absence of an assertion is
not a denial. An entry in `properties` states whether the property holds when
all of its assumptions hold, or for every admissible choice of parameters when
it has none, and a case that no entry covers is unknown. A search for
noncommutative objects must therefore find assertions that commutativity fails.
The quaternions, for example, are commutative in characteristic two and
noncommutative over the real numbers, so a query that leaves the ring open keeps
both cases.

The `proof` field of an assertion names either a node of a proof graph,
`{"graph": …, "node": …}`, whose Lean theorem proves the assertion or a more
general statement, or a theorem of an external Lean formalization,
`{"reference": …, "declaration": …, "url": …, "label": …}`. The simplicity of
the finite simple groups, for example, cites the formalization of their
classification by Axiom Math. An external formalization proves its theorem for
its own definitions, which its reference and declaration identify.

### Families and censuses

A family groups objects and subfamilies. A census family instead classifies
every member of a kind up to a small size, such as the 144 groups of order at
most 32, in tables rather than records: `censuses` describes one table per field
of scalars, with its columns and SHA-256 digest, and the tables, their
generators, and their certificate files are served under `families/{id}/`.

### Maps and their results

The field `_meta.results` summarizes every published result about a map, so that
a client can compare bounds without fetching each result. An entry copies `id`,
`model`, `measure`, and `relation`, and also `domain`, `parameters`,
`assumptions`, `constraints`, `asymptotic`, and `value` when the result has
them, as in this entry for `R000003`.

```json
{
  "id": "R000003",
  "domain": "D000001",
  "assumptions": [{"parameter": "R", "predicate": "field"}],
  "model": {"id": "MOD000001", "version": 1},
  "measure": {"id": "MEAS000001", "version": 1},
  "relation": "exact",
  "value": 8
}
```

The map's problems are embedded under `_meta.problems`, keyed by identifier.

### Algorithms, circuits, implementations, and benchmarks

These collections describe how bounds are realized: procedures with their costs,
explicit circuits and straight-line programs, software with its platforms and
entry points, and measured comparisons of implementations. Version 1 describes
this software without serving or running it, and the collections may be empty in
early releases.

## Combining results

A map usually has many results, and the following rules decide which of them
answer a given question. Every client follows them, since a result applied
outside its hypotheses, or compared with one that answers a different question,
overstates what is known.

A result applies to a case only when the case satisfies all of its hypotheses:
its domain, parameter values, assumptions, and constraints. A bound for every
field therefore applies over the real numbers, but a bound over the real numbers
says nothing about other fields. A result whose conditions a client cannot
decide is kept apart rather than guessed at.

Results that apply are comparable only when they share the map, model, measure,
versions, parameter values, and constraints, so a question that leaves the model
open is several questions, answered separately.

Among comparable results, the greatest lower bound and the least upper bound
give the best known interval, and an exact value supplies both. A lower bound
above an upper bound is a conflict, which a client reports with its sources.
Formulas that cannot be compared, such as two formulas in n neither of which is
smaller for every n, remain separate candidates, each with its supporting
identifiers.

An unknown value is `null` (`None` in Python), never zero, since zero is a valid
cost. Asymptotic comparisons, feasibility claims, and Pareto frontiers stay
apart from scalar bounds, and a list of attainable points does not show that a
frontier is complete.

Because releases keep adding results, an answer holds as of a release. A client
that stores or reports one keeps the identifiers and revisions of the results
that support it, so that the answer can be checked later and updated when a
release improves it.

## What a release guarantees

Every published result and property assertion is checked in Lean, in the
catalogue's own proofs or in an external formalization, by a check that covers
the whole claim. The manifest names this policy `lean-verified`, and a record
that stops meeting it is retired rather than kept without proof. The policy
covers claims, not descriptions: definitions and descriptive metadata need no
proof, and benchmark measurements describe experiments rather than prove bounds.
The selection rules are in [BUILDING.md](BUILDING.md).
