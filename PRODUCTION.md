# Serving Open TANUKI v1

## Required deployment model

Keep v1 entirely static, free and hosted on GitHub Pages. This requirement
applies both to the public API and to future changes to its publisher. No
persistent server, self-hosted runner, daemon, paid storage service or
request-time backend may be required.

* Serve the API metadata on Pages. Clients fetch signed binary descriptors
  and download immutable libraries for local execution. GitHub Releases
  can host binary assets separately to keep the Pages site small.
* Run publication on temporary standard GitHub Actions runners. Build and
  test only new binaries. Normal additions must perform zero revalidation
  of existing catalogue entries, even after a runner is discarded.
* Preserve authenticated publication checkpoints between jobs. Keep sensitive
  state and signing keys private. An evictable cache alone is insufficient.
  Stop if the checkpoint is unavailable. Never fall back to a full audit.
* Check the [Pages limits](https://docs.github.com/en/pages/getting-started-with-github-pages/github-pages-limits)
  before deploying. A full Pages artifact upload must not force a full
  catalogue validation or a rebuild of previously published binaries.

## Implementation status

The generator produces static files. The existing workflows test generation,
signing and incremental builds in temporary directories. They do not deploy
Pages, publish release assets or persist protected checkpoints across runs.
The GitHub Pages publication workflow remains to be implemented.

## Earlier single-host prototype

The following instructions document the earlier prototype for reference
only. Do not provision this setup for Open TANUKI production.

The production command publishes a static tree at `https://api.opentanuki.com/v1/`.
A systemd timer checks the three source repositories one minute after the
preceding run finishes. Only the publisher needs persistent storage and Python.
The website can stay on GitHub Pages. This setup needs no GitHub write token,
PyPI token or cloud storage account.

### Prototype installation

Use a dedicated Linux host with glibc on x86-64 or aarch64, Python 3.12 with
venv, a C compiler, CMake, Make, binutils, Git, systemd and Caddy. Choose the
architecture that should receive binaries. The publisher compiles and runs
trusted code from the pinned database and kernels repositories under its own
account. Restrict changes to those branches to trusted maintainers. Keep the
host and the private state out of pull request jobs. Only `web/v1` is public.

On a new host with the prerequisites installed, run the following commands.
The first run creates an owner-only Ed25519 private key outside Git, writes its
public trust policy, initializes the validation and publication checkpoints,
publishes the catalogue, then attempts the first quaternion implementation.
This initial validation can be substantial.

```sh
sudo useradd --system --home-dir /srv/opentanuki --create-home --shell /usr/sbin/nologin opentanuki
sudo chmod 755 /srv/opentanuki
sudo -u opentanuki git clone https://github.com/opentanuki/api.git /srv/opentanuki/api
cd /srv/opentanuki/api
sudo -u opentanuki sh deploy/prepare.sh
sudo install -m 644 deploy/opentanuki-api.service deploy/opentanuki-api.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now opentanuki-api.timer
```

The publisher reads the signing key from `/srv/opentanuki/private/publisher.pem`.
Protect and back up the private directory and web tree together between runs,
preserving symlinks and hard links. Never paste the PEM into a ticket or chat.
Copy only the public entry `ot-v1-a` from `private/trust.json` to the client
keyring with the roles `artifacts`, `manifest` and `leaderboards` before
releasing the Python client. Keep a backup of the sequence and revocations
even if the service moves. Do not initialize another publisher for this origin.

Point the DNS record for `api.opentanuki.com` at the host and allow inbound
HTTP and HTTPS. Include the site block from [deploy/Caddyfile](deploy/Caddyfile)
in the server's Caddy configuration, validate it and reload Caddy. The block
only exposes paths under `/v1/`. Test both the response headers and the
signature before advertising the endpoint.

```sh
sudo caddy validate --config /etc/caddy/Caddyfile
sudo systemctl reload caddy
curl -fsSI https://api.opentanuki.com/v1/manifest.json
curl -fsS https://api.opentanuki.com/v1/manifest.signed.json -o /tmp/ot-manifest.signed.json
sudo -u opentanuki /srv/opentanuki/venv/bin/python -m signing.keys verify \
  --trust /srv/opentanuki/private/trust.json --role manifest /tmp/ot-manifest.signed.json
sudo journalctl -u opentanuki-api.service -n 40
```

### What each prototype update does

* Fetch and fast-forward the trusted database, proof graphs and kernels
  checkouts. The API code itself is upgraded separately. A second publisher
  waits for the lock. An idle run checks the source heads and private file
  identities without loading the catalogue.
* Publish new catalogue records first using `--append-only`. Reuse the two
  SQLite checkpoints, published outputs and the spare tree. Existing records
  do not go through validation again. Published proof decisions carry over.
  A new verification can make its target and previously withheld dependents
  eligible without reopening other claims. Changed navigation, bounds and indexes
  get their own incremental checks. Publication still computes aggregate
  indexes and writes a new snapshot from reusable compressed segments.
* Discover new implementation manifests by Git diff. New arrivals go ahead
  of the initial backlog. Each timer run tries four implementations by
  default. Set `--limit` in the service to change that budget, or use zero
  for metadata only. The queue and completed build receipts survive restarts.
* Build each new ABI 3 row-major real implementation from the exact commit
  named in its kernel records. One shared library holds the tested backends
  for the host. The builder checks actual symbols, registry IDs, scalar
  fallback and the stability suite at 512 samples per generated family.
  A metadata-only update never compiles the kernel. The initial host
  publishes float32 and float64. Other ABIs and data types remain in
  `queue.json` under `unsupported` for a separate builder.
* Bind the report to the digest of the tested library. The signed descriptor
  authorizes `binaries/{sha256}.so`. The release check is available as
  `checks/{sha256}.json` using its own digest. The relative L2 ranking uses
  nonzero exact outputs. Zero outputs remain in the report. Only explicitly
  dedicated CPU timings compete for fastest. Existing website results cannot
  be relabeled as measurements of these binaries.
* Verify new descriptors, bytes and measurements, then sign the exact
  manifest and changed leaderboard bytes before switching the symlink.
  Signed documents expire after 30 days. The publisher renews them after
  21 days even without source changes. Renewal reuses the previous rankings.
  Keep the timer running and monitor failures and the manifest expiry.

### Prototype maintenance

Run manual commands from `/srv/opentanuki/api` as the publisher account with
the virtual environment on PATH. Stop the timer during maintenance. For example,
use the following command to retry failed builds after fixing the cause.

```sh
export PATH=/srv/opentanuki/venv/bin:$PATH
python -m production update --state /srv/opentanuki/private \
  --output /srv/opentanuki/web/v1 --key-id ot-v1-a --retry-failed
```

A failed check withholds that build. Inspect `private/queue.json` and the
service log. Review the source revision in the database if an old pin predates
a kernel fix. The publisher never silently rebuilds an old ID from a different
revision. Give a new implementation a new ID. For a replacement or revocation,
review the inventory and trust policy first, revoke obsolete digests, and
reconcile the corresponding completed queue entries. A failed batch remains
in the private inventory for retry until the error is corrected.

For externally measured, already catalogued benchmarks, append the file and
digest to the trusted inventory's `reports` list as described in
[BUILDING.md](BUILDING.md). The next update verifies only the appended reports.
Supply optional reviewed attestation receipts as `private/attestations.json`.

An edit, removal, incompatible checkpoint or changed validation rule stops
automatic append publication. Restore missing checkpoints from the same backup
as the live tree. For intentional migrations or revocations only, review the
change and replace `update` with `audit` in the command above, omitting
`--retry-failed`. This explicit operation revalidates the catalogue. A normal
update never falls back to it. A crash between switching the tree and committing
the checkpoint also requires reconciliation before continuing.
