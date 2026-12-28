# Publishing the rolling API

The [v1 contract](SPECIFICATION.md) describes what clients read. Publish
after accepted changes, even several times a day. No catalogue tags or
scheduled releases are required. A kernel build, a new measurement and a
mathematical contribution can each update the API independently.

## Local build

Use Python 3.11 or later on a POSIX host with sibling checkouts of
`database`, `proof-graphs` and optionally `kernels`. Only use trusted
checkouts. The generator runs the database's own linter and circuit parser.

```sh
python -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python -m generator --kernels ../kernels
TANUKI_V1=public/v1 python -m unittest discover -v
python -m generator.serve --port 8000
```

Open `http://127.0.0.1:8000/v1/manifest.json`. To build without a native
registry, omit `--kernels`. Candidate lists will be empty. No binaries are
required to publish the catalogue. Use `--database` and `--proof-graphs` to
override input locations. For extracted archives, provide the full commit
IDs with `--database-revision`, `--proof-graphs-revision`,
`--kernels-revision` or `--api-revision` as applicable. The operator must
verify the archive provenance. Git checkouts must be clean.

Use the same `--output` (default `public/v1`) for successive runs. The
generator owns this symlink and its adjacent build directories. Preserve
them between runs. For a static host, copy the *contents* of the resolved
directory to `/v1/` and configure the HTTP headers in the specification.
The build never deploys files or publishes a library.

## Append-only publication

Use the matching database tools with `tools.incremental`. Keep the output tree,
its symlink, and the private cache directory between runs. Run the following
from the API checkout with sibling database and proof graph checkouts.

```sh
export TANUKI_VALIDATION_CACHE="$HOME/.cache/opentanuki/catalogue.sqlite3"
# First publication
python -m generator
# After committing additional records and their verification files
python -m generator --append-only
```

Use the same native, proof and trust options on each invocation. With a
database checkpoint from `python -m tools.lint`, the first publication reuses
that validation. The publisher stores a separate private receipt next to the
SQLite file, keyed by output path. It binds the last published manifest to the
database inventory, evidence matches and generator version. Protect both files
as trusted build state. Keep them outside the checkout and served tree.
No changes to client URLs or to the public snapshot format are required.

An append checks new source rows and reuses previous evidence decisions.
A new verification can publish an earlier result and unblock its dependents.
Only affected maps need new bounds. Existing responses keep their revisions
and unchanged files can share storage between builds. A full snapshot is
still read and written on every publication. Time and memory for that work
grow with the catalogue. Batch several additions in a single publication.

In append-only mode, incompatible or missing state stops the command.
Use `--full` for an intentional audit after edits, removals or rule changes.
With neither flag, a missing or invalidated checkpoint permits an automatic
audit. A changed proof graph or attestation set refreshes the corresponding
proof decisions. Changed native inputs require the relevant native checks.
A failed build before the atomic switch leaves the prior publication current.
If the private receipt is lost after a switch, rebuild with `--full`.

## Inputs

Pin the database, proof graphs, API generator and available kernel registry
to full Git commit IDs. Record them in the manifest. Keep a build inventory
of signed artifact descriptors and measurement reports with their source
URLs and SHA-256 digests. Record its digest as `native_index` and preserve
the inventory with the build inputs. Use `null` until one exists.

Serialize publication. A queued build can incorporate several accepted
changes. Start from the last successful manifest and refresh all source
heads before pinning. If another publication wins the race, rebuild the
comparison against it. Never overwrite newer data with a stale build.
Skip unchanged inputs. Assign each publication a unique URL-safe `update`
ID and link it to `previous_update`. Only the format uses `api_version`.

Run catalogue validation first. Use the permanent IDs assigned to accepted
records. Resolve every link by ID, including model and measure versions.

## Selecting records

A result is published only when it is active, established, and accepted, and a
passing Lean check covers the whole claim. That check is the result's target in
a verification record, with its outcome at the pinned Lean revision and a
reviewed explanation of how the formal statement establishes the claim; a
citation, or a passing check of another target, is not enough. Since a
verification pins the revision at which it ran, its outcome stays valid, and
a change to the claim, its dependencies or the verification requires a new
check. Apply the same standard to theorems and proven error guarantees.

A property assertion is published only when its `proof` identifies a checked
Lean statement that establishes the stated value under the recorded hypotheses:
a proof-graph node built from the pinned proof-graph revision, or a theorem of
an external formalization at the revision that its reference names, such as
`CFSG.Milestones.cat_converse`. Records that make no claim need no proof, so
definitions, descriptions, census files, and benchmark measurements are
published as they are.

Only use a proof-graphs revision whose Lean checks have passed. The builder
resolves property nodes in its manifests and reads per-target outcomes in
the database. It does not run Lean. Supply `--attestations receipts.json`
for separately checked theorem and external property claims. Each reviewed
receipt in the JSON array names `target`, `reference`, `revision` (full commit),
`declaration`, `outcome` (`passed`) and a nonempty `correspondence`. Omit claims
without matching evidence.

## Building lookup files

The source schemas in `schemas/` were copied under MIT from database commit
`b5365ea643606da1aa700795d75561ffc129751e`. They are frozen inputs to v1.
`generator/schemas.py` adds the API metadata and generated document schemas,
assigns public schema IDs and validates responses before publication. Change
the translation code when a source schema changes. Keep v1 wire names stable.


Generate `index.json` as a directory to the collection indexes, and build
object operations from the selected records. Keep the parameter bindings on
each input and output. Build map summaries and `bounds.json` from the same
results. Preserve revisions, domains, hypotheses, constraints, and asymptotic
regimes. Use one instance key function across bound summaries, intervals,
native candidates, and measurements. Include only published targets in
shared verification records.

Join each circuit to its algorithm and map, and each implementation to
its circuit when present. Include external implementations even when they
have no downloadable code. For native routines, check the registry against
the database IDs, basis, dimensions, input conditions, layout, precision,
instruction requirements and ABI. Reject conflicting links and placeholder
IDs. A valid record without a binary remains discoverable.

## Signing native libraries

The kernels build produces native libraries separately from the API.
Group implementations and instruction sets by map and target platform
where practical. Extract the actual exports from the tested build. Test
the native interface and scalar fallback on the target, including vector
tails. Publish only tested artifacts. Keep the same artifact when the
catalogue changes without a code or build change.

Upload each library under an immutable name to the kernels repository's
GitHub Releases assets. Verify the uploaded bytes. For each SHA-256 digest,
produce one descriptor as specified in [the download contract](SPECIFICATION.md#downloading-and-reusing-code).
Include the target OS, architecture, runtime dependencies, ABI, source
commit and exact exports. Never repoint an existing URL to different bytes.

The v1 signature envelope has three strings, `key_id`, `payload` and
`signature`. Encode both payload and signature in standard padded Base64.
Sign the exact UTF-8 JSON payload bytes with Ed25519 using a maintained
signing library in a trusted build environment. The payload is the descriptor.
Keep signing keys outside the catalogue builder. The builder and Python
client verify the signature before interpreting the payload, using an
independently distributed trusted key for `key_id`. Reject unknown keys,
duplicate JSON keys, mismatched digests and unapproved download locations.
Restrict redirects to trusted HTTPS asset hosts. Test key rotation before
removing a trusted key.

Pass `--trust trust.json` with `keys` mapping stable key IDs to Base64
Ed25519 public keys and `revocations` containing `keys` and `artifacts`
arrays. Keep IDs unique across rotations. Revocations are cumulative.
The builder drops revoked artifacts and their measurements. Clients also
check cached libraries against the last trusted policy.

Pass `--inventory inventory.json` with arrays `artifacts` and `reports`.
For each artifact give `envelope` and `file`, a relative path to the
downloaded binary to verify. For each normalized report give `file` and
`sha256`. Its contents are an array of performance rows matching the API.
The inventory is a trusted build input. Keep binaries, reports and signing
keys outside the published directory. Absent reports produce empty
measurement lists.

## Preparing measurements

Import timing and stability independently. Require an exact artifact digest,
kernel ID, build settings, platform, dtype, layout, protocol and workload
for each selectable measurement. Keep unbound and historical reports for
inspection only. A replacement library needs its own evidence. Benchmark
and stability runs can be reused for unchanged bytes under the same protocol.

For each timed block divide elapsed nanoseconds by completed evaluations.
Publish the mean and median of those block values and the block count.
Separate dedicated runs from shared CI regression checks. Preserve batch
sizes, including sizes with scalar tails. Summarize error against the
reference at the stored inputs. Keep the metric, normalization, sample
count, undefined count and available statistics. Never infer a proof from
a measurement. Attach a guarantee only when its proof covers the relevant
routine, arithmetic, inputs and error metric.

Generate `kernels.json` and `performance.json` for every active map, using
empty arrays when appropriate. Sort by stable IDs and workload keys.
Compute `selection_id` as the lowercase SHA-256 of the UTF-8 JSON array
`[kernels, performance]` in that order, omitting both `selection_id` fields.
Use RFC 8785 canonical JSON and reject nonfinite numbers. Insert this digest in both files. Invalidate both
when candidates, artifacts, costs, conditions or measurements change.
Include referenced circuit revisions in the candidate data for this purpose.

## Publishing a leaderboard

Build v1 once with the ordinary generator to initialize the new schemas,
per-map files and checkpoint. Each map has a small `leaders.json` beside
`kernels.json`. There are two ways to update this file independently.
Run either command against the trusted build tree before deployment.
Use `--output` for a nondefault v1 symlink.

```sh
# Copy the website's current picks for one map.
python -m generator.leaderboard --map M000001 --website ../opentanuki.com/content/measurements

# Compete new, trusted measurements of already published signed builds.
python -m generator.leaderboard --map M000001 --report new-rows.json
```

The website importer reads the map's profile and at most two winning
files, then resolves changed picks against the published kernel records.
Use a consistent website checkout. The site owns its comparison and tie
rules. A reference pick never enters the native ranking.

A report is a JSON array in the same normalized format as the inventory
reports. Supply only new observations for this map. The benchmark and
signed exports must already be published. The routine reads the current
leaderboard, that map's candidate index and one record per distinct
submitted kernel. It checks only the new rows. It does not open the
database, previous reports, binary files or the full snapshot. Each
eligible score competes only with its current winner. File I/O still scales
with the size of the selected map's index and profiles.

Use protocol `dedicated` or `dedicated/<protocol-id>` only for dedicated
timings. A non-dedicated `run_kind` always excludes timing. Use distinct
protocol and workload identifiers whenever the experiments differ.
Positive medians and defined maximum errors with zero undefined samples
can compete independently. Supply guarantees through the ordinary builder.

Both commands use the publisher lock. A failed batch leaves the published
file alone. A losing batch does not rewrite it. Deploy only the changed
`maps/{id}/leaders.json` for a standalone refresh. Keep the output tree
private to the publisher and serve copies read-only. Like the catalogue
checkpoint, the current leaderboard is trusted build state.

The ordinary generator also computes native winners from the inventory.
Keep the complete reports in the inventory for durable history, detailed
queries and disaster recovery. Append new report and artifact descriptors
at the ends of their arrays. With compatible checkpoints, the publisher
reuses verified exports and old measurements and scores only additions.
A fast update can precede inventory ingestion. Replaying identical scores
does not change the winners. Compatible catalogue appends preserve the
website picks and fast updates, including across a change in map revision.

A correction or removal is not a new observation. For superseded scores,
trust changes or incompatible inputs, rebuild from the authoritative
inventory with `--full` and rerun the website import. A fresh build drops
standalone picks absent from its inputs. The independent leaderboard is
outside the catalogue snapshot and change log. Clients revalidate its URL
directly. A normal catalogue publication still serializes the full snapshot.

## Retiring records and computing revisions

A build compares its selection with the previous publication. A published record
that is no longer selected becomes a retired record, with its status taken from
the database: `merged` or `deprecated` from its `lifecycle`, with the reason and
`replaced_by`, or `withdrawn` or `disputed` from the review status of a result.
The database retires published records and never deletes them, so a published
record that disappears for any other reason stops the build.

Compare record content including generated links but excluding its own
revision and change ID. Start revisions at 1. Increment changed records
once, including newly retired ones, and set `_meta.changed` to the update
ID. Compute result revisions before map summaries. Keep unchanged files
byte-identical. Include derived path changes in `refresh` and `remove`,
even when no records changed. Exclude independent leaderboards, the manifest, snapshots and change
logs from their own change lists.

## Checking and deploying

Before publishing, check references, retired IDs, census digests, snapshot
contents, signatures and all measurement joins. Exercise the quaternion
lookup from object to bound and from map to a supported kernel. Test
unavailable CPU features, wrong ABI, missing or undefined errors, unmatched
tolerances, stale indexes, corrupted downloads and offline cache reuse.
Check that a benchmark-only update changes the selection without requiring
a new library and a metadata-only update can reuse the native inventory.

Stage a complete static site. Generate the snapshot and its digest, change
log and manifest from the same inputs. Deploy the tree together, or publish
the manifest last on hosts that support ordered writes. A failed check
leaves the previous publication current. Revalidate the manifest and mutable
paths when refreshing. Use conditional requests where supported. Retain
change logs for 90 days and each snapshot for one day after replacement.
Keep binaries outside the Pages deployment. A snapshot expiring does not
retire a kernel or invalidate a cached library.
