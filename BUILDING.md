# Building an API release

This document is for the maintainers who build and deploy the API. It states the
rules by which a build turns accepted changes in the source repositories into a
release, while [SPECIFICATION.md](SPECIFICATION.md) describes the files of a
release and how clients read them. The rules exist to keep the promises that the
specification makes to clients: that every published claim is checked in Lean,
that a published identifier resolves in every later release, and that every
release can be read later exactly as it was published.

## When a release is built

A build runs after every accepted change, so that the API follows the catalogue
closely even when changes arrive several times a day. Each build starts from
three repositories pinned to full Git commits, the database, the proof graphs,
and the API repository itself, whose identifiers the manifest records as
`database_revision`, `proof_graphs_revision`, and `api_revision`, and every file
of the release comes from the same selection of records at these commits. The
records of an accepted change carry their final identifiers, which the database
assigns when it accepts the change, so that contributions prepared at the same
time cannot claim the same identifier.

## Selecting records

Selection decides which records a release publishes, and it comes before
everything else. A complexity result is published only when it is active,
established, and accepted, and a passing Lean check covers the whole claim. That
check is the result's target in a verification record, with its outcome at the
pinned revision of the Lean repository, together with a reviewed explanation of
how the formal statement establishes the claim; a citation is not enough, and
neither is a passing check of another target. Because a verification pins the
revision at which it ran, its outcome stays valid in every later build, and new
checks are needed only for results that are new or have changed.

Property assertions are selected on the same principle. An assertion is
published only when its `proof` field identifies a checked Lean statement that
establishes the stated value under the recorded hypotheses, which is either a
node of a proof graph built from the pinned revision of the proof-graph
repository or a theorem of an external Lean formalization at the revision that
its reference names, such as `CFSG.Milestones.cat_converse` in the formalization
of the classification of finite simple groups.

Records that make no claim need no proof. Definitions and descriptive metadata
are published without verified results, census tables are published together
with their generators and certificate files, and benchmark measurements are
published as descriptions of experiments.

## Retiring records

A published identifier must resolve in every later release, so a build never
drops one. It compares its selection with the index of the previous release, and
a record that was published before but is no longer selected becomes a retired
record rather than a missing file. The status of the retired record comes from
the database: `merged` or `deprecated` from the record's `lifecycle`, with the
reason and `replaced_by` recorded there, and `withdrawn` or `disputed` from the
review status of a result that no longer qualifies. Since the database retires
published records through `lifecycle` and never deletes them, a published record
that leaves the selection for any other reason, such as a deleted file, is an
error that stops the build.

## Revisions and changelogs

A build computes revisions by comparing the published content of each record
with its content in the previous release. A record whose content changed,
including one that was just retired, receives the next revision and the new
release as `_meta.changed`, while every other record keeps both. This comparison
is meaningful only because generated fields follow the fixed conventions of the
specification, under which an unchanged record produces identical content. The
changelog of the release then lists the identifiers that it added, changed, and
retired, with their new revisions, and `changes.json` is rewritten to list the
releases of the last 90 days.

## Building, checking, and deploying

The indexes, the result summaries, the other generated fields, the changelog,
and the snapshot are built only after selection and only from the selected
records, and a verification record shared by several results keeps only the
targets of published results and their outcomes. Before deployment the build
checks that every record link and proof reference resolves within the release,
that every census table matches the SHA-256 digest in its family record, and
that no published identifier has disappeared.

Deployment uploads the record files, the snapshot, and the changelog first and
the manifest last, so that a release becomes current only when all of its files
are in place, and a failed build or a failed check leaves the previous release
current. Current files and the manifest are served with an entity tag and a
cache lifetime of at most five minutes, while snapshots and changelogs, which
never change, are served as immutable. The snapshot of every release is kept for
at least 90 days, and the snapshot of the last release of each UTC day, together
with every changelog, is kept permanently.
