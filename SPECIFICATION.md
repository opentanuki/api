# Open TANUKI API, version 1

The [catalogue](https://opentanuki.com) publishes static JSON under
`https://api.opentanuki.com/v1/`. Clients use it to look up mathematical
objects, maps and verified bounds, or to find compiled code for a calculation.
The Python package `opentanuki` selects a kernel locally and downloads its
library on demand. A mathematical lookup never loads native code.

## Terms

**Records and identifiers.** Every entry of the catalogue is a record with a
permanent identifier, whose prefix names its collection: `O` (objects), `M`
(maps), `R` (results), `Q` (problems), `F` (families), `D` (domains), `MOD`
(models), `MEAS` (measures), `A` (algorithms), `C` (circuits), `I`
(implementations), `K` (kernels), `S` (software), `B` (benchmarks), `QM`
(questions), `T` (theorems), `P` (references), or `V` (verifications), followed
by at least six digits. Programs store identifiers instead of names or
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
the same form, which may be recorded before any result answers it. A question
(`QM`) concerns a measure across maps, such as whether tensor rank is additive.
A theorem (`T`) answers that question under stated hypotheses.

**Properties.** Whereas results concern maps, property assertions concern
objects: each states whether a property such as associativity holds for an
object under stated assumptions, and it links to the Lean proof of that
statement.

**Evidence.** Every published claim has been checked in Lean. The evidence of a
result cites its sources, the Lean declaration that states it, and the
verification record of the run that checked that declaration at a pinned
revision.

**Kernels and artifacts.** An algorithm describes a mathematical procedure.
A circuit fixes its operations. An implementation realizes the procedure in
code. A kernel is one native routine for a particular instruction set. An
artifact is a compiled library containing one or more kernels. Its SHA-256
digest identifies the exact bytes, even across catalogue updates.

## Fetching files

Use a plain `GET` at a case-sensitive path relative to the base URL. Clients
filter the UTF-8 JSON locally. Check the HTTP status before decoding. An empty
list means the catalogue has no matching entries. A failed request cannot
establish that a mathematical value is unknown.

`{id}` is a record identifier, `{update}` a publication identifier and
`{digest}` a lowercase SHA-256 digest of 64 hexadecimal digits.

| Path | Contents |
|---|---|
| `manifest.json` | Current update, source commits, counts and snapshot location. |
| `index.json` | Collection names and paths to their indexes. |
| `index/{collection}.json` | Slugs, aliases, and identifiers for one collection, such as `index/maps.json`. |
| `schemas/{name}.schema.json` | JSON Schema 2020-12 for one v1 document type. |
| `domains.json` | Domains of scalars, keyed by identifier. |
| `models.json` | Models of computation, keyed by identifier and then by version. |
| `measures.json` | Measures of cost, keyed by identifier and then by version. |
| `vocabulary.json` | Definitions of the terms used in records, such as properties, predicates, and relationship types. |
| `families/{id}.json` | Family definition, immediate subfamilies, and direct members. |
| `families/{id}/{file}` | Census tables, generators, and certificate files of a census family. |
| `objects/{id}.json` | Construction, parameters, properties, relationships, and associated maps. |
| `maps/{id}.json` | Definition, input and output bindings, result summaries, problems, and related software. |
| `maps/{id}/bounds.json` | Result summaries for one map, with hypotheses and supporting IDs. |
| `maps/{id}/kernels.json` | Native candidates for the map, grouped by implementation. |
| `maps/{id}/performance.json` | Comparable timing and error measurements for those candidates. |
| `maps/{id}/leaders.json` | Native winners by benchmark profile and optional website reference picks. |
| `results/{id}.json` | One claim with its hypotheses, evidence and dependencies. |
| `questions/{id}.json` | Question about a measure and the theorems that address it. |
| `theorems/{id}.json` | Statement, scope, answer and evidence for one theorem. |
| `algorithms/{id}.json` | Procedure, costs, circuits, and implementations. |
| `circuits/{id}.json` | Circuit description and any recorded straight-line program. |
| `software/{id}.json` | Library or package, supported objects, maps and implementations. |
| `implementations/{id}.json` | Source, language, entry points, kernels and benchmarks. |
| `kernels/{id}.json` | One routine, its circuit, implementation and hardware requirements. |
| `artifacts/{digest}.json` | Signed download and compatibility information for a native library. |
| `benchmarks/{id}.json` | Implementations compared, workload, environment, and measurements. |
| `references/{id}.json` | A cited publication, repository, or other source. |
| `verifications/{id}.json` | Checked statements, scope, replay instructions, and run outcomes. |
| `changes.json` | Updates in the last 90 days, newest first. |
| `changes/{update}.json` | Records and map indexes affected by one update. |
| `snapshots/{update}/catalogue.json.gz` | Compressed copy of one consistent catalogue state. |

### HTTP and schemas

Clients can start with a single collection index. The root index lists its
relative path. Mutable responses should send `Cache-Control: no-cache` so
clients revalidate cached content. Send a cached ETag in `If-None-Match`.
On HTTP 304, reuse the cached body. Public hosts should allow cross-origin
GET and HEAD without credentials and send `Access-Control-Allow-Origin: *`.
Expose ETag and allow `If-None-Match` in preflight requests. On hosts without
validators, compare manifest update IDs after cache revalidation.

Record schemas use the singular collection name, such as `map`. Retired
records use `retired`. A series of model or measure versions uses `models`
or `measures`. The map files use `bounds`, `candidates`, `performance` and `leaders`.
Artifact envelopes use `envelope` and their decoded contents use `descriptor`.
The root `index.json` uses `directory`, and collection indexes use `index`.
The versioned schemas define the public wire format independently of the
database's record schemas.
An individual change uses `change`, the compressed snapshot uses `snapshot`
after decompression, and other JSON tables use their filename stem.

## Rolling updates

The catalogue updates continuously, sometimes several times a day. Use the
same URLs after each update. The API version tracks format changes. Publishing
a result requires no package upgrade, library build or database tag.

Read `manifest.json` before refreshing a cache. Its `update` is an opaque
identifier for one successful publication. Compare it for equality and
follow `previous_update` for order. Each record starts with `_meta.revision`
set to 1 and increments only when its published content changes. `_meta.changed`
identifies the update that last changed it. Unchanged records keep their bytes.

`changes.json` contains `update` and an `updates` array of update IDs.
Each `changes/{update}.json` gives `update`, `previous_update`, the record
ID arrays `added`, `changed` and `retired`, and the paths `refresh` and
`remove` for derived files. A new timing report can change a performance
index without changing the map definition. Apply changes oldest first,
refetch affected paths and save the new cursor only after success. If the
chain is incomplete, refresh from the current snapshot or discard cached
lookups and retrieve them again as needed.

Since clients may keep identifiers in caches, code, and citations, a published
identifier never disappears and is never reused. A record that leaves the
catalogue, because it is merged into another, deprecated, or, for a result,
withdrawn or disputed, is retired instead: its file keeps its identifier and
name and gains `_meta.retired`, which gives the status, the reason, and the
`replaced_by` identifier when there is one. A retired record no longer counts as
evidence or appears in summaries, slugs or aliases. A disputed result
can return once the dispute is resolved. A missing artifact or expired
snapshot can return HTTP 404 even when its associated records still exist.

Current paths can change between requests. For a consistent bulk read,
verify the size and digest of the snapshot in the manifest before decoding.
It contains a JSON object with `update` and `files`, keyed by relative API
path, including all records, retired records, lookup tables, map indexes (except independent leaderboards)
and referenced artifact descriptors. Census files, leaderboards, native libraries,
change logs and the manifest are separate. Snapshots remain available for
one day after replacement. If one expires, read the manifest again.

Clients ignore unfamiliar descriptive fields. An unknown execution
requirement makes a candidate ineligible. The API stays at `1.0.0` through the
first public release. After release, additive format changes advance the
minor version. Incompatible changes use a new base path such as `/v2/`.

### The manifest

The manifest describes the latest successful publication.

| Field | Meaning |
|---|---|
| `api_version` | Version of the response format, which starts at `1.0.0`. |
| `update` | Unique identifier for this publication. |
| `previous_update` | Preceding update ID, or `null` on first publication. |
| `generated_at` | UTC time of publication in ISO 8601 format. |
| `database_revision`, `proof_graphs_revision`, `api_revision` | Full source commit IDs. |
| `kernels_revision` | Commit of the kernel registry, or `null` before native support is published. |
| `native_index` | Digest of the selected artifact and measurement inventory, or `null` if absent. |
| `publication_policy` | `lean-verified` for mathematical claims. |
| `signing_keys` | Active key IDs. Trust comes from the client key store. |
| `revocations` | Cumulative arrays `keys` and `artifacts` of revoked IDs and digests. |
| `trust_revision`, `attestations_revision` | Digests of the build policy and reviewed proof receipts. |
| `statistics` | Numbers of current and of retired identifiers in each collection. |
| `snapshot` | Relative `url`, compressed `size_bytes` and lowercase `sha256` of the current snapshot. |

## Example lookups

The first lookup goes from an algebra to a checked bound. The second follows
a group to its group algebra before looking up the cost of multiplication.

### The tensor rank of real quaternion multiplication

Quaternion multiplication over the real numbers has tensor rank 8, and a client
finds this value and its proof by reading these files in order.

| File | What to read |
|---|---|
| `index/objects.json` and `index/domains.json` | `slugs.quaternions` gives `O000004`, and `slugs.real-numbers` gives `D000001`. |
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
| `index/objects.json` and `index/domains.json` | `slugs.elementary-abelian-groups` gives `O000704`, and `slugs.finite-field-2` gives `D000003`. |
| `objects/O000704.json` | `_meta.incoming` lists `O000009`, the group algebras of the elementary abelian 2-groups, with the type `algebra-of`. |
| `objects/O000009.json` | `_meta.operations.multiplication` lists the product map `M000015`, the dyadic convolution. |
| `maps/M000015.json` | `_meta.results` includes the exact value 16 over `D000003` for `n = 4`, under the model `MOD000002` and the measure `MEAS000002`, both at version 1. |
| `results/R003551.json` | The evidence names the Lean declaration and the verification `V000007`. |

The algebra states its relationship to the group, which is why the group finds
it in `_meta.incoming`.

## Finding records

The root `index.json` maps collection names to paths under `collections`.
Each collection index contains `collection`, `slugs`, `ids`, and `aliases`.
The `slugs` table maps canonical slugs to identifiers. The `ids` table
includes each published identifier with its collection, name or title,
retirement status when applicable, and map for a problem. The `aliases`
table maps other names to arrays of candidate identifiers. This excerpt is
from `index/maps.json`.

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

An alias may have several candidates, because different parts of mathematics
reuse names, and a client then lists them or asks rather than choosing one
silently. Slugs and aliases point only to current records.

A reference to a model or a measure gives an identifier and a version, so that
`{"id": "MOD000001", "version": 1}` selects `models["MOD000001"]["1"]` in
`models.json`. Any parameter values in a reference belong to it and are kept
with it.

## Reading records

The versioned v1 schemas define the published records. Every record has
`_meta.revision` and `_meta.changed`. The other generated fields describe
relationships such as the maps that use an object.

| Record | Additional fields under `_meta` |
|---|---|
| Domain | `facts` lists implied types, and `belongs_to` lists the domains that cover it. |
| Family | `families` and `objects` list the immediate subfamilies and the direct members. |
| Object | `maps` lists the maps that use the object, `operations` groups its defining operations by name, and `incoming` lists the relationships that other objects state about it. |
| Map | `arity` counts the independent inputs, `objects` lists the associated objects, `results` holds the result summaries, `problems` maps problem identifiers to their records, and `algorithms`, `circuits`, `implementations`, `kernels`, `software`, and `benchmarks` list the records for the map. |
| Algorithm | `circuits` and `implementations` list the realizations of the procedure. |
| Circuit | `program` holds the decoded straight-line program when it is stored in a separate file. `implementations` lists the code that evaluates it. |
| Implementation | `kernels` and `benchmarks` list routines and comparisons. |
| Kernel | `artifacts` lists available library digests. |
| Question | `theorems` lists published answers. |

To keep unchanged files stable across updates, lists of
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
them. This example assumes revision 1 of `R000003`.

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

The map's problems are embedded under `_meta.problems`, keyed by identifier.
The `maps/{id}/bounds.json` file contains the map ID and revision, the same
`results` array as `_meta.results`, an `instances` object keyed by instance
identifier, and the precomputed `intervals`. Each result summary carries its
own `revision`. Follow its result ID for evidence.

### Instances and intervals

`instance` identifies a map with fixed parameters in result summaries,
kernel candidates, measurements and intervals. The map ID alone represents
no fixed parameters. For integer values with ASCII letter names append
`__`, the name and its decimal value in sorted name order, as in
`M000013__n4`. Otherwise append `__x-` and the SHA-256 of compact UTF-8
JSON with sorted keys. Use the supplied key and parameters together.
The scalar domain is a separate part of the lookup, so the same size
can be compared over multiple fields. A general result can contribute to
a more specific interval.

`vocabulary.json` gives direct type implications in `implies`.
Its `predicate_semantics` table gives the subject, operation, and
operands of each assumption predicate. The operations `eq`, `ne`,
`lt`, `le`, `gt`, and `ge` compare the subject with `value`.
`remainder-equals` compares the integer remainder modulo `modulus`
with `value`. Domain operations use the domain identifiers, known
characteristic, or facts in `domains.json`. A predicate that needs
information beyond these fields remains conditional. In particular,
`requires-review` needs an explicit assessment of the condition.

Each record in `domains.json` gives the characteristic when known,
the implied types in `_meta.facts`, and the covering domains in
`_meta.belongs_to`. For example, the field of four elements belongs to
the class of fields of characteristic two.

`bounds.json` gives `intervals` for recorded integer instances with a
single scalar parameter. Each row gives the instance, parameters, domain,
model, measure, applicable constraints, `lower`, `upper`, `exact`,
`lower_results`, `upper_results` and `conflict`. A conflicting interval
must be reported to the caller. These summaries use only comparable
numeric claims with decidable hypotheses. Consult `results` for symbolic,
conditional and asymptotic claims and for other parameter values.

### Algorithms and executable code

Follow a circuit's `algorithm` to its `map`. Implementations can refer to
external code. Only kernels with compatible artifacts can run on demand.
A mathematical record can appear before any native build exists.

Both map indexes below carry `map` (ID), `revision` (map revision) and
`selection_id` (a digest shared by the pair). Match all three before
combining files. On mismatch refresh both or use the current snapshot.

#### Kernel candidates

`maps/{id}/kernels.json` groups candidates in an `implementations` array.
Each item gives `id`, `slug`, `algorithm`, `circuit`, `circuit_revision`, `instance`, `domain`, `parameters`,
`basis`, `input_dimensions`, `output_dimension`, `layouts`, `data_types`,
`batched`, `conditions`, `default` and `kernels`. Dimensions count coefficients
in map input order. Conditions include restrictions such as a nonzero divisor.

Each kernel gives `id`, `backend`, `architecture`, `requires` (all required
instructions), `fused_multiply_add` and `artifacts`. Each artifact choice
gives `sha256`, `os`, `architecture`, `abi_version`, `data_types`, `layouts`
and runtime requirements such as `libc` and `minimum_libc`. Even a portable
scalar routine needs a library built for the host platform.

For example, quaternion implementation `I000004` realizes `A000003` through
`C000004` on `M000001`. Its AVX2 kernel `K000018` requires AVX2 and FMA.
The inputs and output each have four coefficients ordered `1, i, j, k`.
The real scalar domain and the choice of `float64` storage are separate.

#### Timing and accuracy

`maps/{id}/performance.json` contains a `measurements` array. Timing and
stability can come from separate runs. Each row links to its `benchmark` ID.

| Fields | Meaning |
|---|---|
| `instance`, `kernel`, `artifact`, `dtype`, `layout` | Map instance, kernel ID, library SHA-256, precision, and memory layout. |
| `platform`, `protocol`, `workload` | OS, architecture and CPU model, procedure and input distribution. |
| `batch_size` | Evaluations per call. A study covering several sizes declares its range. |
| `timing` | `mean_ns_per_element`, `median_ns_per_element` and `samples` for complete map evaluations. |
| `stability` | `metric`, `normalization`, `mean`, `maximum`, `p99`, `samples` and `undefined` (count of undefined errors). |
| `guarantees` | Verified error claims with metric, bound, hypotheses, scope and proof reference. |

Missing statistics are `null`. For `relative-l2`, divide the Euclidean norm
of the error by the norm of the reference output. A zero denominator gives
an undefined error. A missing or undefined observation cannot count as zero
or certify a tolerance. A measured maximum applies only to the tested inputs.
A proved bound must cover the computation, including precision, rounding
behavior and any restrictions on inputs.

#### Leaderboards

`maps/{id}/leaders.json` gives the winners for one map without
a scan of its candidates or measurements. Check `map`, `revision` and
`selection_id` against `kernels.json` before using a native pick. This small
file can change independently of the catalogue. It has its own ETag and
is outside the snapshot and change log. Revalidate it directly on refresh
even when the manifest is unchanged. The selection ID identifies the
underlying catalogue files, not a version of the winners.

Each value of `profiles` contains a `profile` and its `leaders`. Treat the
profile key as opaque. Match the instance, scalar domain, basis, dimensions,
conditions, platform (including CPU), precision, layout, batch size,
protocol and workload exactly. Different backends can compete on that
profile. Prefer the following lookups for unconstrained requests.

| Python strategy | Key in `leaders` | Lower score wins |
|---|---|---|
| `fastest` | `["fastest"]` | Median nanoseconds per evaluation from a dedicated run |
| `most-accurate` | `["most_accurate"][metric][normalization]` | Maximum observed error on the stated workload |

A winner gives `algorithm`, `circuit`, `implementation`, `kernel`, `backend`,
`artifact`, `benchmark` and `score`. Ties use kernel ID, artifact digest
and then benchmark ID. A missing key means insufficient data. Neither
null scores nor undefined errors win. An empty `profiles` object is valid.

For example, given a decoded response and the key of a matching profile,
Python can read two kernel IDs directly.

```python
leaders = board["profiles"][profile_id]["leaders"]
fastest = leaders["fastest"]["kernel"]
accurate = leaders["most_accurate"]["relative-l2"]["l2"]["kernel"]
```

The API repository also provides `generator.leaders.select(board, strategy,
profile_id=...)`. Supply `metric` and `normalization` for accuracy. The
helper returns the entire pick and raises `LookupError` for missing data.
Before execution, check compatibility, revocations and signature as below.
If the winner is ineligible or the request includes tolerances or additional
filters, use the detailed candidates and measurements to rank eligible
alternatives. A leaderboard alone cannot establish a tolerance.

The separate `reference` field is null until a website profile is imported.
Its `profile` describes the website's machine and experiment. Its `leaders`
are keyed directly by `fastest` and `most_accurate`, with the same IDs as
the site. Scores are median nanoseconds per evaluation and maximum observed
relative error over the site's defined samples. These picks retain the
source revision and report digests. They have no signed artifact binding.
They can identify the site's selected implementation and backend, including
for a shared runner, but cannot authorize a download or establish the
fastest implementation on a user's CPU.

```python
from generator.leaders import select

pick = select(board, "most-accurate", reference=True)
kernel_id = pick["kernel"]
implementation_id = pick["implementation"]
```

#### Selecting a kernel in Python

The proposed `opentanuki` interface returns a callable. Omitting
`strategy` selects `default`. A sole compatible implementation can be
selected directly. If several remain without a designated default, ask
for a choice. Selection can wait
until the first call reveals the precision and batch dimensions. With
`dtype` and `batch_size` supplied, `prepare()` can cache the library before
timing starts.

```python
import numpy as np
import opentanuki as ot

multiply = ot.algorithm.get(
    map="quaternion-multiplication",
    strategy="fastest",
    dtype="float64",
    error_metric="relative-l2",
    max_observed_error=1e-12,
)
a = np.array([0., 1., 2., 3.])
b = np.array([1., 2., 3., 0.])
c = multiply(a, b)
```

1. Resolve the map and specialization. Explicit algorithm, circuit,
   implementation or kernel IDs restrict the candidates. Check input count,
   basis, trailing coefficient dimensions, common batch shape, dtype, layout
   and input conditions on every call.
2. Check the OS, architecture, runtime, native calling convention
   (`abi_version`) and instructions usable by the process.
3. Apply all requested tolerances with matching metric and normalization.
   `max_mean_error` tests the sample mean, `max_observed_error` the sample
   maximum and `max_proven_error` a verified upper bound. Each test is
   inclusive. Require applicable evidence for every constraint.
4. Rank survivors by the chosen strategy. Break ties by kernel ID, then
   digest. If none qualifies, report the unmet requirements. Never silently
   relax a tolerance, change precision or substitute a default.
5. Load the verified library and invoke the chosen implementation and
   backend explicitly. Return a NumPy array with the input batch shape and
   output coefficient dimension. Expose selected IDs, digest, benchmark
   sources and selection reason for inspection.

| Strategy | Selection rule |
|---|---|
| `fastest` | Lowest median nanoseconds per evaluation among comparable dedicated runs. |
| `most-accurate` | Lowest observed maximum for the requested metric on a common workload. |
| `fewest-products`, `fewest-operations` | Lowest exact circuit cost for the specified model and measure versions. |
| `default` | Registered default implementation and compatible native dispatch, subject to all filters. |

For `fastest`, prefer an exact CPU and batch match. With caller permission,
use the nearest measured batch size on that CPU (smaller on ties), or a
specified comparable CPU as an estimate. Report the profile used. Compare
only candidates measured under the same protocol and profile. Shared-runner
regression timings cannot rank kernels. Report insufficient data when no
comparable measurement exists. A future `fastest-local` strategy could
time candidates on the user's computer.

#### Downloading and reusing code

`artifacts/{digest}.json` contains a signed descriptor with `sha256`,
`size_bytes`, HTTPS `url`, `format` (`so`, `dylib` or `dll`), platform and
runtime requirements, `abi_version`, `source_revision` and `exports`. Each
export identifies the map, algorithm, circuit, implementation, kernel,
dtype, layout, required CPU features and callable symbol. A library can
bundle several backends for one map. Its URL can point to a GitHub Releases
asset in the kernels repository independently of catalogue updates.

Verify the [signature](BUILDING.md#signing-native-libraries) with a trusted
key shipped with the client. Match the digest, platform and export against
the signed descriptor. Download only from approved HTTPS locations, check
size and SHA-256 before loading, then install atomically in a private cache
keyed by digest. Check the loaded library's ABI and native CPU support
before calling the routine. Reject failed checks.

On every manifest refresh persist both revocation lists, evict affected
selections and reject any library signed by a revoked key or matching a
revoked digest. Rotating keys requires distributing the replacement public
key to clients before using it. A manifest cannot grant trust to a new key.
An offline client can enforce only the revocations it has already received.

Recheck cached bytes and trust before loading. Offline calls can reuse a
cached selection and verified library. Report the cached update ID and fail
clearly on a cache miss. Cache choices by specialization, workload, hardware,
constraints, strategy and `selection_id`. Reconsider the choice when any
of these change. A different choice can reuse the same library.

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

When comparable lower and upper bounds coincide, return that value as
exact and cite both results. Otherwise an exact lookup without applicable
evidence returns `null`. Evaluate only supported formulas with known inputs.

Keep the update ID and supporting result IDs and revisions with each
answer. Recompute it when the applicable results or hypotheses change.

For example, a Python client can resolve a domain once and reuse it for
each operation. These calls illustrate the proposed interface.

```python
import opentanuki as ot

H = ot.object("quaternions", domain="real-numbers")
description = H.description
maps = H.maps()
associative = H.property("associative")
product = H.map("multiplication")
definition = product.definition
bounds = product.bounds(measure="tensor-rank", model="MOD000001")
rank = bounds.exact
```

## Publication guarantees

Every published result, theorem and property assertion is checked in Lean, in the
catalogue's own proofs or in an external formalization, by a check that covers
the whole claim. The manifest names this policy `lean-verified`, and a record
that stops meeting it is retired rather than kept without proof. The policy
covers claims, not descriptions: definitions and descriptive metadata need no
proof, and benchmark measurements describe experiments rather than prove bounds.
The selection rules are in [BUILDING.md](BUILDING.md).
