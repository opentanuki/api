# Open TANUKI API v1

The API publishes the [Open TANUKI catalogue](https://github.com/opentanuki/database)
as static JSON files. An object lists its operations. Each map collects the
complexity results a client needs to compare bounds. The individual results
give the evidence for those bounds.

## Reading the catalogue

Use `GET` relative to `https://api.opentanuki.com/v1/`. Paths are case-sensitive.
All JSON uses UTF-8. Clients select parameters and filter records locally.
Version 1.0 describes available implementations and their benchmarks.
Downloading and running compiled kernels is outside its scope.

To look up the tensor rank of real quaternion multiplication, follow these
records in order.

| File | What to read |
|---|---|
| `index.json` | `objects.quaternions` gives `O000004`. The entry for `real-numbers` in `domains` gives `D000001`. |
| `objects/O000004.json` | `_meta.operations.multiplication` lists the product map `M000001`. |
| `maps/M000001.json` | `_meta.results` includes the exact rank 8 over `D000001` under model `MOD000001` and measure `MEAS000001`, both at version 1. |
| `results/R000003.json` | The statement and evidence identify the sources, Lean declaration and verification `V000002`. |
| `verifications/V000002.json` | The target for `R000003` explains what Lean checked. The run gives the outcome for that target. |

## Files

Replace `{id}` with the permanent identifier of the record. A missing file
returns HTTP 404. Check the response status before decoding JSON. An empty
list means the release contains no matching entries.

| Path | Contents |
|---|---|
| `manifest.json` | Release identifier, source revisions, record counts and download details. |
| `index.json` | Identifiers, names, slugs and aliases by collection. |
| `domains.json` | Scalar domains keyed by identifier. |
| `models.json` | Computational models keyed by identifier and then by version. |
| `measures.json` | Cost measures keyed by identifier and then by version. |
| `vocabulary.json` | Terms and predicates used in the catalogue. |
| `families/{id}.json` | Family definition, immediate subfamilies and direct members. |
| `objects/{id}.json` | Construction, parameters, properties and associated maps. |
| `maps/{id}.json` | Map definition, input and output bindings, result summaries and related software. |
| `results/{id}.json` | One claim with its hypotheses, evidence and dependencies. |
| `algorithms/{id}.json` | Procedure, costs, circuits and implementations. |
| `circuits/{id}.json` | Circuit description and any recorded straight-line program. |
| `implementations/{id}.json` | Software, supported platforms, entry points and benchmarks. |
| `benchmarks/{id}.json` | Implementations compared, workload, environment and measurements. |
| `references/{id}.json` | A cited publication, repository or other source. |
| `verifications/{id}.json` | Checked statements, scope, replay instructions and run outcomes. |
| `catalogue.json.gz` | Gzip-compressed copy of the public catalogue for offline use. |

## Finding records

In `index.json`, each collection maps canonical slugs to IDs. Records without
slugs appear in `ids`, which lists every published ID with its `collection`
and, when available, its `name` or `title`. A problem entry also gives its
`map` ID. The `aliases` dictionary groups alternative names by collection.
Each alias maps to an array of candidate IDs. Report ambiguity if several
candidates remain.

The following excerpt shows the entries for quaternion multiplication.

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

Use the version named in each model or measure reference. For example,
`{"id":"MOD000001","version":1}` selects `models["MOD000001"]["1"]`
when `models` holds the contents of `models.json`. Keep any parameter
values in the reference.

## Records and generated fields

Published records retain the field names and meanings of the
[database schemas](https://github.com/opentanuki/database/tree/main/schemas).
The API reserves `_meta` for generated fields. Every record includes
`_meta.release` and may include `_meta.website` for its catalogue page.

| Record | Additional fields under `_meta` |
|---|---|
| Family | `families` and `objects` list immediate children and direct members. |
| Object | `maps` lists maps that use the object. `operations` groups its defining operations by name. |
| Map | `arity` counts independent inputs. `objects` lists associated objects. `results` holds claim summaries and `problems` maps problem IDs to their records. |
| Map | `algorithms`, `circuits`, `implementations` and `benchmarks` list records for the map. |
| Algorithm | `circuits` and `implementations` list realizations of the procedure. |
| Circuit | `program` contains the decoded straight-line program when stored in a separate file. |
| Implementation | `benchmarks` lists comparisons in which the implementation took part. |

Sort generated ID lists and remove duplicates. Use `[]` for an empty
list and `{}` for an empty dictionary. Preserve the order of inputs, basis
elements, circuit gates and other ordered data.

When `definition.type` is `object-operation`, use `definition.object`, `definition.operation`
and `definition.bindings` to identify the operation and its specialization.
Each operation name maps to an array of map IDs. Include a map in `maps` if
its inputs, output or `definition.object` refer to the object. An input or
output alone does not make the map a defining operation.

### Properties

Each entry in `properties` states whether a property holds under its
assumptions. All assumptions must hold together. If `assumptions` is
absent, the assertion covers every admissible choice of parameters.
If no assertion applies, the answer is unknown. A search for noncommutative
objects requires evidence that commutativity fails.

For example, quaternion multiplication is associative for every admissible
base ring. It is commutative in characteristic two and noncommutative over
the reals. A query with the ring unspecified should preserve these cases.

### Complexity results

Each entry in `_meta.results` copies `id`, `model`, `measure` and `relation`
from a published result. It also copies `domain`, `parameters`, `assumptions`,
`constraints`, `asymptotic` and `value` whenever present. The enclosing map
supplies the map ID. For example, `R000003` contributes this entry.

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

Apply a claim only when the requested case satisfies its hypotheses.
For example, a bound valid for all fields applies over the reals. A bound
proved only over the reals cannot be assumed for every field. Keep claims
with unresolved conditions separate from applicable bounds.

Compare bounds for the same map, model, measure, versions, parameter
choices and constraints. An unspecified model may leave several distinct
questions.

Take the greatest applicable lower bound and the least applicable upper
bound. An exact value supplies both. Equal bounds establish the exact
value. Report conflicting bounds with their sources. Keep incomparable
formulas as separate candidates and preserve the IDs supporting each answer.

Clients should represent an unknown numerical bound or exact value as
`null` (`None` in Python). Zero is a valid cost. Keep asymptotic comparisons,
feasibility claims and Pareto frontiers separate from scalar bounds.
A list of attainable points alone cannot establish that a frontier is complete.

## Publication

Build every file from the same public selection of database records.
Publish a complexity result only when it is active, established and accepted,
and a passing Lean check covers the whole claim. Match the result ID to
the verification target and its outcome at the pinned source revision.
Require a reviewed explanation of how the formal statement establishes
the claim. A citation or a successful check of another target is insufficient.

Publish a property assertion only when its proof identifies a checked Lean
statement establishing the stated value under the recorded hypotheses.
Definitions and descriptive metadata may appear without verified results.
Benchmark measurements describe experiments and carry no proof of an error
bound by themselves.

Apply these rules before constructing indexes, summaries and downloads.
For shared verification records, retain only published targets and their
outcomes. Validate every published record link and proof reference before
deployment. A failed build leaves the previous release in place.

## Releases and offline use

| Manifest field | Meaning |
|---|---|
| `api_version` | Version of the response format, initially `1.0.0`. |
| `release` | Unique identifier of this catalogue snapshot. |
| `generated_at` | UTC publication timestamp in ISO 8601 format. |
| `database_revision`, `proof_graphs_revision`, `api_revision` | Full Git commit IDs of the three source repositories. |
| `publication_policy` | `lean-verified` for this release series. |
| `statistics` | Number of distinct published IDs in each collection. |
| `catalogue` | Download path `url`, compressed byte count `size_bytes` and lowercase hexadecimal `sha256` of the compressed file. |

The snapshot contains `release`, the decoded `index`, `vocabulary`, `domains`,
`models` and `measures`, and a dictionary keyed by ID for each collection
served as individual files. Each entry equals the corresponding JSON response.
Problems are embedded in their maps. The snapshot excludes the manifest,
external repositories and binary artifacts.

The index and each shared dictionary include `_meta.release`. Cache files
by release. If records belong to different releases, refresh
the manifest and retry or use a single verified snapshot. A new catalogue
release can add records without changing the API version. Breaking changes
to paths or field meanings require a new major version.
