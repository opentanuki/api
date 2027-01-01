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
from publication.build import checkout
from publication.github import snapshot, STATE
from publication.queue import git, worker, plan
from publication.publisher import REPOS, publish, identity
from publication.state import pages, seal
import platform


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


def exercise(tmp, trust, site):
    # Redirect only the transport. The production client verifies the real
    # manifest, leaderboard, descriptor and bytes using an ephemeral test key.
    _keys.KEYS = trust["keys"]
    def server(root):
        return ThreadingHTTPServer(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=root))
    pages_origin = tmp / "pages-origin"
    pages_origin.mkdir(exist_ok=True)
    (pages_origin / "api").symlink_to(site, target_is_directory=True)
    with server(pages_origin) as srv, server(tmp / "releases") as releases:
        Thread(target=releases.serve_forever, daemon=True).start()
        class Client(ot.Client):
            def _connect(self, scheme, host, port):
                require(scheme == "https" and host in ("opentanuki.github.io", "github.com"), "Unexpected request")
                if host == "github.com":
                    return HTTPConnection(*releases.server_address)
                return HTTPConnection(*srv.server_address)

        Thread(target=srv.serve_forever, daemon=True).start()
        try:
            client = Client("https://opentanuki.github.io/api/v1", cache_dir=tmp / "cache", state_dir=tmp / "state")
            for dtype in (np.float64, np.float32):
                f = ot.algorithm.get(map=MAP, client=client, dtype=dtype)
                _, i, j, k = np.eye(4, dtype=dtype)
                np.testing.assert_array_equal(f(i, j), k)
                np.testing.assert_array_equal(f(j, i), -k)
        finally:
            (pages_origin / "api").unlink()
            srv.shutdown()
            releases.shutdown()


def rehearsal(root, tmp, full=False):
    """Two disposable workspaces. Only a sealed checkpoint and release assets survive."""
    target = platform.machine()
    pem = tmp / "temporary.pem"
    key = Ed25519PrivateKey.generate()
    pem.write_bytes(key.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()))
    pem.chmod(0o600)
    signer, trust = identity(pem)
    prior = sealed = None
    cursor = {}
    for run in (1, 2):
        heads = {name: git(root / name, "rev-parse", "HEAD") for name in REPOS}
        selected = plan(root / "kernels", heads, cursor, 1, targets=[target])
        builds = tmp / f"builds-{run}"
        if selected["todo"][target]:
            worker(root, selected, builds / target)
        work = tmp / f"runner-{run}"
        cursor = publish(root, work, selected, builds, pem, prior, sealed)
        require(not cursor["failed"][target], "Kernel failed")
        dest = tmp / "releases/opentanuki/api/releases/download" / selected["tag"]
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(work / "assets", dest)
        archives = dest.parent / STATE
        archives.mkdir(exist_ok=True)
        shutil.move(snapshot(work, cursor), archives)
        public = tmp / f"site-{run}"
        pages(work, public)
        sealed = tmp / f"state-{run}.bin"
        prior = seal(work, sealed, signer, cursor)
        shutil.rmtree(work)
        shutil.rmtree(builds, ignore_errors=True)
        exercise(tmp, trust, public)
        out = public / "v1"
        require(len(list((out / "artifacts").glob("*.json"))) == (run if full else 1),
                "Unexpected binary count")
        paths = ("maps/M000001/leaders.signed.json", "maps/M000001/kernels.json")
        if run == 1:
            original = [(out / p).read_bytes() for p in paths]
            shutil.rmtree(public)
            if not full:
                add_result(root)
        elif not full:
            require((out / "results/R000002.json").exists(), "Missing new result")
            require(original == [(out / p).read_bytes() for p in paths], "Changed unrelated records")
        else:
            subprocess.run([sys.executable, "-m", "unittest", "-v", "tests.test_site.Catalogue"],
                           env=dict(os.environ, TANUKI_V1=str(out)), check=True)


def add_result(tmp):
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


if __name__ == "__main__":
    with TemporaryDirectory() as directory:
        tmp = Path(directory)
        if "--catalogue" in sys.argv:
            rehearsal(ROOT, tmp, True)
        else:
            prepare(tmp)
            rehearsal(tmp, tmp)
