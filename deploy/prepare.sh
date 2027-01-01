#!/bin/sh
# Run as the unprivileged publisher on a new persistent host.
set -eu
cd /srv/opentanuki
test "$(id -un)" = opentanuki
test -f api/production/__main__.py
test ! -e web/v1 && test ! -L web/v1 || { echo 'Existing site. Use production update.' >&2; exit 1; }
umask 022
mkdir -p web
install -d -m 700 private
python3 -m venv venv
export PATH="$PWD/venv/bin:$PATH"
python -m pip install -r api/requirements.txt 'numpy>=2,<3'
test -d database/.git || git clone --filter=blob:none --branch main --single-branch https://github.com/opentanuki/database.git
test -d kernels/.git || git clone --filter=blob:none --branch main --single-branch https://github.com/opentanuki/kernels.git
if ! test -d proof-graphs/.git; then
    git clone --filter=blob:none --no-checkout --branch main --single-branch https://github.com/opentanuki/proof-graphs.git
    git -C proof-graphs sparse-checkout set --no-cone '/graphs/*/manifest.json'
    git -C proof-graphs checkout main
fi
cd api
if ! test -e ../private/publisher.pem; then
    test ! -e ../private/trust.json
    python -m signing.keys generate --id ot-v1-a --roles manifest,leaderboards,artifacts --private ../private/publisher.pem
fi
python - <<'PY'
from pathlib import Path
from generator.common import encode
from signing.keys import load_private, public_base64

key = public_base64(load_private("../private/publisher.pem"))
trust = Path("../private/trust.json")
if not trust.exists():
    with trust.open("xb") as f:
        f.write(encode(dict(keys={"ot-v1-a": key}, revocations=dict(keys=[], artifacts=[]))))
print("Client public key ot-v1-a", key)
PY
python -m production bootstrap --state /srv/opentanuki/private --output /srv/opentanuki/web/v1 --key-id ot-v1-a --limit 1
