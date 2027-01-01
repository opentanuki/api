"""Build a small signed API from real quaternion sources and run its published library."""
from functools import partial
from http.client import HTTPConnection
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from importlib.util import module_from_spec, spec_from_file_location
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat
import numpy as np
import opentanuki as ot
from opentanuki import _keys

from generator.common import decode, encode, require
from production.build import checkout
from production.__main__ import git
from signing.keys import public_base64

ROOT = Path(__file__).resolve().parents[2]
DB = ROOT / "database"
MAP = "quaternion-multiplication"
METHOD = "quaternion-multiplication-8-products"


def commit(root):
    git(root, "init", "-q")
    git(root, "add", ".")
    git(root, "-c", "user.name=Test", "-c", "user.email=test@example.org", "commit", "-qm", "fixture")
    return git(root, "rev-parse", "HEAD")


def prepare(tmp):
    sys.path.insert(0, str(DB))
    from tools.lint import load
    spec = spec_from_file_location("fixture", DB / "tests/test_lint.py")
    fixture = module_from_spec(spec)
    spec.loader.exec_module(fixture)
    f = fixture.CatalogueGraph()
    f.setUp()
    try:
        f.obj.pop("specialized_assessments")
        f.square.pop("complexity_assessment")
        terms = load(DB / "vocabulary/terms.yml")
        terms.pop("disjoint_conditions", None)
        f.data["vocabulary/terms.yml"] = terms
        f.data["software/example/software.yml"] = dict(id="S000001", name="Example", slug="example",
                                                       type="library", summary="Quaternion operations.")
        # Limit the local source repository to the one implementation being tested.
        repo = Path(os.environ.get("OT_TEST_KERNELS", ROOT / "kernels")).resolve()
        checkout(repo, git(repo, "rev-parse", "HEAD"), f"kernels/{MAP}/8-products", "M000001", tmp / "kernels")
        refs = tmp / "kernels/references"
        refs.mkdir(exist_ok=True)
        (refs / ".keep").touch()
        revision = commit(tmp / "kernels")
        circuit = f"circuits/{METHOD}/"
        for path in [circuit + "circuit.yml", circuit + METHOD + ".txt",
                     "algorithms/quaternion-multiplication-eight-products/algorithm.yml",
                     "references/P001974.yml", "models/MOD000003/v1.yml", "implementations/I000004.yml",
                     *(f"kernels/K{i:06}.yml" for i in range(16, 21))]:
            data = load(DB / path) if path.endswith(".yml") else (DB / path).read_text()
            if path.startswith("kernels/"):
                data["source"]["revision"] = revision
            if path.startswith("models/"):
                data.pop("references", None)
            if path.endswith("algorithm.yml"):
                data.pop("costs")
                data["evidence"] = [dict(role="proof", derivation="Expand the product.")]
            if path.endswith("circuit.yml"):
                data.pop("costs")
                data["evidence"] = fixture.formalization("C000004")
            f.data[path] = data
        dest = tmp / "database"
        for name in ("tools", "schemas"):
            shutil.copytree(DB / name, dest / name, ignore=shutil.ignore_patterns("__pycache__"))
        f.data[".gitignore"] = "__pycache__/\n"
        for path, data in f.data.items():
            target = dest / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(json.dumps(data) if isinstance(data, dict) else data)
        commit(dest)
    finally:
        f.doCleanups()
    graphs = tmp / "proof-graphs/graphs"
    graphs.mkdir(parents=True)
    (graphs / ".keep").touch()
    commit(graphs.parent)


def exercise(tmp, trust):
    # Redirect only the transport. The production client verifies the real
    # manifest, leaderboard, descriptor and bytes using an ephemeral test key.
    _keys.KEYS = trust["keys"]
    with ThreadingHTTPServer(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=tmp / "web")) as srv:
        class Client(ot.Client):
            def _connect(self, scheme, host, port):
                require(scheme == "https" and host == "api.opentanuki.com", "Unexpected request")
                return HTTPConnection(*srv.server_address)

        Thread(target=srv.serve_forever, daemon=True).start()
        try:
            client = Client(cache_dir=tmp / "cache", state_dir=tmp / "state")
            for dtype in (np.float64, np.float32):
                f = ot.algorithm.get(map=MAP, client=client, dtype=dtype)
                _, i, j, k = np.eye(4, dtype=dtype)
                np.testing.assert_array_equal(f(i, j), k)
                np.testing.assert_array_equal(f(j, i), -k)
        finally:
            srv.shutdown()


def smoke(tmp):
    prepare(tmp)
    key = Ed25519PrivateKey.generate()
    trust = dict(keys=dict(test=public_base64(key)), revocations=dict(keys=[], artifacts=[]))
    private = tmp / "private"
    private.mkdir(mode=0o700)
    pem = private / "publisher.pem"
    pem.write_bytes(key.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()))
    pem.chmod(0o600)
    (private / "trust.json").write_bytes(encode(trust))
    out = tmp / "web/v1"

    def publish(action):
        result = subprocess.run([sys.executable, "-m", "production", action, "--sources", tmp, "--state", private,
                                 "--output", out, "--key-id", "test"], text=True, stdout=subprocess.PIPE)
        print(result.stdout, flush=True)
        result.check_returncode()
        return result.stdout

    publish("bootstrap")
    exercise(tmp, trust)
    binary, = (out / "binaries").glob("*.so")
    paths = (binary, out / "maps/M000001/leaders.signed.json", out / "maps/M000001/kernels.json")
    original = [p.stat().st_ino for p in paths]
    db = tmp / "database"
    source = dict(reference="P000002", path="R000002.lean", declaration="Proof.R000002", revision="a"*40)
    for name in ("results/R000001.yml", "verifications/V000001.yml"):
        data = decode((db / name).read_text().replace("R000001", "R000002").replace("V000001", "V000002"))
        if name.startswith("results/"):
            data["evidence"] = [dict(role="formalization", citation=source)]
        else:
            data.update(method="proof-assistant", source=source, checker=dict(name="Lean", version="4.35.0"),
                        formalization={"statement": "theorem proof : True"},
                        runs=[dict(date="2026-12-25", origin="opentanuki", outcome="passed")])
        (db / name.replace("000001", "000002")).write_bytes(encode(data))
    commit(db)
    log = publish("update")
    require("Validated 2 records, reused " in log and "Published 0 binaries" in log, "Unexpected work")
    require((out / "results/R000002.json").exists(), "Missing new result")
    require(original == [p.stat().st_ino for p in paths], "Rewrote existing files")
    require("Already current" in publish("update"), "Expected idle publication")
    exercise(tmp, trust)


if __name__ == "__main__":
    with TemporaryDirectory() as directory:
        smoke(Path(directory))
