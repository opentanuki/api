# Open TANUKI API, version 1

The Open TANUKI API publishes the catalogue as static JSON files under
`https://api.opentanuki.com/v1/`, so that programs can read the same records
that the [catalogue website](https://opentanuki.com) shows. This page
provides the full documentation for the Open TANUKI API.

## Terms

The catalogue is built from a few kinds of record, and the following paragraphs
define them in the order in which they depend on one another.

**Records and identifiers.** Every entry of the catalogue is a record, and every
record has a permanent identifier whose prefix names its collection: `O` for
objects, `M` for maps, `R` for results, `Q` for problems, `F` for families, `D`
for domains, `MOD` for models, `MEAS` for measures, `A` for algorithms, `C` for
circuits, `I` for implementations, `B` for benchmarks, `P` for references, and
`V` for verifications, each followed by at least six digits. Names and slugs are
meant for people and may change between releases, so programs store identifiers,
which never change and are never reused.

**Objects.** The objects are the structures on which maps are defined. An object
is either a structure with parameters, such as the quaternions over a
commutative ring or the symmetric groups S_n, or a single named structure, such
as the Monster group, and its field `structure` gives its kind, which is one of
algebra, group, loop, quasigroup, magma, semigroup, monoid, quandle, rack, ring,
field, field extension, algebraic group, and representation. Most complexity
questions about a structure S concern multiplication in its algebra R[S] over a
base ring R, and so that algebra is an object of its own, linked to S.

**Maps.** A map is a multilinear or polynomial map with typed inputs, an output,
and parameters. Most maps are operations of an object, such as the
multiplication of the quaternions, and the others are defined by explicit
formulas.

**Results, domains, models, and measures.** A result is a claim about the cost
of computing a map, relating a measure of cost, such as tensor rank or the
number of arithmetic operations, to a value, whether as an exact value, a lower
or upper bound, an asymptotic comparison, or a frontier of attainable costs.
Such a claim depends on what a computation may do and on which scalars it works
with, so every result names a model of computation and a domain of scalars, such
as the real numbers or the fields of characteristic zero, and it holds only for
its stated parameter values and assumptions. Models and measures are versioned,
because a definition may be refined after results have been proved under it, and
every reference to one names its version.

**Problems.** A problem is a question of the same form as a result that no
result needs to answer yet, recorded so that it can be cited and attached to its
map.

**Properties.** Results concern maps, whereas properties concern objects. A
property assertion states whether a property such as associativity or simplicity
holds for an object under stated assumptions, and it links to the proof of that
statement.

**Evidence and verifications.** Every claim that the API publishes has been
checked in Lean, and the evidence of a result shows how. It cites the sources of
the result, the Lean declaration that states the claim, and the verification
record of the run that checked that declaration at a pinned revision of the Lean
repository.

**Releases and revisions.** A release is the state of the published catalogue
after an accepted change, named by the time at which it was published. Since a
record can change from one release to another, each record also carries a
revision number, which increases whenever its published content changes and so
tells its versions apart.

## Fetching files

Every file of the API is static, so a client fetches it with a plain `GET`
relative to the base URL `https://api.opentanuki.com/v1/`, and every file is
JSON encoded in UTF-8 at a case-sensitive path. For the same reason the API
takes no query parameters, and a client chooses parameter values and filters
records itself. Static files also give the two ways in which something can be
missing different meanings. A request for a path that was never published
returns HTTP 404, and so a client checks the status of a response before
decoding its body, whereas an empty list inside a file is itself an answer,
saying that the release contains no matching entries.

The files fall into three groups: files that describe the catalogue as a whole,
one file for each record, and files that record the releases. In the following
table, `{id}` is the identifier of a record and `{release}` the identifier of a
release.

| Path | Contents |
|---|---|
| `manifest.json` | The current release and its predecessor, the source revisions, the record counts, and the snapshot. |
| `index.json` | Identifiers, names, slugs, and aliases, by collection. |
| `domains.json` | Domains of scalars, keyed by identifier. |
| `models.json` | Models of computation, keyed by identifier and then by version. |
| `measures.json` | Measures of cost, keyed by identifier and then by version. |
| `vocabulary.json` | Definitions of the terms used in records, such as properties, predicates, relationship types, and kinds of structure. |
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
| `releases/{release}/catalogue.json.gz` | Gzip-compressed snapshot of one release for offline use. |

## Releases and updates

The catalogue changes whenever a contribution is accepted, so a client must
expect the files it reads to change, possibly between two of its own requests.
The API makes three promises that keep this change safe. An identifier, once
published, resolves in every later release; a client can learn what changed
between two releases and fetch only that; and every release can be read later
exactly as it was published. This section explains how releases are named and
how each of the three promises is kept.

Each accepted change is published as a new release, and releases may therefore
follow one another several times a day. A release is named by the UTC time of
its publication, written in the basic format of ISO 8601 such as
`20261224T153000Z`, so that sorting identifiers as strings puts releases in the
order of publication. The ordinary paths always show the current release, which
means that a client that fetches `objects/O000004.json` today and again next
month may receive two different versions of the quaternions. The manifest names
the current release and is published only after all of that release's files are
in place, so a manifest never names a release whose files are missing.

Revisions tell the versions of a record apart. The field `_meta.revision` is 1
when a record is first published and increases by one each time its published
content changes, and `_meta.changed` names the release in which that last change
happened. A file therefore changes only when its own record changes, and a
record untouched by a release keeps both its content and its HTTP entity tag, so
that caches stay valid from one release to the next. Shared files, such as
`index.json`, change with almost every release and carry instead
`_meta.release`, the release that they describe.

A client that keeps a local copy brings it up to date from the changelogs rather
than downloading everything again. The changelog `changes/{release}.json` names
the release before it and lists the identifiers that the release added, changed,
and retired, each with its new revision, while `changes.json` lists the releases
of the last 90 days, newest first. A client whose copy describes an earlier
release follows these lists back to its own release and fetches every record
named in the changelogs in between, which brings its copy to the current
release. Changelogs are kept permanently, so even a very old copy can be brought
up to date this way, although downloading a fresh snapshot is then usually
faster.

Clients keep identifiers in caches, in code, and in citations, and so a
published identifier never disappears and is never reused, even when its record
leaves the catalogue. A record leaves in one of four ways: a duplicate is merged
into another record, an outdated record is deprecated, a result is withdrawn
when its claim turns out to differ from what its Lean statement proves, and a
result is set aside as disputed while such an objection is examined. In each
case the record is retired rather than deleted. Its file stays at the same path
with the record's identifier, its name or title, and `_meta.retired`, which
gives the status (`merged`, `deprecated`, `withdrawn`, or `disputed`), the
reason, and, when another record takes its place, that record's identifier as
`replaced_by`. A retired record no longer appears in result summaries, slugs, or
aliases and no longer counts as evidence, although a disputed result can return
with a higher revision once the objection is resolved, and its full content as
last published remains in the snapshots of earlier releases. HTTP 404 therefore
means only that an identifier was never published.

Because releases are published while clients are reading, a client that fetches
several current files may receive them from different releases, and current
files may also be served from caches for up to five minutes. Following links
stays safe all the same, because every identifier resolves, but a map's result
summaries may for a short time disagree with a result file published after them.
A client that needs one consistent view, to compute bounds across many records
or to reproduce an answer later, reads the snapshot of a single release instead,
which the manifest names and which never changes. The snapshot of every release
is kept for at least 90 days, and the snapshot of the last release of each UTC
day is kept permanently, so that an answer computed today can cite its release
and still be checked against it years later.

A snapshot is one gzip-compressed JSON document that holds a whole release. It
contains `release`, the decoded `index`, the `vocabulary`, `domains`, `models`,
and `measures`, and a dictionary keyed by identifier for each collection of
records, retired records included, in which each entry equals the file of that
record in the release and problems are embedded in their maps. It excludes the
manifest, the changelogs, and the files of census families, which are served on
their own.

Releases add new vocabulary as well as new records, since a growing catalogue
brings new kinds of structure, relationship types, properties, and measures. A
client therefore ignores fields that it does not know and treats a value that it
does not recognize as unknown, looking it up in `vocabulary.json` where the
value is a term, rather than failing. The response format has a version of its
own, `api_version`, which starts at 1.0.0 and changes far less often than the
catalogue: its minor version increases when the format gains a field, and only a
change to a path or to the meaning of an existing field increases the major
version, which moves the API to a new base path such as `/v2/`.

### The manifest

A client should read the manifest first, since it names the current release and
leads to everything else. It has the following fields.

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

The following lookups trace two real questions through the files, and together
they show how the collections connect. The first starts from the name of an
algebra and ends at a checked bound. The second starts from a group, because a
complexity question about a structure is a question about its algebra, and it
shows how a client passes from one to the other.

### The tensor rank of real quaternion multiplication

Quaternion multiplication over the real numbers has tensor rank 8, and a client
finds this value, together with its proof, by reading the following files in
order.

| File | What to read |
|---|---|
| `index.json` | `objects.quaternions` gives `O000004`, and the entry for `real-numbers` in `domains` gives `D000001`. |
| `objects/O000004.json` | `_meta.operations.multiplication` lists the product map `M000001`. |
| `maps/M000001.json` | `_meta.results` includes the exact rank 8 over `D000001` under the model `MOD000001` and the measure `MEAS000001`, both at version 1. |
| `results/R000003.json` | The statement and evidence identify the sources, the Lean declaration, and the verification `V000002`. |
| `verifications/V000002.json` | The target for `R000003` explains what Lean checked, and the run gives the outcome for that target. |

Each step follows an identifier that the previous file supplied, and the last
two files show that the value was checked in Lean rather than only cited.

### The border rank of an elementary abelian group algebra

Multiplication in the group algebra of the elementary abelian group C_2^4 over
the field with two elements has border rank 16. A client that starts from the
group reaches this value through the group's algebra, by reading the following
files in order.

| File | What to read |
|---|---|
| `index.json` | `objects.elementary-abelian-groups` gives `O000704`, and the entry for `finite-field-2` in `domains` gives `D000003`. |
| `objects/O000704.json` | `_meta.incoming` lists `O000009`, the group algebras of the elementary abelian 2-groups, with the type `algebra-of`. |
| `objects/O000009.json` | `_meta.operations.multiplication` lists the product map `M000015`, the dyadic convolution. |
| `maps/M000015.json` | `_meta.results` includes the exact value 16 over `D000003` for `n = 4`, under the model `MOD000002` and the measure `MEAS000002`, both at version 1. |
| `results/R003551.json` | The evidence names the Lean declaration and the verification `V000007`. |

The step from the group to its algebra uses `_meta.incoming`, because the
relationship is stated by the algebra, which names the group as the structure
that it comes from.

## Finding records

Programs refer to records by identifier while people refer to them by name, and
the index file `index.json` translates between the two. For each collection it
maps canonical slugs, such as `quaternion-multiplication`, to identifiers. Not
every record has a slug, so the dictionary `ids` lists every published
identifier with its `collection`, its `name` or `title` when it has one, and its
status when it is retired, and the entry of a problem also gives the identifier
of its `map`. People also use names other than the canonical ones, and the
dictionary `aliases` collects these by collection, mapping each alias to an
array of candidate identifiers. The following excerpt shows the entries for
quaternion multiplication.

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

An alias can name more than one record, because different parts of mathematics
reuse the same names. When an alias has several candidates, a client lists all
of them or asks which one is meant, and it never chooses one silently. Slugs and
aliases point only to current records, so a client finds a retired record
through `ids` or through the record that replaced it.

Records refer to models and measures by version, as the terms above explain, and
a reference therefore gives both an identifier and a version. It selects the
entry for that version in the corresponding file, so that the reference `{"id":
"MOD000001", "version": 1}` selects `models["MOD000001"]["1"]` when `models`
holds the contents of `models.json`. A reference may also carry parameter
values, which belong to it and are kept together with it.

## Reading records

Published records keep the field names and meanings of the [database
schemas](https://github.com/opentanuki/database/tree/main/schemas), which are
the full reference for every field. The API adds only generated fields,
collected under the reserved key `_meta`, which spare a client from computing
relations that would otherwise require reading every record, such as the list of
maps that use an object. Every record has `_meta.revision` and `_meta.changed`,
described under [Releases and updates](#releases-and-updates), and may have
`_meta.website`, the address of its page on the catalogue website. The other
generated fields depend on the kind of record.

| Record | Additional fields under `_meta` |
|---|---|
| Family | `families` and `objects` list the immediate subfamilies and the direct members. |
| Object | `maps` lists the maps that use the object, `operations` groups its defining operations by name, and `incoming` lists the relationships that other objects state about it. |
| Map | `arity` counts the independent inputs, `objects` lists the associated objects, `results` holds the result summaries, `problems` maps problem identifiers to their records, and `algorithms`, `circuits`, `implementations`, and `benchmarks` list the records for the map. |
| Algorithm | `circuits` and `implementations` list the realizations of the procedure. |
| Circuit | `program` holds the decoded straight-line program when it is stored in a separate file. |
| Implementation | `benchmarks` lists the comparisons in which the implementation took part. |

Generated fields follow fixed conventions, so that an unchanged record produces
the same file in every release and its revision changes only when its content
does. Lists of identifiers are sorted and free of duplicates, empty lists and
dictionaries are written as `[]` and `{}` rather than omitted, and data whose
order carries meaning, such as inputs, basis elements, and circuit gates, keeps
the order of the database.

### Objects and their operations

An object is linked to maps in two different ways, and a client usually needs to
tell them apart. A map is a defining operation of the object when its
`definition.type` is `object-operation` and its `definition.object` is that
object, in which case `definition.operation` names the operation and
`definition.bindings` gives the values of the object's parameters. The field
`_meta.operations` maps each operation name to the array of these maps, and so
it answers a question such as which map is the multiplication of the octonions.
The wider list `_meta.maps` contains every map whose inputs, output, or
definition refer to the object, and it therefore also includes maps that only
take the object's elements as inputs or return them without being among its
operations.

### Relationships

Objects are related to one another, and the field `relationships` records how.
Each entry gives a type, the target object, the values of the target's
parameters in terms of this object's, and a description of one sentence. The
type says what the relation is: `specialization-of` says that the object is the
target with some parameters fixed, as the quaternions are the Cayley-Dickson
algebras at n = 2; `subalgebra-of` and `subfield-of` say that it lies inside the
target; `isomorphic-to` and `derived-from` relate objects that are constructed
differently or from one another; and `algebra-of`, `lie-algebra-of`, and
`representation-of` connect it to the structure it comes from, namely the
structure S whose algebra R[S] it is, the algebraic group whose Lie algebra it
is, or the structure that it represents.

A relationship points from the object that states it to its target, so that the
quaternions state their relationship to the Cayley-Dickson algebras and the
group algebras of the elementary abelian 2-groups state theirs to those groups.
The reverse direction is generated: `_meta.incoming` lists the relationships
that other objects state about an object, which is how the second lookup passed
from a group to its algebra. An entry with a `proof` field links to the node of
a proof graph whose Lean theorem proves the relationship.

### Properties

A property is a yes-or-no question about an object, but the catalogue's answers
take three values, because the absence of an assertion is not a denial. Each
entry in `properties` states whether a property holds under its assumptions, all
of which must hold together, and an entry without assumptions covers every
admissible choice of parameters. Where no entry covers a case the property is
unknown there, so a search for noncommutative objects must find assertions that
commutativity fails, not objects that lack an assertion that it holds. The
quaternions show why the cases matter: they are associative over every
admissible base ring, commutative in characteristic two, and noncommutative over
the real numbers, and a query that leaves the ring open keeps all of these
cases.

The field `proof` of an assertion says where its Lean proof is, and it takes one
of two forms. Most assertions name a node of a proof graph, `{"graph": …,
"node": …}`, whose Lean theorem proves the assertion under its assumptions or
proves a more general statement. Others name a theorem of an external Lean
formalization, `{"reference": …, "declaration": …, "url": …, "label": …}`, as
the assertions that the groups on the list of finite simple groups are simple
cite the formalization of the classification by Axiom Math, whose proof map
displays the proof. An external formalization proves its theorem for its own
definitions of the structures rather than for the catalogue's, and its reference
and declaration identify those definitions.

### Families and censuses

Families group objects, and a family file lists its immediate subfamilies and
its direct members. Some families have too many members to give each one a
record, and these census families instead classify every member up to a small
size in tables, such as the 144 groups of order at most 32. The field `censuses`
describes one table for each field of scalars, with the meaning of each column
and the SHA-256 digest of the table, and the tables are served under
`families/{id}/` together with the generators that produced them and the
certificate files that check their bounds.

### Maps and their results

A map file summarizes every published result about the map, so that a client can
compare bounds without fetching each result. Each entry in `_meta.results`
copies `id`, `model`, `measure`, and `relation` from its result, together with
`domain`, `parameters`, `assumptions`, `constraints`, `asymptotic`, and `value`
whenever the result has them, and the enclosing map supplies its own identifier.
The result `R000003`, for example, contributes this entry.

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

Problems about the map are embedded in the map file, where `_meta.problems` maps
the identifier of each problem to its record.

### Algorithms, circuits, implementations, and benchmarks

The remaining collections describe how bounds are realized in practice. An
algorithm gives a procedure for computing a map together with its costs, a
circuit gives an explicit circuit and any straight-line program that it records,
an implementation describes software with its supported platforms and entry
points, and a benchmark compares implementations on a workload in a stated
environment. Version 1 describes this software but neither serves nor runs
compiled code, and these collections may be empty in early releases.

## Combining results

A map usually has many results, proved over different domains, under different
models, and for different parameters, and a client that answers a question about
its cost must decide which results apply and how they combine. The rules in this
section make that decision, and every client follows them, since applying a
result outside its hypotheses, or comparing results that answer different
questions, overstates what is known.

The first question is whether a result applies at all. A result applies to a
requested case only when the case satisfies all of its hypotheses, which are its
domain, its parameter values, its assumptions, and its constraints. A bound
proved for every field therefore applies over the real numbers, but a bound
proved over the real numbers says nothing about other fields. When a client
cannot decide whether a case satisfies the conditions of a result, it keeps that
result apart from those that apply rather than guessing.

Results that apply can be combined only when they bound the same quantity, which
requires the same map, model, measure, versions of both, parameter values, and
constraints. A question that leaves the model open, such as how hard quaternion
multiplication is, therefore stands for several distinct questions, one for each
model, and a client answers them separately.

Among results that apply and are comparable, the greatest lower bound and the
least upper bound give the best interval known. An exact value supplies both
ends of that interval, and a lower and an upper bound that are equal establish
the exact value. If a lower bound exceeds an upper bound, the results conflict,
and a client reports them together with their sources rather than choosing
between them. Formulas that cannot be compared, such as two formulas in a
parameter n neither of which is smaller for every n, remain separate candidates,
each kept with the identifiers of the results that support it.

Not every answer is a number. A client represents an unknown bound or value as
`null` (`None` in Python) and never confuses it with zero, which is a valid
cost. Asymptotic comparisons, feasibility claims, and Pareto frontiers stay
apart from scalar bounds, and a list of attainable points alone does not show
that a frontier is complete.

Because releases add results continually, every answer is an answer as of a
release. A client that stores or reports an answer keeps with it the release on
which the answer was computed and the identifiers of the results that support
it, so that the answer can be reproduced from that release's snapshot and
updated when a later release improves it.

## What a release guarantees

Every release keeps the same promise about proof. Each result and property
assertion that it publishes is checked in Lean, either in the catalogue's own
proofs or in an external formalization, by a check that covers the whole claim,
and the manifest names this policy as `lean-verified`. A record that stops
meeting the policy is retired, as described under [Releases and
updates](#releases-and-updates), rather than kept without proof. The rules by
which a build selects records are given in [BUILDING.md](BUILDING.md).

The promise covers claims, not descriptions. Definitions and descriptive
metadata appear without verified results, and benchmark measurements describe
experiments rather than prove bounds.
