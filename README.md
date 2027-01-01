# Open TANUKI API

This repository builds the API of Open TANUKI, an open database for algebraic
complexity theory and arithmetic algorithms. The API publishes every record of
the [Open TANUKI database](https://github.com/opentanuki/database) as static
JSON files under `https://api.opentanuki.com/v1/` for programs that look up
objects, maps, and Lean-verified bounds or that need compiled code for a
calculation.

Every file is read with a plain HTTP `GET`, so any static host can serve the API
and any HTTP client can read it, with no query language and no server code.
Indexes find records by name, generated fields link each record to the rest of
Open TANUKI, and change logs let a client follow updates without downloading
everything again. The [website](https://opentanuki.com/) and the [Python
package](https://github.com/opentanuki/opentanuki) read the same files as any
other client.

The API keeps mathematics and native code apart. A client that only reads
results relies on published proofs, while a client that runs a kernel also
trusts a signed library, which it verifies before loading.

The canonical source repository is
[github.com/opentanuki/api](https://github.com/opentanuki/api). The [Open TANUKI
repository](https://github.com/opentanuki/opentanuki) lists the other
repositories and holds the Python package, and the
[database](https://github.com/opentanuki/database) holds the records that the
API publishes.

## Static production API

The API must remain free and fully static on GitHub Pages. Temporary GitHub
Actions runners validate only additions and publish signed native libraries
to GitHub Releases. Zero existing catalogue records are revalidated on append.
See [activation and recovery](PRODUCTION.md) for the one-time setup.
Before the custom domain is attached, the Pages base URL is
`https://opentanuki.github.io/api/v1/`.

## Looking something up

Quaternion multiplication over the real numbers has tensor rank 8, and a client
finds this value and its proof by following identifiers from file to file:

```sh
API=https://opentanuki.github.io/api/v1
curl -s $API/index/objects.json | jq '.slugs.quaternions'                  # "O000004"
curl -s $API/objects/O000004.json | jq '._meta.operations.multiplication'  # The map M000001
curl -s $API/maps/M000001.json | jq '[._meta.results[].id]'                # Includes R000003
curl -s $API/results/R000003.json | jq '.value, .evidence'                 # 8, with its proof
```

The [specification](SPECIFICATION.md#two-lookups-from-start-to-finish) walks
through this lookup file by file, down to the verification that replays the Lean
proof. For native code, the Python package does all of this in one call and
verifies the library before it runs:

```python
import opentanuki as ot

multiply = ot.algorithm.get(map="quaternion-multiplication")
```

## Building the API locally

A build needs Python 3.11 or later on a POSIX host, with trusted sibling
checkouts of the database and the proof graphs and, for native code, of the
kernels. From the repository root, these commands build the API, test it, and
serve it at `http://127.0.0.1:8000/v1/`:

```sh
python -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python -m generator --kernels ../kernels
TANUKI_V1=public/v1 python -m unittest discover -v
python -m generator.serve --port 8000
```

Publication is incremental, so a build recomputes only the responses whose
sources changed, and `--full` audits every response instead.
[BUILDING.md](BUILDING.md) explains the options, the trusted inputs, which
records are published, signing, and deployment.

## Repository layout

- `generator/` builds the tree of files. `publish.py` creates the responses and
  recomputes only what changed, `native.py` joins the native builds with their
  reports, `leaders.py` and `leaderboard.py` publish leaderboards and new
  measurements, `storage.py` switches the public tree atomically, and `serve.py`
  previews it.
- `schemas/` holds the JSON schema of each kind of record that the API serves.
- `tests/` holds the test suite.
- [SPECIFICATION.md](SPECIFICATION.md) specifies the contract that clients rely
  on, and [BUILDING.md](BUILDING.md) explains how the files are produced.

## Licensing

The source is distributed under the [MIT license](LICENSE).

## Attribution

Open TANUKI is created and maintained by Algebraity (Harrison Lemley).
