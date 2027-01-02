# Static v1 publication

Open TANUKI v1 is a free, static GitHub Pages API. All computation happens
in temporary standard GitHub Actions jobs or in the client. Keep this design.
A persistent machine, self-hosted runner, paid storage provider and request-time
backend must never be prerequisites. Additions must never revalidate existing
catalogue records or recompile previously published implementations.

## Activate once

The [Pages source](https://github.com/opentanuki/api/settings/pages) must be
GitHub Actions. Keep the API and the three source repositories public. Limit
writes to their default branches to trusted maintainers. The signing job
imports the database's Python validation code. Only the read-only native
workers execute compiled libraries. Keep the rolling checkpoint release mutable.

From a fresh checkout of this repository on a trusted computer with Git,
OpenSSL supporting Ed25519 and the authenticated GitHub CLI, run

```sh
sh publication/activate.sh
```

[Read the script](publication/activate.sh) before running it. It checks for
existing publication state, generates the owner-only signing key outside Git,
sets the Actions secret `OT_V1_SIGNING_KEY` from standard input and dispatches
`bootstrap` with one implementation per platform. It prints the public key.
Back up the private file in `~/.config/opentanuki/ot-v1-a.pem` (or under
`XDG_CONFIG_HOME`). Never paste it into chat, a workflow input or Git.
No personal access token belongs in the workflow.

Follow [Publish static v1 API](https://github.com/opentanuki/api/actions/workflows/pages.yml).
After the first deployment, verify the signed manifest from the repository root
with the API's Python requirements installed.

```sh
key="${XDG_CONFIG_HOME:-$HOME/.config}/opentanuki/ot-v1-a.pem"
tmp=$(mktemp -d)
python -c 'from publication.publisher import identity
from generator.common import encode
from pathlib import Path
import sys
Path(sys.argv[2]).write_bytes(encode(identity(Path(sys.argv[1]))[1]))' "$key" "$tmp/trust.json"
curl -fsS https://opentanuki.github.io/api/v1/manifest.signed.json -o "$tmp/manifest.json"
python -m signing.keys verify --trust "$tmp/trust.json" --role manifest "$tmp/manifest.json"
```

Before releasing Python, pin the locally generated **public** key as
`ot-v1-a` in `python/src/opentanuki/_keys.py` with the roles `manifest`,
`leaderboards` and `artifacts`. Update the development-only empty-key tests
in that repository at the same time. A key obtained from the API alone
cannot authorize code. Until the custom domain is connected, use
`ot.Client("https://opentanuki.github.io/api/v1")` with a trusted client build.

## Routine updates

The [workflow](.github/workflows/pages.yml) checks source revisions twice an
hour and runs on relevant changes to this repository. A manual `update` checks
immediately. A scheduled run can start late. Watch workflow failures and
manifest expiry. A new catalogue entry needs no tag or client release.

| Mode | Effect |
| --- | --- |
| `bootstrap` | Initialize once from an empty publication. This is the only production full validation. |
| `update` | Restore the authenticated checkpoint and require append-only validation. A limit of zero publishes metadata without draining the build queue. |
| `retry` | Return withheld jobs to their platform queues. Successful jobs stay complete. |
| `rehearse` | Run an isolated first installation with a disposable key, without deploying or writing Releases. |

Idle runs read the cursor and repository heads. New registry paths go ahead
of the initial backlog. Each scheduled update takes up to 64 implementations
per architecture (Linux x86-64 and Linux ARM64) at minutes 24 and 54 of each
hour. Manual updates accept a limit from 0 to 64 per architecture, defaulting
to 64. The two queues advance independently from the signed checkpoint.

While a queue still has work, each confirmed publication with a positive
limit starts one [fallback timer](.github/workflows/backfill.yml). A temporary
Actions runner waits outside the publication lock until two minutes after
the next scheduled start. A separate job requests an ordinary `update` on
`main` using the repository token. Only the dispatch jobs need Actions write
access. Neither checks out source code or receives the signing key.

The publisher serializes both triggers. Before checking source revisions it
skips a fallback whose checkpoint has been superseded, has no live marker,
or has no remaining work. A scheduled run and a fallback share a half-hour
window recorded in the signed checkpoint, so only one can publish in that
window. The timer stops when the queues drain. Manual updates with the
`after` field blank can still run immediately. If the chain stops after a
failure, inspect the failed run and use `update` to resume from the checkpoint.

The planner verifies the release cursor against `PUBLIC_KEY` in
`publication/github.py` before using its source revisions. Keep that public
key aligned with the signing identity during rotation. If the database has
changed during backfill, the planner checks the changed paths for validator
changes and edits to existing YAML records. When detected, the publisher
warns and drains already queued binaries against the signed source revisions.
The newer source heads stay pending until the incompatible changes are
resolved. The cursor remembers that database revision to avoid repeating the
comparison. Pure additions still go through the normal append path. The
generator enforces append-only checks even if the comparison misses an edit.

The reviewed database transition from `b96e051` to `c901494` is handled once
by `generator/logstar.py`. It matches the signed checkpoint, Git parent, exact
inventory delta and both parser versions before checking seven new results,
eight edited citations, five map assessments and one formalization reference.
The new operator was invalid in old formulas, so their cached bounds remain
valid. The normal publication verifies all seven result files and their index,
map and bounds entries before uploading. Both binary queues advance as usual.
All other edits retain the usual deferral and append-only guards.

The builder supports ABI 3 row-major float32 and float64 kernels with scalar
fallback and the SIMD backends tested on that runner. The source revision
comes from the database. The builder withholds inconsistent registrations,
unavailable references and failed numerical tests. Check each workflow's
warnings for entries that need correction. The API never relabels a mismatched
implementation.

For four-node polynomial interpolation (`I006475` at `66a4ae8`), the publisher
compiles the original sources and then uses two Python reference files from
[`ba919bb`](https://github.com/opentanuki/kernels/commit/ba919bb951034c0880ad7d131c44822408cbb354).
The reference uses float64 intermediates for float32 inputs so cancellation
does not erase the denominator in the regression case. The stability report
records the revision and paths in `reference_override`. The binary descriptor
keeps the database revision. This applies only to new builds and explicit
retries of that implementation.

Each successful batch has a unique `v1-native-…` prerelease. Its digest-named
libraries and stability reports remain there. One signed descriptor per
library binds its URL, digest, source revision and exported functions.
Only measurements bound to those exact bytes count. The automatically
generated accuracy rankings use relative L2 errors for nonzero reference
outputs. A fastest ranking still needs compatible dedicated timing data.

## Checkpoints and recovery

The `v1-publication-state` prerelease stores a signed queue cursor, the
authenticated encrypted checkpoint and recent public snapshots. The checkpoint
contains the two SQLite databases, the inventory and the current static files.
The encryption key is derived with HKDF from the Ed25519 seed and a random
salt. The signing key never enters that archive. The public cursor contains
only public source identifiers, queue paths and publication metadata.
GitHub Actions caches and short-lived artifacts are never the durable source
of truth.

The publisher first uploads and verifies the native assets, then the checkpoint,
then its signed cursor. Only a successful Pages deployment writes a live marker.
A missing marker triggers deployment of that same tree before further updates.
The latest two committed checkpoints remain for recovery. A missing or
corrupt checkpoint, incompatible validation policy, edit or removal stops
automatic publication. Restore matching backups or plan an explicit migration.
Never initialize over an existing publication or replace a missing key with a
new key under the same ID.

If the activation command stopped after installing the secret, check the
Releases and Actions tabs first. With no state release and no active bootstrap,
dispatch `bootstrap` manually. If only the secret was lost, restore the
original key with `gh secret set OT_V1_SIGNING_KEY -R opentanuki/api < "$key"`
and dispatch `update`. Protect the key and back it up independently.

Pages receives a complete static artifact, even for a one-file change. The
generator reuses validated records, native receipts and unchanged snapshot
segments. The transport still copies files and loads checkpoint data. A
publication checks the [Pages size limit](https://docs.github.com/en/pages/getting-started-with-github-pages/github-pages-limits)
before uploading. The API tree excludes native binaries, private state and
stability reports. Older compressed snapshots are available through their
signed archive URLs on Releases for at least one day after replacement.
