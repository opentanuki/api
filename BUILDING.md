# Building an API release

This document gives the rules by which a build turns accepted changes in the
source repositories into a release, for the maintainers who run it, while
[SPECIFICATION.md](SPECIFICATION.md) describes the files that result. The rules
protect the specification's promises to clients: every published claim is
checked in Lean, every published identifier keeps resolving, and every release
lists what it changed.

## Inputs

A build runs after every accepted change. It reads the database, the proof
graphs, and the API repository at pinned commits, which the manifest records,
and every file of the release comes from one selection of records at those
commits. Accepted records carry final identifiers, which the database assigns on
acceptance, so that contributions prepared at the same time cannot collide.

## Selecting records

A result is published only when it is active, established, and accepted, and a
passing Lean check covers the whole claim. That check is the result's target in
a verification record, with its outcome at the pinned Lean revision and a
reviewed explanation of how the formal statement establishes the claim; a
citation, or a passing check of another target, is not enough. Since a
verification pins the revision at which it ran, its outcome stays valid, and
only new or changed results need new checks.

A property assertion is published only when its `proof` identifies a checked
Lean statement that establishes the stated value under the recorded hypotheses:
a proof-graph node built from the pinned proof-graph revision, or a theorem of
an external formalization at the revision that its reference names, such as
`CFSG.Milestones.cat_converse`. Records that make no claim need no proof, so
definitions, descriptions, census files, and benchmark measurements are
published as they are.

## Retiring records and computing revisions

A build compares its selection with the previous release. A published record
that is no longer selected becomes a retired record, with its status taken from
the database: `merged` or `deprecated` from its `lifecycle`, with the reason and
`replaced_by`, or `withdrawn` or `disputed` from the review status of a result.
The database retires published records and never deletes them, so a published
record that disappears for any other reason stops the build.

The same comparison gives the revisions. A record whose published content
changed, including a newly retired one, receives the next revision and the new
release as `_meta.changed`, and the changelog of the release lists every
identifier added, changed, or retired.

## Checking and deploying

Indexes, summaries, generated fields, the changelog, and the snapshot are built
from the selected records only, and shared verification records keep only
published targets. Before deployment the build checks that every link and proof
reference resolves, that every census table matches its digest, and that no
published identifier has disappeared, and a failed check leaves the previous
release current.

Deployment uploads every other file before the manifest, so that a release
becomes current only when it is complete. Current files and the manifest are
served with an entity tag and a cache lifetime of at most five minutes, whereas
changelogs and snapshots never change and are served as immutable. Changelogs
are kept for 90 days and each snapshot for one day after it is replaced. Nothing
older is kept, since the records of any release can be rebuilt from the commits
that its manifest records.
