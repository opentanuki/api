# Publishing the Open TANUKI API

This page describes how the files of the API are generated from the Open TANUKI
database and its sibling repositories, how they are checked and signed, and how
they are deployed. It is written for the maintainers who publish the API, for
the GitHub Actions workflow that signs and deploys each publication, and for
contributors who want to preview a change in a local copy. The files meet the
contract of [SPECIFICATION.md](SPECIFICATION.md), which this page does not
restate.

Publication is continuous and incremental, so every accepted change can reach
clients within minutes while a publication recomputes only what that change
affects. There are no tags or scheduled releases: a kernel build, a new
measurement, and a mathematical contribution each update the API on their own.
Every output is derived from pinned commits and trusted inputs, so any
publication can be repeated and checked.

The page has ten parts:

1. **Building and previewing locally.** One command builds the tree that a host
   serves, and a small server previews it.
2. **Sources and trusted inputs.** Every publication is derived from pinned
   commits and three trusted files.
3. **Incremental publication.** Fingerprints and a private state let a
   publication touch only what changed.
4. **Which records are published.** The builder selects the claims checked in
   Lean and the records that make no claim.
5. **Native libraries and measurements.** Signed libraries and bound
   measurements enter through the inventory.
6. **Leaderboards.** The winners of one map can be updated without a publication
   of Open TANUKI.
7. **Retirements and revisions.** The comparison with the previous publication
   decides both.
8. **Signing.** Keys with roles sign the descriptors, the manifest, and the
   leaderboards, and they never reach the builder.
9. **Checking and deploying.** A publication is checked and then deployed so
   that no client sees parts of two.
10. **Changing the generator.** The wire format stays fixed while the database
    and the generator change.

## Building and previewing locally

A local build produces the same tree that a public host serves, and a small
server previews it with the HTTP behaviour that the specification requires of
hosts.

A build needs Python 3.11 or later on a POSIX host, with sibling checkouts of
the Open TANUKI database and of the proof graphs and, for native code, of the
kernels repository. These checkouts must be trusted, because the generator runs
the database's own linter and circuit parser. From the API checkout, these
commands install the dependencies, build the API, test it, and serve it:

```sh
python -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python -m generator --kernels ../kernels
TANUKI_V1=public/v1 python -m unittest discover -v
python -m generator.serve --port 8000
```

The generator writes the tree under `public/v1`, the tests check it, and the
server serves it at `http://127.0.0.1:8000/v1/`, where `manifest.json` is the
place to start. `public/v1` is a symlink that the generator owns, together with
the two build directories beside it, and successive builds reuse all three, so
they stay in place between runs. The tests check a generated tree only when
`TANUKI_V1` names it, and the server answers conditional requests and allows
cross-origin reads as a public host must. Without `--kernels` the lists of
native candidates are empty, since no binary is needed to publish the
mathematics.

The generator takes these options:

| Option | Effect |
| --- | --- |
| `--database`, `--proof-graphs`, `--kernels` | The checkouts to read, which default to the sibling directories of the API checkout, except that native code is left out without `--kernels`. |
| `--database-revision`, `--proof-graphs-revision`, `--kernels-revision`, `--api-revision` | The full commit identifier of a source, which a Git checkout must match and an extracted archive must supply. |
| `--output` | The symlink of the published tree, `public/v1` by default. |
| `--cache` | The validation checkpoint shared with the database's linter. |
| `--trust`, `--inventory`, `--attestations` | The three trusted inputs described under [Sources and trusted inputs](#sources-and-trusted-inputs). |
| `--full` | An audit that recomputes and validates every response. |
| `--append-only` | A publication that accepts additions only. |

The trusted inputs and the two modes are explained in the parts below.

## Sources and trusted inputs

Every publication is derived from pinned sources and three trusted files, and
the build refuses to publish when either is not what it claims to be.

The Open TANUKI database, the proof graphs, the generator itself, and the kernel
registry when it is present are each pinned to a full commit, which the manifest
records. A Git checkout must be clean and, when a revision option names a
commit, at that commit. An extracted archive needs its full commit identifier
and an operator who has verified where the archive came from, since the build
cannot check its provenance. A build that finds a source moved while it was
running stops instead of publishing a mixture.

A build trusts three files, whose digests the manifest records as
`trust_revision`, `native_index`, and `attestations_revision`:

- **The trust policy** (`--trust trust.json`) maps stable key identifiers to
  Base64 Ed25519 public keys under `keys` and lists the revoked key identifiers
  and artifact digests under `revocations`.
- **The native inventory** (`--inventory inventory.json`) lists each signed
  library under `artifacts` as its `envelope` together with `file`, the relative
  path of the downloaded binary to verify. It lists each normalized measurement
  report under `reports` with its `file` and `sha256`, it needs the trust policy
  and the kernels checkout, and without it the measurement lists are empty.
- **The attestation receipts** (`--attestations receipts.json`) record theorems
  and properties of external formalizations that were checked apart from the
  database's verification records. Each receipt names its `target`, `reference`,
  full `revision`, `declaration`, the outcome `passed`, and a nonempty, reviewed
  `correspondence`, and any observed axioms must be among `propext`,
  `Classical.choice`, and `Quot.sound`.

Revocations accumulate, and a build whose trust policy would drop a revocation
stops. Clients keep every revocation they have received, so an API that forgot
one would contradict them and could make a revoked library look trustworthy
again.

Publications are serialized, and each starts from the last successful manifest.
A lock on the output tree keeps two publications from running at once, and a
queued run can absorb several accepted changes. A run refreshes all of its
sources before pinning them, so a stale build never overwrites newer data, and
when no input has changed it stops with the message "Already current". Each
publication receives a unique update identifier and names the one before it as
`previous_update`.

## Incremental publication

A publication recomputes only the files whose inputs changed, so its cost grows
with the size of the change and not with the size of Open TANUKI.

Three pieces of trusted state persist between publications and make this
possible. The first is the validation checkpoint that `python -m tools.lint`
keeps for the database, at its default location, at the path in
`TANUKI_VALIDATION_CACHE`, or at the path given by `--cache`. The second is the
publication state, a SQLite file beside the checkpoint whose name is derived
from the output path, and the third is the output tree with its symlink and its
two build directories. All three stay outside the checkout and the served tree,
because a tampered state could let a publication skip checks it should run. When
the state is missing or does not match the manifest, the next publication audits
everything. With this state in place, every publication runs the same command:

```sh
export TANUKI_VALIDATION_CACHE="$HOME/.cache/opentanuki/catalogue.sqlite3"
python -m generator                  # the first publication
python -m generator                  # after committing edits, additions, or retirements
python -m generator --append-only    # refuse anything but additions
```

A run finds what changed from digests alone, before it reads any record. The
database inventory gives the digest of every source file, so finding edited,
added, and removed records costs no reads, and lint revalidates only the changed
records and the records whose checks read them. With a checkpoint from an
earlier run of `python -m tools.lint`, even the first publication reuses that
validation.

Whether an output is rebuilt depends on its fingerprint. The fingerprint of a
record combines the digests of its published body, its links, its parsed
program, its map summaries, and its native artifacts with the digest of the code
that assembles them. Only the outputs whose fingerprints changed are
materialized, validated, and compared with the published file to decide their
revisions. Bounds, candidate and measurement indexes, collection indexes, census
files, and leaderboards have fingerprints of the same kind, so a change to the
code behind one kind of output regenerates only that kind, and a change to one
schema revalidates only the files that use it. Passing verification targets are
cached for each verification.

The new tree is written by bringing a spare tree up to date and switching the
symlink, so the live tree is never half written. The spare tree holds the
publication before the live one and receives only the paths that changed in the
last two publications, after which the switch makes it live and the old live
tree becomes the next spare. Unchanged files are hard links shared by both trees
and are never read or rewritten, and a failure before the switch leaves the
previous publication current.

The snapshot is cheap to update because it is one gzip member made of
independently compressed segments, each covering a fixed run of paths, so a
publication recompresses only the segments with a changed file and copies the
rest from the previous snapshot. The file itself is still written in full, since
each update has its own snapshot, while retained change logs and snapshots are
linked rather than copied.

Two modes and two kinds of change depart from this. `--append-only` stops on
edits, removals, and incompatible or missing state, and `--full` audits on
purpose: it reads and verifies the whole previous snapshot, recomputes and
validates every response, and rebuilds the publication state. A changed proof
graph or set of attestations refreshes the decisions that depend on proofs, and
edits to algorithms, circuits, implementations, kernels, or benchmarks rebuild
the native indexes from the whole inventory, as do map edits that change the
inputs or the scalar ring.

## Which records are published

A publication selects the records that meet the policy that the manifest names
`lean-verified`, together with the records that make no claim. Everything else
stays in the public database but not in the API.

A result is published when it is active, established, and accepted and a passing
Lean check covers the whole claim. That check is the result's target in a
verification record of a Lean run at a pinned revision, with full coverage, a
formal statement, and a reviewed explanation of how the formal statement
establishes the claim. Its latest outcome must have passed with no axioms beyond
`propext`, `Classical.choice`, and `Quot.sound`, and the result must cite
exactly the reference, revision, path, and declaration that were checked. A
citation alone or a passing check of another target is not enough, and every
dependency of the result must be published as well.

A check does not expire, because a verification pins the revision at which it
ran, but any change to the claim, to its dependencies, or to the verification
needs a new check.

Theorems and properties are published on the same standard, with evidence that
the builder reads but never produces. A theorem needs an attestation receipt
that matches its formalization. A property assertion needs a proof-graph node
built from the pinned revision of the proof graphs, which names the object when
the node lists objects, or a theorem of an external formalization attested at
the revision that its reference names, such as `CFSG.Milestones.cat_converse`.
The builder never runs Lean, so only a revision of the proof graphs whose checks
have passed may be used.

Records that make no claim that a proof could check are published as they are:
definitions, descriptions, problems, census files, and benchmark measurements.
Complexity assessments are published as editorial judgments with their written
justifications, even when some of the results they rest on are not published,
and retired records are published as retired.

## Native libraries and measurements

Native code reaches the API through the inventory, which joins signed libraries
and bound measurements to the records they describe, and a valid record without
a library stays discoverable.

### Libraries

The kernels repository builds, tests, and uploads libraries separately from the
API. Implementations and instruction sets are grouped by map and target platform
where practical, the exports are extracted from the tested build itself, and the
native interface and the scalar fallback are tested on the target, including the
tails of vector loops. Only tested libraries are published, and a library stays
the same when Open TANUKI changes without a change to its code or its build.

Each library is uploaded under an immutable name to the release assets of the
kernels repository, and each digest has one signed descriptor. The uploaded
bytes are verified after the upload, and the descriptor follows the [download
contract](SPECIFICATION.md#downloading-and-verifying-libraries), naming the
target platform, the runtime dependencies, the ABI, the source commit, and the
exact exports. An existing URL is never pointed at different bytes.

The builder verifies every library before any record refers to it, without
running downloaded code. It checks the signature of each envelope against the
trust policy and each binary against its descriptor, and it rejects unknown
keys, duplicate JSON keys, mismatched digests, and unapproved download
locations. It checks the kernel registry against the identifiers, basis,
dimensions, input conditions, layout, precision, instruction requirements, and
ABI recorded in the database, and it rejects conflicting links and placeholder
identifiers. Revoked libraries are dropped together with their measurements, and
binaries, reports, and keys stay outside the published tree.

### Measurements

Only measurements bound to exact bytes and conditions can select a kernel. A
selectable measurement names the artifact digest, the kernel, the build
settings, the platform, the dtype, the layout, the protocol, and the workload,
while unbound and historical reports stay available for inspection. A
replacement library needs its own evidence, and earlier runs remain valid for
unchanged bytes under the same protocol.

Statistics come from timed blocks and stored inputs, and a measurement never
stands in for a proof. Each timed block gives nanoseconds per completed
evaluation, and a measurement publishes the mean and median of these block
values with the number of blocks. Dedicated runs, whose protocol is `dedicated`
or `dedicated/<protocol-id>`, are kept apart from regression checks on shared
runners, and batch sizes are kept as measured, including sizes with scalar
tails. Errors are summarized against the reference at the stored inputs, with
the metric, the normalization, the number of samples, the number of undefined
errors, and the available statistics. A guarantee is attached only when its
proof covers the routine, its arithmetic, its inputs, and its error metric.

The two native indexes of a map are tied together by a selection identifier
computed from both. `kernels.json` and `performance.json` are written for every
active map, with empty arrays where nothing exists, and their entries are sorted
by stable identifiers and workload keys. The selection identifier is the
lowercase SHA-256 digest of the RFC 8785 canonical JSON array `[kernels,
performance]` without the two identifiers, with nonfinite numbers rejected, so
any change to the candidates, libraries, costs, conditions, or measurements of a
map changes it.

## Leaderboards

The leaderboard of a map can change without a publication of Open TANUKI, so a
new measurement or a new pick of the website reaches clients without rebuilding
anything else.

The ordinary build computes every leaderboard from the inventory, and one
command updates the leaderboard of one map in either of two ways. Both run
against the trusted build tree before deployment, with `--output` for a tree
other than `public/v1`:

```sh
# Copy the website's current picks for one map.
python -m generator.leaderboard --map M000001 --website ../opentanuki.com/content/measurements

# Let new trusted measurements of published libraries compete.
python -m generator.leaderboard --map M000001 --report new-rows.json
```

The website import copies the current picks of the website for one map into the
field `reference`, which never enters the native ranking. It reads the profile
of the map and at most two winning files from a consistent checkout of the
website and resolves the changed picks against the published kernel records,
while the website owns its comparison and tie rules.

A report update lets new trusted measurements of published libraries compete
with the current winners while reading almost nothing. The report is a JSON
array in the normalized format of the inventory's reports, holding only new
observations for this map, and its benchmark and signed exports must already be
published. The command reads the current leaderboard, the map's candidate index,
and one record for each submitted kernel, and it checks only the new rows,
without opening the database, earlier reports, binaries, or the snapshot. Each
eligible score competes only with its current winner, so the work grows with the
size of the map's index and profiles.

Only dedicated timings and defined errors compete. A timing competes when its
protocol is `dedicated` or `dedicated/<protocol-id>`, and a row whose `run_kind`
is not dedicated never competes on time. Different experiments need distinct
protocol and workload identifiers, positive medians and maximum errors without
undefined samples compete independently, and guarantees come only through the
ordinary build.

The publisher lock and an all-or-nothing write keep an update safe. A failed
batch leaves the published file alone, a batch that wins nothing does not
rewrite it, and a changed file is noted in a journal beside the symlink, so the
spare tree catches up at the next publication. A refresh of one map deploys only
its changed `leaders.json` and the signed copy, and like the validation
checkpoint, the current leaderboard is trusted build state.

The inventory remains the durable record of every measurement, and a compatible
publication keeps every quick update. Complete reports stay in the inventory for
history, detailed queries, and recovery, with new reports and descriptors
appended at the ends of their arrays. With compatible checkpoints, the publisher
reuses verified exports and old measurements and scores only the additions.
Replaying identical scores changes no winner, and a compatible publication keeps
the website picks and the quick updates even when the revision of the map
changes. A correction or a removal is not a new observation, so it needs a
rebuild with `--full` from the inventory and a new website import, which drop
the quick picks that are absent from the inputs.

## Retirements and revisions

A build compares its selection with the previous publication, and this
comparison decides which records are retired and which revisions increase.

A record is retired when it was published and is no longer selected, since a
published identifier must always resolve. Its status comes from the database
when the database retired it: `merged` or `deprecated` from its lifecycle, with
the reason and the identifier `replaced_by`, or `withdrawn` or `disputed` from
the review of a result. A result, a theorem, or a verification that the database
still holds but that no longer meets the publication policy is retired with the
status `unverified` and a reason, and the build lists these records as it
retires them. Such a record returns with a new revision once it is selected
again, and a run with `--append-only` refuses to retire anything.

The database retires records and never deletes them, so a published record whose
source has disappeared from the database stops the build, in an audit as in an
ordinary publication. The previous publication comes from the publication state,
or during an audit from the verified snapshot, so the check covers both.

A revision increases exactly when the published content of a record changes. The
comparison covers the content of a record and its generated links but not its
own revision and change identifier, revisions start at 1 and increase once in a
publication that changes the record, including the publication that retires it,
and `_meta.changed` names that update. Result revisions are computed before the
map summaries that copy them, and unchanged files stay identical byte for byte.
Derived paths that changed go into the lists `refresh` and `remove` of the
change log even when no record changed, while leaderboards, the manifest,
snapshots, and change logs are left out of their own change lists.

## Signing

Three kinds of file are signed, the artifact descriptors, the manifest, and the
leaderboards, each by a key whose role allows it, and no private key ever
reaches the builder of Open TANUKI.

A key is made with the tool in `signing/`, which creates an Ed25519 key with a
permanent identifier and the roles it may sign, `manifest`, `leaderboards`, and
`artifacts`:

```sh
python -m signing.keys generate --id ot-2027-a --roles manifest,leaderboards,artifacts \
    --private ~/keys/ot-2027-a.pem --passphrase-env OT_KEY_PASSPHRASE
```

The private key is written to a file outside every Git working tree, readable by
its owner alone and encrypted when a passphrase variable is named. The tool
prints the public key twice: as an entry for the trusted keys of the Python
client in `opentanuki/_keys.py` and as an entry for the `keys` of `trust.json`.

The publishing key exists only as a secret of the GitHub Actions workflow that
signs publications, and a standby key exists only on the maintainer's own
computer. Both public keys ship in the client, so the standby key can replace a
lost or compromised publishing key at once, without waiting for a new client
release to reach users.

A file is signed by signing its exact bytes into an envelope, and an envelope is
checked against the trust policy and a role:

```sh
python -m signing.keys sign --private KEY.pem --id ot-2027-a manifest.json manifest.signed.json
python -m signing.keys sign --private NEW.pem --id ot-2027-b --add manifest.json manifest.signed.json
python -m signing.keys verify --trust trust.json --role manifest manifest.signed.json
```

The option `--add` adds a second signature to an existing envelope of the same
bytes, which is how both keys sign during a rotation. After every publication
the workflow signs `manifest.json` into `manifest.signed.json` and every changed
`leaders.json` into `leaders.signed.json`, while the kernels build signs each
descriptor. The manifest and each leaderboard carry an increasing `sequence` and
an `expires` time, so the manifest is signed again before it expires even when
nothing has changed.

Keys are replaced and withdrawn in an order that never asks a client to trust a
key it does not know. A client release first trusts the new key, both keys then
sign every file for a period, and finally the old key's identifier is added to
the revocations of `trust.json`. Key identifiers are never reused, revoked
libraries leave the API together with their measurements, and a rotation is
tested before a trusted key is removed.

## Checking and deploying

A publication is deployed only after its checks pass, and the deployment never
lets a client see parts of two publications.

A publication is checked in every link and digest of the new tree and in the
paths that clients follow. The checks cover references, retired identifiers,
census digests, the contents of the snapshot, signatures, and the joins of
measurements, and they exercise the quaternion lookups from an object to a bound
and from a map to a supported kernel. They also test unavailable CPU features, a
wrong ABI, missing or undefined errors, unmet tolerances, stale indexes,
corrupted downloads, and the reuse of a cached library offline. Finally, they
confirm that a measurement-only update changes the selection without a new
library and that a metadata-only update reuses the native inventory.

A publication is deployed as one complete static tree. The contents of the
resolved output directory are copied to `/v1/` on the host, whose headers are
configured as the specification requires. The snapshot, its digest, the change
log, and the manifest all come from the same inputs. The tree is deployed
together, or with the manifest last on hosts that support ordered writes, and a
failed check leaves the previous publication current. The build itself never
deploys files or publishes a library.

Change logs are kept for 90 days and each snapshot for one day after it is
replaced, while libraries live outside the deployment, among the release assets
of the kernels repository. An expired snapshot neither retires a kernel nor
invalidates a cached library.

## Changing the generator

The wire format of v1 stays fixed while the database and the generator change
underneath it.

The format comes from frozen copies of the database schemas, translated by the
generator. The schemas in `schemas/` were copied under the MIT license from
database commit `b5365ea643606da1aa700795d75561ffc129751e`, and
`generator/schemas.py` adds the API metadata and the generated document schemas,
assigns public schema identifiers, and validates every response before
publication. When a database schema changes, the translation changes with it
while the v1 names stay the same, and after the first public release an additive
change advances the minor version while an incompatible one needs the new base
path `/v2/`.

A change to the generator keeps the files consistent with one another. One
instance key function serves the result summaries, the intervals, the native
candidates, and the measurements, and the map summaries and `bounds.json` are
built from the same results, keeping their revisions, domains, hypotheses,
constraints, and asymptotic regimes. Shared verification records list only
published targets, circuits are joined to their algorithms and maps and
implementations to their circuits, and external implementations are included
even when they have no downloadable code.
