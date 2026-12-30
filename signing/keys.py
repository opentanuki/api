"""Generate Ed25519 signing keys, sign files into signature envelopes, and verify envelopes.

A key has a permanent ID, which is never reused, and the roles it may sign: manifest, leaderboards, and artifacts.
The private key is written to a file outside every Git working tree, readable by its owner alone, and optionally
encrypted with a passphrase taken from an environment variable. The public half is printed both as the entry for
the Python client's trusted keys (opentanuki/_keys.py) and as the entry for the builder's trust.json.

An envelope holds the exact bytes of a file as the standard padded Base64 `payload`, with one Ed25519 signature over
those bytes: `key_id` and `signature` for a single signer, or a `signatures` array of {key_id, signature} during a
key rotation, when the same payload is signed by the old and the new key.

    python -m signing.keys generate --id ot-2026-a --roles manifest,leaderboards,artifacts --private ~/keys/ot-2026-a.pem
    python -m signing.keys sign --private ~/keys/ot-2026-a.pem --id ot-2026-a manifest.json manifest.signed.json
    python -m signing.keys sign --private ~/keys/ot-2027-a.pem --id ot-2027-a --add manifest.json manifest.signed.json
    python -m signing.keys verify --trust trust.json --role manifest manifest.signed.json
"""

import argparse
from base64 import b64decode, b64encode
import json
import os
from pathlib import Path
import re
import sys

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

ROLES = ("manifest", "leaderboards", "artifacts")
# the client accepts the same pattern
KEY_ID = re.compile("[A-Za-z0-9][A-Za-z0-9._-]{0,63}")


def fail(message):
    raise SystemExit(f"keys: {message}")


def inside_work_tree(path):
    """Whether a path lies in a Git working tree, where a private key could be committed by mistake. Any parent
    folder holding a .git entry counts, without asking git, which declines to answer for repositories owned by
    another user."""
    def repository(folder):
        git = folder / ".git"
        # a repository's .git folder holds HEAD; a linked worktree's .git is a file pointing to its repository
        return git.is_file() or (git / "HEAD").is_file()
    return any(repository(folder) for folder in Path(path).expanduser().resolve().parents)


def passphrase(variable):
    if not variable:
        return None
    value = os.environ.get(variable)
    if not value:
        fail(f"the environment variable {variable} holds no passphrase")
    return value.encode()


def load_private(path, variable=None):
    data = Path(path).read_bytes()
    try:
        key = serialization.load_pem_private_key(data, password=passphrase(variable))
    except (TypeError, ValueError) as error:
        fail(f"cannot read the private key {path}: {error}")
    if not isinstance(key, Ed25519PrivateKey):
        fail(f"{path} is not an Ed25519 private key")
    return key


def public_base64(key):
    raw = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return b64encode(raw).decode("ascii")


def generate(args):
    if not KEY_ID.fullmatch(args.id):
        fail(f"invalid key ID {args.id!r}")
    roles = sorted(set(args.roles.split(",")))
    if not roles or not set(roles) <= set(ROLES):
        fail(f"roles must be among {', '.join(ROLES)}")
    path = Path(args.private).expanduser()
    if inside_work_tree(path):
        fail(f"{path} lies in a Git working tree; keep private keys outside every repository")
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    key = Ed25519PrivateKey.generate()
    secret = passphrase(args.passphrase_env)
    encryption = serialization.BestAvailableEncryption(secret) if secret else serialization.NoEncryption()
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, encryption)
    # created exclusively and readable by its owner alone, so an existing key is never overwritten
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "wb") as handle:
        handle.write(pem)
    public = public_base64(key)
    print(f"Wrote the private key {args.id} to {path}" + (" (encrypted)" if secret else " (not encrypted)"))
    print("\nEntry for opentanuki/_keys.py:")
    print(f'    "{args.id}": {{"public_key": "{public}", "roles": {json.dumps(roles)}}},')
    print("\nEntry for the keys of trust.json:")
    print(f'    "{args.id}": "{public}"')


def envelope_signatures(envelope):
    if "signatures" in envelope:
        return [(s["key_id"], s["signature"]) for s in envelope["signatures"]]
    return [(envelope["key_id"], envelope["signature"])]


def sign(args):
    if not KEY_ID.fullmatch(args.id):
        fail(f"invalid key ID {args.id!r}")
    key = load_private(Path(args.private).expanduser(), args.passphrase_env)
    payload = Path(args.input).read_bytes()
    signature = b64encode(key.sign(payload)).decode("ascii")
    encoded = b64encode(payload).decode("ascii")
    output = Path(args.output)
    if args.add:
        envelope = json.loads(output.read_text(encoding="utf-8"))
        if envelope["payload"] != encoded:
            fail(f"{output} signs other bytes than {args.input}")
        signatures = [(k, s) for k, s in envelope_signatures(envelope) if k != args.id] + [(args.id, signature)]
        if len(signatures) > 8:
            fail("an envelope holds at most eight signatures")
        envelope = {"payload": encoded, "signatures": [{"key_id": k, "signature": s} for k, s in signatures]}
    else:
        envelope = {"key_id": args.id, "payload": encoded, "signature": signature}
    partial = output.with_name(f".{output.name}.tmp")
    partial.write_text(json.dumps(envelope, separators=(",", ":")) + "\n", encoding="utf-8")
    partial.replace(output)


def verify(args):
    trust = json.loads(Path(args.trust).read_text(encoding="utf-8"))
    revoked = set(trust.get("revocations", {}).get("keys", []))
    envelope = json.loads(Path(args.envelope).read_text(encoding="utf-8"))
    payload = b64decode(envelope["payload"], validate=True)
    for kid, signature in envelope_signatures(envelope):
        spec = trust["keys"].get(kid)
        if spec is None or kid in revoked:
            continue
        public, roles = (spec, ROLES) if isinstance(spec, str) else (spec["public_key"], spec["roles"])
        if args.role not in roles:
            continue
        try:
            Ed25519PublicKey.from_public_bytes(b64decode(public, validate=True)).verify(
                b64decode(signature, validate=True), payload)
        except (InvalidSignature, ValueError):
            continue
        print(f"Valid {args.role} signature by {kid} over {len(payload)} bytes")
        return
    fail(f"no valid {args.role} signature by a trusted, unrevoked key")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    g = commands.add_parser("generate", help="generate a key under a fresh ID")
    g.add_argument("--id", required=True)
    g.add_argument("--roles", default=",".join(ROLES), help="comma-separated roles, all three by default")
    g.add_argument("--private", required=True, help="path for the private key, outside every Git working tree")
    g.add_argument("--passphrase-env", help="environment variable holding a passphrase to encrypt the key with")
    g.set_defaults(run=generate)
    s = commands.add_parser("sign", help="sign a file into a signature envelope")
    s.add_argument("--private", required=True)
    s.add_argument("--id", required=True)
    s.add_argument("--passphrase-env")
    s.add_argument("--add", action="store_true", help="add this signature to an existing envelope of the same bytes")
    s.add_argument("input")
    s.add_argument("output")
    s.set_defaults(run=sign)
    v = commands.add_parser("verify", help="verify an envelope against trust.json")
    v.add_argument("--trust", required=True)
    v.add_argument("--role", required=True, choices=ROLES)
    v.add_argument("envelope")
    v.set_defaults(run=verify)
    args = parser.parse_args(argv)
    args.run(args)


if __name__ == "__main__":
    sys.exit(main())
