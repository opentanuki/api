# Open TANUKI API, version 1

This API publishes [Open TANUKI](https://opentanuki.com), an open database for
algebraic complexity theory and arithmetic algorithms, as static JSON files
under `https://api.opentanuki.com/v1/` for programs that look up objects, maps,
and Lean-verified bounds on their complexity or that need compiled code for a
calculation. Every file is read with a plain HTTP `GET` and filtered by the
client, since no server answers queries, and the website and the Python package
`opentanuki` read the same files as any other client. A lookup of mathematics
never loads native code: a client that only reads results relies on published
proofs, while a client that runs a kernel must also trust a signed library, and
the API keeps the two apart.

This page specifies the contract on which clients rely: the paths and formats of
the files, how updates are published, how results combine into an answer to a
question, and how native code is chosen and verified before it runs. The fields
of the records themselves are defined by the [documentation of the Open TANUKI
database](https://github.com/opentanuki/database/blob/main/docs/catalogue.md)
and by the schemas that the API serves, the way the files are produced is
described in [BUILDING.md](BUILDING.md), and the [`opentanuki`
package](https://github.com/opentanuki/opentanuki) is one client that follows
the rules given here.

The page has eight parts:

1. **What Open TANUKI publishes.** The API serves one file per record of the
   Open TANUKI database, and every record has a permanent identifier.
2. **Fetching files.** Each file has a fixed path, and hosts and clients follow
   a few rules of HTTP so that caches stay correct.
3. **Keeping up with updates.** The Open TANUKI database changes several times a
   day, and the manifest, the change logs, and the snapshots let a client follow
   it without mixing states.
4. **Reading records.** Generated fields link each record to the rest of Open
   TANUKI, from objects and their operations to problems and complexity
   assessments.
5. **Combining results.** A fixed set of rules decides which results answer a
   question and what they establish together.
6. **Two lookups from start to finish.** Two worked lookups show how the files
   of the first five parts fit together.
7. **Native code.** A client chooses a kernel from its candidates, measurements,
   and leaderboard and verifies its library before running it.
8. **What publication guarantees.** Every published claim has been checked in
   Lean, while descriptions, measurements, and assessments make no claim that a
   proof could check.

## What Open TANUKI publishes

Open TANUKI is a collection of records, each with a permanent identifier, and
the API serves every record as a file of its own, so that a client fetches
exactly the records it needs.

**Identifiers.** A program refers to a record by its identifier, the one name of
the record that never changes. An identifier is a prefix that names the
collection of the record, followed by at least six digits:

| Prefix | Collection | A record holds |
| --- | --- | --- |
| `O` | objects | a structure, such as an algebra, a group, or a loop |
| `M` | maps | a multilinear or polynomial map |
| `D` | domains | a domain of scalars, such as the real numbers |
| `MOD` | models | a model of computation |
| `MEAS` | measures | a measure of cost |
| `R` | results | a claim about the cost of computing a map |
| `Q` | problems | a complexity question about a map |
| `QM` | questions | a question about a measure across maps |
| `T` | theorems | an answer to a question |
| `F` | families | a group of objects, or a census |
| `A` | algorithms | a procedure for computing a map |
| `C` | circuits | the fixed operations of a procedure |
| `I` | implementations | code that realizes a procedure |
| `K` | kernels | one native routine for one instruction set |
| `S` | software | a library or package |
| `B` | benchmarks | a comparison of implementations |
| `P` | references | a cited publication, repository, or other source |
| `V` | verifications | the record of a check run in Lean |

Identifiers are never changed or reused, whereas a name or a slug can change
when a record is corrected, so programs keep identifiers in caches, code, and
citations and resolve names only for people.

**Objects and maps.** Objects are the structures that Open TANUKI describes, and
maps are the computations defined on them. An object is either a family with
parameters, such as the quaternions over a commutative ring, or a single
structure, such as the Monster group, and its field `structure` gives its kind,
such as algebra, group, loop, ring, or representation. A map is a multilinear or
polynomial map with typed inputs, an output, and parameters, and most maps are
operations of an object, such as its multiplication. The complexity questions
about a group, a loop, or a semigroup S concern multiplication in its algebra
R[S] over a ring R of scalars, so that algebra is an object of its own, linked
to S.

**Results.** A result states one cost of one map under explicit hypotheses. The
cost is given by a *measure*, such as tensor rank, in a *model* of computation,
such as bilinear algorithms, over a *domain* of scalars, such as the real
numbers, and for stated parameter values and assumptions. A result can give an
exact value, a lower or an upper bound, an asymptotic comparison, a statement
about the frontier of attainable costs, or a claim of feasibility. Models and
measures are versioned, so that refining a definition never changes what an
earlier result means.

**Problems, questions, and theorems.** A *problem* is the question that results
about one map address: it fixes the map, a model, a measure, and an objective,
such as the exact value or the complete frontier, and it can be recorded before
any result answers it. Questions and theorems play the same roles for a measure
across many maps: a *question* asks, for example, whether tensor rank is
additive, and a *theorem* answers it under stated hypotheses.

**Properties and assessments.** Objects carry property assertions, which are
proved, and objects and maps carry complexity assessments, which are editorial.
A *property assertion* states that a property, such as associativity, holds or
fails for an object under stated assumptions, and it links to the Lean proof of
that statement. A *complexity assessment* rates how well the principal
complexity questions about a map or an object are understood, as well
understood, significant progress, or little known, and it gives its date, the
problems it judges, the results it rests on, and a written justification. Two
further statuses are derived rather than recorded: a map or an object is nothing
known when a recorded search of the literature found no result and unassessed in
every other case without a judgment.

**Evidence.** Every published result, theorem, and property assertion has been
checked in Lean, and its record shows how. The evidence of a result names its
sources, the Lean declaration that states it, and the verification record of the
run that checked that declaration at a pinned revision, and [What publication
guarantees](#what-publication-guarantees) states the policy in full.

**Code.** Five kinds of record lead from a mathematical procedure to the bytes
that a computer runs. An *algorithm* describes a procedure for computing a map,
a *circuit* fixes its operations, an *implementation* realizes the procedure in
code, a *kernel* is one native routine of an implementation for a particular
instruction set, and an *artifact* is a compiled library that contains one or
more kernels. An artifact is identified by the SHA-256 digest of its bytes,
which names the same library across every update of Open TANUKI.

## Fetching files

Every file has a fixed, case-sensitive path relative to the base URL
`https://api.opentanuki.com/v1/`, and every file except the snapshots and the
files of census families and native libraries is UTF-8 JSON.

A client checks the HTTP status before decoding a response and treats a failed
request as saying nothing about the mathematics. An empty list in a successful
response means that Open TANUKI has no matching entries, whereas a failure means
only that the file was not read, so it can never show that a value is unknown.
In the paths below, `{id}` is a record identifier, `{update}` the identifier of
a publication, `{digest}` a SHA-256 digest written as 64 lowercase hexadecimal
digits, and `{collection}` the name of a collection, such as `maps`.

The files fall into five groups, listed in the order in which a client usually
meets them:

| Group | Path | Contents |
| --- | --- | --- |
| Entry points | `manifest.json` | The current update, the source commits, the counts of records, and the location of the snapshot. |
| | `manifest.signed.json` | The exact bytes of `manifest.json` in a signature envelope. |
| | `index.json` | The collection names and the paths of their indexes. |
| | `index/{collection}.json` | The slugs, aliases, and identifiers of one collection, such as `index/maps.json`. |
| | `schemas/{name}.schema.json` | The JSON Schema 2020-12 of one v1 document type. |
| | `vocabulary.json` | The terms used in records, such as properties, predicates, and relationship types. |
| | `domains.json` | The domains of scalars, keyed by identifier. |
| | `models.json`, `measures.json` | The models of computation and the measures of cost, keyed by identifier and then by version. |
| Records | `objects/{id}.json` | The construction, parameters, properties, relationships, and maps of an object. |
| | `maps/{id}.json` | The definition, inputs, and output of a map, with its result summaries, problems, and related code. |
| | `results/{id}.json` | One claim with its hypotheses, evidence, and dependencies. |
| | `problems/{id}.json` | One complexity question about a map. |
| | `questions/{id}.json`, `theorems/{id}.json` | A question about a measure, and the statement, scope, answer, and evidence of a theorem. |
| | `families/{id}.json` | The definition of a family, its immediate subfamilies, and its direct members. |
| | `families/{id}/{file}` | The tables, generators, and certificate files of a census family. |
| | `algorithms/{id}.json`, `circuits/{id}.json` | A procedure with its costs, and the operations of a circuit with any straight-line program. |
| | `implementations/{id}.json`, `kernels/{id}.json` | The source, language, and entry points of code, and one routine with its hardware requirements. |
| | `software/{id}.json`, `benchmarks/{id}.json` | A library or package, and a comparison of implementations with its workload and environment. |
| | `references/{id}.json`, `verifications/{id}.json` | A cited source, and the statements checked by a Lean run with their outcomes. |
| Map files | `maps/{id}/bounds.json` | The result summaries of a map and its best known intervals. |
| | `maps/{id}/kernels.json` | The native candidates of a map, grouped by implementation. |
| | `maps/{id}/performance.json` | The timing and error measurements of those candidates. |
| | `maps/{id}/leaders.json` | The current winners among the kernels of a map. |
| | `maps/{id}/leaders.signed.json` | The exact bytes of `leaders.json` in a signature envelope. |
| Downloads | `binaries/{digest}.so` | The immutable native library named by a signed descriptor. |
| | `checks/{digest}.json` | The build stability report, including the artifact digest. |
| | `artifacts/{digest}.json` | The signed download and compatibility information of a native library. |
| Updates | `changes.json` | The updates of the last 90 days, newest first. |
| | `changes/{update}.json` | The records and derived files that one update changed. |
| | `snapshots/{update}/catalogue.json.gz` | A compressed copy of the whole Open TANUKI catalogue at one update. |

A client usually starts from the manifest to learn which publication it is
reading or from a single collection index to resolve a name.

### HTTP behaviour

Mutable files are revalidated on every read, so that a cache never serves
outdated records. Hosts send `Cache-Control: no-cache` and an ETag with these
files, and a client sends the cached ETag in `If-None-Match` and reuses its
cached body when the host answers with status 304. On a host without validators,
comparing the update identifier of the manifest serves the same purpose, since
every publication has a new one.

Browsers can read the API, because public hosts allow cross-origin requests
without credentials. They answer `GET` and `HEAD` with
`Access-Control-Allow-Origin: *`, expose the ETag, and allow `If-None-Match` in
preflight requests, so that the website and notebooks cache files in the same
way as any other client.

### Schemas

Every published document has a JSON Schema 2020-12 under `schemas/`, and these
schemas define the wire format of v1 independently of the schemas that the
database uses for its own records, so that the database can change how it stores
a record without changing what a client receives. The schema of a record takes
the singular name of its collection, such as `map` for a file under `maps/`, and
the other documents use these schemas:

| Document | Schema |
| --- | --- |
| A retired record | `retired` |
| `domains.json`, `models.json`, `measures.json` | `domains`, `models`, `measures` |
| `vocabulary.json` | `vocabulary` |
| `index.json`, `index/{collection}.json` | `directory`, `index` |
| An entry of `_meta.results` | `summary` |
| `bounds.json`, `kernels.json`, `performance.json`, `leaders.json` | `bounds`, `candidates`, `performance`, `leaders` |
| A signed file, and the decoded payload of an artifact record | `envelope`, `descriptor` |
| `changes.json`, `changes/{update}.json` | `changes`, `change` |
| The decompressed snapshot | `snapshot` |
| `manifest.json` | `manifest` |

A client that validates what it reads uses these schemas rather than those of
the database, since only the schemas of the API are part of the contract.

## Keeping up with updates

Open TANUKI is published continuously, sometimes several times a day, always at
the same URLs, so a client stays current by following publications rather than
releases.

Publishing a new result requires no package upgrade, library build, or database
tag, and the API version changes only when the format of the files changes. What
a client compares instead is the publication itself, which the manifest
identifies, and the revisions of the records in its cache.

### The manifest

A refresh starts at the manifest, which describes the latest successful
publication. Its field `update` is an opaque identifier of that publication,
which a client compares only for equality, and `previous_update` gives the order
of publications. The manifest is also published as a signed copy,
`manifest.signed.json`, which a client verifies as described under [Downloading
and verifying libraries](#downloading-and-verifying-libraries) before trusting
any of its fields. The manifest has these fields:

| Field | Meaning |
| --- | --- |
| `api_version` | The version of the format, which starts at `1.0.0`. |
| `update` | The unique identifier of this publication. |
| `previous_update` | The identifier of the preceding publication, or `null` for the first. |
| `generated_at` | The time of publication, in UTC and ISO 8601 format. |
| `sequence` | A positive integer that increases with every publication, against rollback. |
| `expires` | The time, in UTC and ISO 8601 format, after which a client rejects this manifest. |
| `database_revision`, `proof_graphs_revision`, `api_revision` | The full commit identifiers of the sources. |
| `kernels_revision` | The commit of the kernel registry, or `null` before native code is published. |
| `native_index` | The digest of the inventory of artifacts and measurements, or `null` when there is none. |
| `publication_policy` | `lean-verified`, the policy for mathematical claims. |
| `signing_keys` | The identifiers of the active signing keys. |
| `revocations` | The cumulative arrays `keys` and `artifacts` of revoked key identifiers and digests. |
| `trust_revision`, `attestations_revision` | The digests of the trust policy and of the reviewed proof receipts. |
| `statistics` | The numbers of current and of retired identifiers in each collection. |
| `snapshot` | The relative `url`, the compressed `size_bytes`, and the lowercase `sha256` of the current snapshot. |

The revision fields pin every source to a full commit, so that each publication
can be rebuilt from its inputs and checked.

### Revisions and change logs

Each record carries a revision that increases only when its published content
changes. `_meta.revision` starts at 1, `_meta.changed` names the update that
last changed the record, and a record that did not change keeps its bytes
exactly, so its ETag stays valid and a client never needs to fetch it again.

The change logs list exactly what each update touched, and applying them in
order brings a cache up to date. `changes.json` holds the current `update` and
an array `updates` of the updates of the last 90 days, newest first, and each
`changes/{update}.json` gives `update`, `previous_update`, and `generated_at`,
the identifiers of the records `added`, `changed`, and `retired`, and the paths
of derived files to `refresh` and to `remove`. Derived files can change without
any record changing, as a performance index does after a new timing report. A
client applies the logs oldest first, fetches the affected paths again, and
saves its new position only after every step has succeeded. When the chain has a
gap, it instead refreshes from the current snapshot or discards its cached
lookups and fetches them again as needed.

### Snapshots

The snapshot is one compressed file that holds a whole publication, and it is
the only way to read many files from the same state, since the current paths can
change between two requests. A client verifies its size and SHA-256 digest
against the manifest before decoding it. After decompression it is a JSON object
with `update` and `files`, keyed by relative path, and its files include every
record and retired record, the lookup tables, the map files other than
leaderboards, and the referenced artifact records. Census files, leaderboards,
native libraries, change logs, and the manifest are fetched separately. Each
snapshot remains available for one day after it is replaced, so a client whose
snapshot has expired reads the manifest again.

### Retired records

A record that leaves the Open TANUKI catalogue is retired, never deleted, so
that every published identifier still resolves. A record is retired when it is
merged into another or deprecated, and a result also when it is withdrawn or
disputed. A result, a theorem, or a verification that no longer meets the
publication policy of [What publication
guarantees](#what-publication-guarantees) is retired with the status
`unverified`. Its file keeps its identifier and name and gains `_meta.retired`,
which gives the status, the reason, and the identifier `replaced_by` when there
is one. A retired record no longer counts as evidence and no longer appears in
summaries, slugs, or aliases, and a disputed or unverified record can return
once the dispute is resolved or a new check passes.

Only files that are not records can disappear: an expired snapshot or a removed
library can return status 404 while the records that refer to it remain.

### Versioning

Additions to the format never break a client, and an incompatible change gets a
new base path, such as `/v2/`. A client ignores descriptive fields that it does
not recognize, but an execution requirement that it does not recognize makes a
kernel ineligible, because running code safely depends on understanding every
condition the code imposes. The API stays at version 1.0.0 through the first
public release, and after it each additive change advances the minor version.

## Reading records

The schemas define each record, and generated fields under `_meta` link it to
the rest of the Open TANUKI catalogue.

Every record has the generated fields `_meta.revision` and `_meta.changed`, and
most kinds of record have further links, which the database only implies and
which the API computes once for every client:

| Record | Further fields under `_meta` |
| --- | --- |
| Domain | `facts`, the implied types, and `belongs_to`, the domains that cover it. |
| Family | `families` and `objects`, the immediate subfamilies and the direct members. |
| Object | `maps`, the maps that use the object; `operations`, its defining operations grouped by name; and `incoming`, the relationships that other objects state about it. |
| Map | `arity`, the number of independent inputs; `objects`, the associated objects; `results`, the result summaries; `problems`, the problem records keyed by identifier; and `algorithms`, `circuits`, `implementations`, `kernels`, `software`, and `benchmarks`, the related records. |
| Algorithm | `circuits` and `implementations`, the realizations of the procedure. |
| Circuit | `program`, the decoded straight-line program when it is stored in a separate file, and `implementations`, the code that evaluates it. |
| Implementation | `kernels` and `benchmarks`, its routines and the comparisons that include it. |
| Kernel | `artifacts`, the digests of the libraries that contain it. |
| Question | `theorems`, the published answers. |

The most used are `operations` and `incoming` on objects and `results` on maps,
which the sections below describe.

Lists are written in a fixed form, so that a file whose content has not changed
keeps its bytes. Lists of identifiers are sorted and free of duplicates, empty
lists and dictionaries are written out as `[]` and `{}`, and ordered data, such
as the inputs of a map and the gates of a circuit, keeps its order.

### Finding a record by name

The collection indexes turn names into identifiers. The root `index.json` maps
the name of each collection to the path of its index under `collections`, and
each `index/{collection}.json` contains `collection`, `slugs`, `ids`, and
`aliases`. The table `slugs` maps canonical slugs to identifiers, `ids` gives
every published identifier with its collection, its name or title, its status
when it is retired, and its map when it is a problem, and `aliases` maps other
names to arrays of candidate identifiers. This excerpt is from
`index/maps.json`:

```json
{
  "collection": "maps",
  "slugs": {"quaternion-multiplication": "M000001"},
  "ids": {
    "M000001": {"collection": "maps", "name": "Quaternion multiplication"}
  },
  "aliases": {
    "Hamilton product": ["M000001"]
  }
}
```

An alias can have several candidates, because different parts of mathematics
reuse names, and a client then lists them or asks rather than choosing one.
Slugs and aliases point only to current records, so a retired record is found
only by its identifier.

A reference to a model or a measure gives an identifier and a version together,
so that `{"id": "MOD000001", "version": 1}` selects `models["MOD000001"]["1"]`
in `models.json`. Any parameter values in such a reference belong to it and are
kept with it.

### Objects, operations, and relationships

The defining operations of an object are grouped by name under
`_meta.operations`, which answers a question such as which map multiplies the
octonions. A map is a defining operation of an object when its `definition.type`
is `object-operation` and its `definition.object` is that object, with
`definition.operation` naming the operation and `definition.bindings` fixing the
parameters of the object. The broader list `_meta.maps` holds every map that
refers to the object, including maps that only take its elements as inputs.

The relationships of an object point from it to other objects, and
`_meta.incoming` lists the relationships that point to it. Each entry of
`relationships` gives a type, the target, the parameters of the target in terms
of those of the object, and a one-sentence description, and `vocabulary.json`
defines every type. A `specialization-of` fixes parameters of the target, as the
quaternions are the Cayley-Dickson algebras at n = 2, and an `algebra-of` leads
from an algebra to the structure it comes from, which is how a group finds its
group algebra. An entry with a `proof` field links to the proof-graph node whose
Lean theorem proves it.

### Properties

A property has three possible answers, holds, fails, and unknown, because the
absence of an assertion is not a denial. An entry of `properties` states whether
the property holds when all of its assumptions hold or for every admissible
choice of parameters when it has none, and a case that no entry covers is
unknown. A search for noncommutative objects therefore looks for assertions that
commutativity fails: the quaternions are commutative in characteristic two and
noncommutative over the real numbers, so a query that leaves the ring open keeps
both cases.

Every assertion names its Lean proof in its `proof` field, either as a node of a
proof graph, `{"graph": ..., "node": ...}`, whose Lean theorem proves the
assertion or a more general statement, or as a theorem of an external
formalization, `{"reference": ..., "declaration": ..., "url": ..., "label":
...}`. The simplicity of the finite simple groups, for example, cites the
formalization of their classification by Axiom Math. An external formalization
proves its theorem for its own definitions, which its reference and declaration
identify.

### Families and censuses

A family groups objects and subfamilies, and a census family classifies every
member of a kind up to a small size, such as the 144 groups of order at most 32,
in tables rather than records. Its field `censuses` describes one table for each
field of scalars, with its columns and SHA-256 digest, and the tables, the
programs that generated them, and their certificate files are served under
`families/{id}/`.

### Maps, results, and problems

The field `_meta.results` summarizes every published result about a map, so that
a client can compare bounds without fetching each result. A summary copies `id`,
`revision`, `instance`, `model`, `measure`, and `relation` and, when the result
has them, `domain`, `parameters`, `assumptions`, `constraints`, `asymptotic`,
and `value`, and a client follows its identifier to the result for the statement
and the evidence. This is the summary of revision 1 of `R000003`:

```json
{
  "id": "R000003",
  "revision": 1,
  "instance": "M000001",
  "domain": "D000001",
  "assumptions": [{"parameter": "R", "predicate": "field"}],
  "model": {"id": "MOD000001", "version": 1},
  "measure": {"id": "MEAS000001", "version": 1},
  "relation": "exact",
  "value": 8
}
```

Each result names the problems it addresses and its role for each, one of
`resolves`, `lower-bound`, `upper-bound`, `special-case`, and
`partial-progress`. A result that restricts the domain, the parameters, or the
assumptions of a problem can only be a special case of it, so a role other than
`special-case` means that the result holds in the full generality of the
problem. The problems of a map are embedded under `_meta.problems`, keyed by
identifier, and each is also served as `problems/{id}.json`.

The file `maps/{id}/bounds.json` holds the same summaries together with the best
known intervals. It contains the identifier and revision of the map, the
`results` array of `_meta.results`, an `instances` object keyed by instance, and
the precomputed `intervals`, which [Instances and
intervals](#instances-and-intervals) describes.

### Complexity assessments

A complexity assessment records an editorial judgment of how well the principal
complexity questions about a map or an object are understood, and its
justification says why. The field `complexity_assessment` gives the `status`,
one of `well-understood`, `significant-progress`, and `little-known`, together
with its `date`, the `core_problems` it judges, the results it is `based_on`, a
`justification` in prose, and the `remaining_questions`. The field
`specialized_assessments` holds further judgments, each limited to one domain or
to fixed parameter values. A map or an object without an assessment has one of
the two derived statuses described under [What Open TANUKI
publishes](#what-open-tanuki-publishes).

An assessment rests on results but is not itself a result, so a client that
needs proved statements reads the results. Its `based_on` list can name results
that are recorded in the public database but not published here, because they do
not yet have a Lean proof, and a client treats such identifiers as references to
the database rather than as published evidence.

### Instances and intervals

An *instance* is a map with fixed parameters, and its key is built in the same
way in result summaries, kernel candidates, measurements, and intervals. The
identifier of the map alone stands for no fixed parameters. When every fixed
parameter has a name made of ASCII letters and an integer value, the key appends
`__`, the name, and the value of each parameter in sorted order of names, as in
`M000013__n4`. Otherwise it appends `__x-` and the SHA-256 digest of the
parameters, written as compact UTF-8 JSON with sorted keys. The scalar domain is
not part of the key but a separate part of each lookup, so that the same size
can be compared over several fields, and a general result can contribute to the
interval of a more specific instance.

The files `vocabulary.json` and `domains.json` give everything needed to decide
whether a hypothesis holds. `vocabulary.json` gives the direct implications
between types in `implies` and, in `predicate_semantics`, the subject,
operation, and operands of each assumption predicate: the operations `eq`, `ne`,
`lt`, `le`, `gt`, and `ge` compare the subject with `value`, and
`remainder-equals` compares its remainder modulo `modulus` with `value`. Each
domain in `domains.json` gives its characteristic when it is known, its implied
types in `_meta.facts`, and the domains that cover it in `_meta.belongs_to`, so
that the field of four elements belongs to the fields of characteristic two. A
predicate that needs information beyond these fields stays conditional, and the
operation `requires-review`, which custom conditions use, always needs an
explicit judgment.

The intervals of `bounds.json` are precomputed only where the answer is
decidable. They cover the recorded instances of a map whose parameters, other
than the scalar domain, are all fixed to integers, and they use only numeric
claims with decidable hypotheses. Each row gives the instance, parameters,
domain, model, and measure, any applicable `constraints`, the values `lower`,
`upper`, and `exact`, the supporting `lower_results` and `upper_results`, and
`conflict`, which is true when a lower bound exceeds an upper bound and which a
client reports to its caller. Symbolic, conditional, and asymptotic claims and
claims about other parameter values are read from the results themselves.

## Combining results

A map usually has many results, and the rules below decide which of them answer
a given question. Every client follows them, since a result applied outside its
hypotheses or compared with one that answers a different question overstates
what is known.

A result applies to a case only when the case satisfies all of its hypotheses:
its domain, its parameter values, its assumptions, and its constraints. A bound
for every field therefore applies over the real numbers, but a bound over the
real numbers says nothing about other fields, and a result whose conditions a
client cannot decide is kept apart rather than guessed at.

Results that apply can be compared only when they share the map, the model, the
measure, their versions, the parameter values, and the constraints. A question
that leaves the model open is therefore several questions, each answered
separately.

Among comparable results, the greatest lower bound and the least upper bound
give the best known interval, and an exact value supplies both. A lower bound
above an upper bound is a conflict, which a client reports together with its
sources. Formulas that cannot be compared, such as two formulas in n neither of
which is smaller for every n, remain separate candidates, each with its
supporting identifiers.

An unknown value is `null` (`None` in Python), never zero, since zero is a valid
cost. Asymptotic comparisons, feasibility claims, and statements about frontiers
stay apart from scalar bounds, and a list of attainable points does not show
that a frontier is complete.

When the comparable lower and upper bounds coincide, a client returns their
common value as exact and cites both results. Otherwise an exact lookup without
applicable evidence returns `null`, and a client evaluates only formulas that it
supports, with all of their inputs known.

An answer carries the update identifier and the identifiers and revisions of the
results behind it, so that it can be checked and recomputed. A client recomputes
it when the applicable results or their hypotheses change.

## Two lookups from start to finish

Two lookups show how the files fit together, one from an algebra to a checked
bound and one from a group to its group algebra.

### The tensor rank of real quaternion multiplication

Quaternion multiplication over the real numbers has tensor rank 8, and a client
finds this value and its proof by reading five files in order:

| File | What to read |
| --- | --- |
| `index/objects.json`, `index/domains.json` | `slugs.quaternions` gives `O000004`, and `slugs.real-numbers` gives `D000001`. |
| `objects/O000004.json` | `_meta.operations.multiplication` lists the product map `M000001`. |
| `maps/M000001.json` | `_meta.results` includes the exact rank 8 over `D000001`, under the model `MOD000001` and the measure `MEAS000001`, both at version 1. |
| `results/R000003.json` | The statement and the evidence identify the sources, the Lean declaration, and the verification `V000002`. |
| `verifications/V000002.json` | The target for `R000003` says what Lean checked, and the run gives the outcome for that target. |

The client then holds the value, the hypotheses under which it holds, and the
chain of records that leads to the Lean check.

### The border rank of an elementary abelian group algebra

Multiplication in the group algebra of the elementary abelian group C_2^4 over
the field with two elements has border rank 16, and a client that starts from
the group reaches this value through its group algebra:

| File | What to read |
| --- | --- |
| `index/objects.json`, `index/domains.json` | `slugs.elementary-abelian-groups` gives `O000704`, and `slugs.finite-field-2` gives `D000003`. |
| `objects/O000704.json` | `_meta.incoming` lists `O000009`, the group algebras of the elementary abelian 2-groups, with the type `algebra-of`. |
| `objects/O000009.json` | `_meta.operations.multiplication` lists the product map `M000015`, the dyadic convolution. |
| `maps/M000015.json` | `_meta.results` includes the exact value 16 over `D000003` for `n = 4`, under the model `MOD000002` and the measure `MEAS000002`, both at version 1. |
| `results/R003551.json` | The evidence names the Lean declaration and the verification `V000007`. |

The group algebra states its relationship to the group, which is why the group
finds it in `_meta.incoming`.

## Native code

For many maps Open TANUKI also lists compiled routines, and a client can choose
one, download the library that contains it, and run it on its own data. This
part is separate from the mathematics: a lookup of results never needs it, and a
client that does not run code can ignore it.

### From a map to its kernels

A map leads to runnable code through its circuits, implementations, and kernels,
and only kernels with compatible artifacts can run on demand. A circuit reaches
the map through its `algorithm`, an implementation can refer to external code
that has no downloadable library, and a mathematical record can appear before
any native build of it exists.

The two native indexes of a map, `maps/{id}/kernels.json` and
`maps/{id}/performance.json`, belong together, and a client combines them only
when their fields `map`, `revision`, and `selection_id` all agree. The selection
identifier is a digest shared by the pair, so a mismatch reveals that one of the
files comes from another publication and could join a measurement to the wrong
candidate. On a mismatch, a client fetches both files again or reads them from
the current snapshot.

### Kernel candidates

A candidate describes everything needed to decide whether an implementation
computes the requested map on the caller's data. `kernels.json` groups the
candidates in an `implementations` array, and each entry gives `id`, `slug`,
`algorithm`, `circuit`, `circuit_revision`, `instance`, `domain`, `parameters`,
`basis`, `input_dimensions`, `output_dimension`, `layouts`, `data_types`,
`batched`, `conditions`, `default`, and `kernels`. The dimensions count
coefficients in the order of the inputs of the map, and the conditions include
restrictions such as a nonzero divisor.

Each kernel states the hardware it needs and the libraries that contain it. It
gives `id`, `backend`, `architecture`, `requires`, which lists every required
instruction set, `fused_multiply_add`, and `artifacts`, and each artifact choice
gives `sha256`, `os`, `architecture`, `abi_version`, `data_types`, and
`layouts`, together with runtime requirements such as `libc` and `minimum_libc`.
Even a portable scalar routine needs a library built for the host platform.

For example, the quaternion implementation `I000004` realizes the algorithm
`A000003` through the circuit `C000004` on the map `M000001`, and its AVX2
kernel `K000018` requires AVX2 and FMA. Its inputs and output each have four
coefficients ordered 1, i, j, k, while the real scalar domain and the storage as
`float64` are separate choices.

### Measurements

Each row of `maps/{id}/performance.json` ties one kernel and one library to one
experiment, and timing and stability can come from separate runs. The rows form
a `measurements` array, each row links to its `benchmark` (a catalogue
benchmark ID or the digest path of a release stability check), and a
row has these fields:

| Fields | Meaning |
| --- | --- |
| `instance`, `kernel`, `artifact`, `dtype`, `layout` | The instance of the map, the kernel identifier, the SHA-256 of the library, the precision, and the memory layout. |
| `platform`, `protocol`, `workload` | The operating system, architecture, and CPU model, the procedure, and the distribution of inputs. |
| `batch_size` | The number of evaluations per call, or the declared range of a study that covers several sizes. |
| `timing` | `mean_ns_per_element`, `median_ns_per_element`, and `samples`, for complete evaluations of the map. |
| `stability` | `metric`, `normalization`, `mean`, `maximum`, `p99`, `samples`, and `undefined`, the number of undefined errors. |
| `guarantees` | Verified error bounds, each with its metric, bound, hypotheses, scope, and proof reference. |

Missing and undefined values never count as zero or as passing a tolerance: a
missing statistic is `null`, and an undefined error is counted in `undefined`.
For the metric `relative-l2`, the error is the Euclidean norm of the difference
divided by the norm of the reference output, so it is undefined when the
reference output is zero. A measured maximum applies only to the inputs that
were tested, whereas a proved bound must cover the whole computation, including
its precision, its rounding, and any restrictions on its inputs.

### Leaderboards

A leaderboard gives the current winners among the kernels of one map in a single
small file, `maps/{id}/leaders.json`, so that a client need not scan the
candidates and measurements, and its labels "fastest" and "most stable" compare
the kernels of that map only. The file can change without a new publication of
Open TANUKI, so it has its own ETag, lies outside the snapshot and the change
logs, and is revalidated directly on every refresh. It also carries its own
`sequence` and `expires`, which work as in the manifest. A client checks its
`map`, `revision`, and `selection_id` against `kernels.json` before using a
pick, since the selection identifier names the published files from which the
winners were computed.

Speed depends on the processor, so the timing winners are kept for each timing
profile. Each value of `profiles` contains a `profile` and its `leaders`, whose
only pick, `fastest`, gives `algorithm`, `circuit`, `implementation`, `kernel`,
`backend`, `artifact`, `benchmark`, and `score`. A client treats the key of a
profile as opaque and matches the profile exactly: the instance, scalar domain,
basis, dimensions, conditions, platform including the CPU model, precision,
layout, batch size, protocol, and workload. Different backends can compete
within one profile.

Stability is a property of the arithmetic of a kernel rather than of the
processor, so one ranking serves every platform. Each value of `stability`
contains a `profile`, which gives the instance, scalar domain, basis,
dimensions, conditions, `dtype`, `layout`, `workload`, `metric`, and
`normalization` but no platform, batch size, or protocol, and a `ranking`, which
lists each kernel once, sorted by `score` and then by kernel identifier.

An entry of a ranking gives `algorithm`, `circuit`, `implementation`, `kernel`,
`backend`, and `fused_multiply_add`, together with `score`, the largest maximum
error observed in any run of the kernel on any platform, `mean`, the largest
observed mean or `null`, `samples`, `benchmarks`, the runs used, and
`guarantees`, the verified bounds as in the measurements. A kernel with an
undefined error in any run is left out of the ranking. The two strategies read
the two parts of the file:

| Strategy | Where the pick is | Lower score wins |
| --- | --- | --- |
| `fastest` | `profiles[key]["leaders"]["fastest"]`, for the CPU of the host | Median nanoseconds per evaluation, from a dedicated run |
| `most-stable` | `stability[key]["ranking"]`, on every CPU | Maximum observed error on the stated workload |

Ties break by identifier, and missing data means that there is no winner. A tie
between timings is broken by kernel identifier, then by artifact digest, and
then by benchmark identifier, while a stability ranking is ordered by score and
then by kernel identifier. A missing key means that the data are insufficient,
neither a null score nor an undefined error can win, and empty `profiles` and
`stability` objects are valid. Given a decoded leaderboard and the keys of a
matching timing profile and stability ranking, Python reads the two winning
kernels directly:

```python
fastest = board["profiles"][profile_key]["leaders"]["fastest"]["kernel"]
most_stable = board["stability"][stability_key]["ranking"][0]["kernel"]
```

The stability ranking lists every measured kernel, so a client walks it to the
first kernel that the host can run and that meets the requested tolerances. When
the timing winner is ineligible, or the request adds tolerances or other
filters, the client instead ranks the eligible alternatives from the candidates
and measurements.

A client reads the signed copy `maps/{id}/leaders.signed.json`, which holds the
exact bytes of `leaders.json` in the signature envelope described under
[Downloading and verifying libraries](#downloading-and-verifying-libraries),
signed by a key with the `leaderboards` role.

The field `reference` repeats the picks of the website, which identify the
implementation that the website recommends but cannot authorize a download. It
is `null` until a profile of the website is imported. Otherwise its `profile`
describes the machine and the experiment of the website, and its `leaders` are
keyed by `fastest` and `most_accurate`, with the identifiers that the website
uses, median nanoseconds per evaluation as the timing score, and the maximum
observed relative error over the samples of the website as the accuracy score.
These picks keep the revision of their source and the digests of its reports but
are not bound to a signed artifact. They can therefore identify the
implementation and backend that the website selected, even for a shared runner,
but they cannot establish which implementation is fastest on another computer.

### Selecting a kernel

Selecting a kernel is a fixed sequence of checks, and a client never relaxes one
of them silently:

1. **Resolve the map and its specialization.** Explicit identifiers of an
   algorithm, circuit, implementation, backend, or kernel restrict the
   candidates. On every call the client checks the number of inputs, the basis,
   the trailing coefficient dimensions, the common batch shape, the dtype, the
   layout, and the input conditions, and it rejects array subclasses, such as
   masked arrays, whose meaning a kernel would ignore.
2. **Check the platform.** The operating system, the architecture, the C library
   (`libc` and `minimum_libc`), the native calling convention (`abi_version`),
   and the instructions that the process can use must all match, and an unknown
   requirement makes a candidate ineligible.
3. **Apply the tolerances.** Every requested tolerance is applied with a
   matching metric and normalization: `max_mean_error` tests the sample mean,
   `max_observed_error` the sample maximum, and `max_proven_error` a verified
   upper bound, without undecided hypotheses, for the build that will run. Each
   test is inclusive and needs applicable evidence.
4. **Rank the survivors.** The remaining candidates are ranked by the chosen
   strategy, with ties broken by kernel identifier and then by digest. If none
   qualifies, the client reports the unmet requirement of each candidate and the
   strategies that have data for the request, and it never relaxes a tolerance,
   changes the precision, or substitutes a default.
5. **Run exactly the chosen kernel.** The client loads the verified library and
   calls the backend of the chosen kernel directly, never through a native
   dispatcher that could run a different kernel for some batch sizes. It returns
   an array with the batch shape of the inputs and the output dimension, and it
   reports the kernel that runs, the selected identifiers, the digest, the
   sources of the benchmarks, and the reason for the choice.

Two strategies rank the eligible kernels:

| Strategy | Selection rule |
| --- | --- |
| `most-stable` (default; alias `most-accurate`) | The lowest maximum observed error for the requested metric, `relative-l2` with normalization `l2` by default, on a common workload, from the stability ranking. |
| `fastest` | The lowest median nanoseconds per evaluation among comparable dedicated runs on the CPU model of the host. |

The default is `most-stable` because stability rankings hold on every processor,
so it works on computers that were never benchmarked, whereas `fastest` needs
timings from the CPU model of the host. An exact domain of coefficients, which
has no rounding error, selects its unique implementation.

On a processor without matching timings, `fastest` reports that no comparable
measurement exists rather than guessing. A client prefers an exact match of the
CPU and the batch size, and only with the permission of the caller does it use
the nearest measured batch size on that CPU, the smaller one on a tie, or a
specified comparable CPU as an estimate, reporting the profile it used. It
compares only candidates measured under the same protocol and profile, and
timings from shared runners, which serve as regression checks, never rank
kernels.

In the Python package, `opentanuki.algorithm.get` follows these rules and
returns a callable that runs exactly one kernel. Without a strategy, it selects
the most stable kernel that the computer can run and that meets the requested
tolerances:

```python
import numpy as np
import opentanuki as ot

multiply = ot.algorithm.get(
    map="quaternion-multiplication",
    error_metric="relative-l2",
    max_observed_error=1e-12,
)
a = np.array([0.0, 1.0, 2.0, 3.0])          # i + 2j + 3k
b = np.array([1.0, 2.0, 3.0, 0.0])          # 1 + 2i + 3j
multiply(a, b)                              # array([-8., -8.,  8.,  2.])
multiply.kernel, multiply.backend           # its kernel and backend
multiply.reason                             # why it was chosen
```

The attribute `reason` states the grounds of the choice, such as the rank of the
kernel in the stability ranking and its maximum observed error, and the package
documents its other options.

### Downloading and verifying libraries

An artifact record holds a signed descriptor that names the exact bytes of a
library and everything they export. `artifacts/{digest}.json` is an envelope
whose payload is the descriptor, which gives `sha256`, `size_bytes`, an HTTPS
`url`, `format` (`so`, `dylib`, or `dll`), the platform and runtime
requirements, `abi_version`, `source_revision`, and `exports`. Each export
identifies the map, algorithm, circuit, implementation, kernel, dtype, layout,
required CPU features, and callable symbol, so one library can bundle several
backends for one map. Its URL can point to a digest-named shared library on the API host
or a release asset of the kernels repository. Neither URL changes with
catalogue updates.

A signature counts only if it was made by a key that the client ships, that has
the right role, that is active in the manifest, and that has not been revoked.
The client ships each public key with a permanent key identifier and the roles
it may sign, `manifest`, `leaderboards`, and `artifacts`, and no configuration
file or environment variable can add a key. An envelope either has the three
strings `key_id`, `payload`, and `signature` or has `payload` and `signatures`,
an array of one to eight objects with `key_id` and `signature`. The payload and
the signatures are standard padded Base64, each signature is an Ed25519
signature of the exact payload bytes, and one valid signature suffices. Once the
descriptor is verified, a client matches the requested digest, platform, and
export against it.

A library is downloaded over HTTPS from approved hosts only and checked twice,
before and after loading. The approved hosts are `api.opentanuki.com` and, for
libraries, the hosts of GitHub release assets, and a client follows redirects
only for libraries and only to those hosts. It checks the size and SHA-256
digest before loading and installs the library atomically in a private cache
keyed by digest. Before the first call, it checks the ABI version of the loaded
library, its fused multiply-add flag, and native support on the CPU, and it
rejects the library if any check fails.

A client resists rollback by remembering the newest signed manifest and
leaderboards it has verified. It persists the largest `sequence` of the manifest
together with its update identifier and rejects a lower sequence or the same
sequence with a different update as a rollback, and it rejects a manifest after
its `expires` time. Leaderboards carry their own `sequence` and `expires`, and a
client keeps one counter for each map.

Revocations accumulate and persist outside the cache, and a new key must reach
clients before it signs anything. On every refresh of the manifest, a client
stores both revocation lists, evicts the selections they affect, and rejects any
library signed by a revoked key or matching a revoked digest. It keeps
revocations and rollback counters in its state directory,
`$XDG_STATE_HOME/opentanuki/v1`, rather than in its cache, so that cleaning the
cache cannot undo them, although an offline client can enforce only the
revocations it has already received. A key is replaced in three steps: a client
release that trusts both keys, a period of signing with both, and the revocation
of the old key in the manifest. The order matters because a manifest can
withdraw trust but never grant it.

A client can work offline with a cached selection and a verified library, and it
says so. It checks the cached bytes and its trust state again before loading,
reports the update from which the selection came, and fails clearly when its
cache lacks what a call needs. Selections are cached by specialization,
workload, hardware, constraints, strategy, and `selection_id`, and a change to
any of these reconsiders the choice, which may still reuse the same library.

## What publication guarantees

Every published result, theorem, and property assertion has been checked in Lean
by a check that covers the whole claim, either in the Lean proofs of Open TANUKI
itself or in an external formalization. The manifest names this policy
`lean-verified`, and a record that stops meeting it is retired rather than kept
without proof.

Descriptions, definitions, census tables, benchmark measurements, and complexity
assessments make no claim that a proof could check, so they are published
without one. Definitions and descriptions say what a record is, census tables
are published with the programs that generated them and their certificate files,
and measurements describe experiments rather than prove bounds. Complexity
assessments are editorial judgments whose written justifications give their
reasons, and they may rest on results that are recorded in the database but not
yet published. The rules by which the builder selects what to publish are in
[BUILDING.md](BUILDING.md).
