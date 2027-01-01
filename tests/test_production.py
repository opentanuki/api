"""Release boundaries, trust, interrupted publications and incremental work."""
from base64 import b64decode
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat

from generator.common import decode, digest, encode
from generator.incremental import check_response
from generator.leaders import stability
from generator.native import Native, params
from generator.schemas import Contract
from publication.build import prepare_reference
from publication.queue import enqueue, git
from signing.publication import Signer, public_base64

if __package__:
    from .helpers import publish_files
    from .test_leaders import implementation, measurement
else:
    from helpers import publish_files
    from test_leaders import implementation, measurement


class Production(unittest.TestCase):
    def test_reference_fix_is_scoped_to_one_build(self):
        pin = "66a4ae8f4f54b6f536fa1ff8fd333f875799a5a4"
        directory = "kernels/polynomial-interpolation-n4/direct"
        with patch("subprocess.run", side_effect=AssertionError("unexpected Git lookup")):
            self.assertIsNone(prepare_reference(self.root, self.root, pin, "kernels/other/direct"))
            self.assertIsNone(prepare_reference(self.root, self.root, "b" * 40, directory))

    def test_registry_literal_preserves_circuit_instance(self):
        fixed = dict(d=1, g={"literal": "x"}, n=2)
        live = {"A011534": {}, "C012432": {"parameters": fixed}}
        m = dict(algorithm="A011534", circuit="C012432", id="I006433",
                 parameters=dict(d=1, g="x", n=2))
        self.assertEqual(params(live, m), fixed)
        for field, value in (("g", "y"), ("g", {"literal": "x", "extra": 1}), ("d", True)):
            with self.assertRaisesRegex(ValueError, "Conflicting"):
                params(live, dict(m, parameters={**m["parameters"], field: value}))

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.out = self.root / "v1"
        self.key = Ed25519PrivateKey.generate()
        self.path = self.root / "test.pem"
        self.path.write_bytes(self.key.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()))
        self.path.chmod(0o600)
        self.policy = dict(keys=dict(test=public_base64(self.key)), revocations=dict(keys=[], artifacts=[]))
        self.signer = Signer("test", self.path, self.policy)
        self.inputs = dict(database_revision="a"*40, proof_graphs_revision="b"*40, api_revision="c"*40,
                           kernels_revision="d"*40, native_index="e"*64, signing_keys=["test"],
                           trust_revision="f"*64, attestations_revision="1"*64,
                           revocations=dict(keys=[], artifacts=[]))
        self.base = "maps/M000001/"
        self.rows = [measurement(1, 4, 1e-12)]
        self.files = {self.base + "kernels.json": dict(map="M000001", revision=1, selection_id="c"*64,
                                                      implementations=[implementation(1)]),
                      self.base + "performance.json": dict(map="M000001", measurements=self.rows)}

    def publish(self, n):
        return publish_files(self.out, Contract(), self.files, self.inputs, str(n),
                             datetime(2027, 1, 1, tzinfo=timezone.utc) + timedelta(days=n),
                             self.root / "state.db", leader_delta={}, signer=self.signer)

    def verify(self, name):
        raw = (self.out / (name + ".json")).read_bytes()
        env = decode((self.out / (name + ".signed.json")).read_bytes())
        self.assertEqual(b64decode(env["payload"]), raw)
        self.key.public_key().verify(b64decode(env["signature"]), raw)
        return decode(raw)

    def test_signed_switch_renewal_and_failure(self):
        self.publish(0)
        board = self.base + "leaders"
        self.assertEqual(self.verify("manifest")["sequence"], 1)
        entry, = self.verify(board)["stability"].values()
        self.assertEqual(entry["ranking"][0]["kernel"], "K000001")
        before = (self.out / (board + ".signed.json")).stat().st_ino
        with patch("signing.publication.stability", side_effect=AssertionError):
            self.publish(1)
            self.publish(2)
            self.assertEqual(self.verify("manifest")["sequence"], 3)
            self.assertEqual(self.verify(board)["sequence"], 1)
            self.assertEqual((self.out / (board + ".signed.json")).stat().st_ino, before)
            with patch.object(self.signer, "envelope", side_effect=RuntimeError("failed")):
                with self.assertRaises(RuntimeError):
                    self.publish(3)
            self.assertEqual(self.verify("manifest")["sequence"], 3)
            self.publish(22)
            self.assertEqual(self.verify(board)["sequence"], 4)

    def test_missing_or_revoked_signer(self):
        self.policy["revocations"]["keys"].append("test")
        with self.assertRaisesRegex(ValueError, "Inactive"):
            Signer("test", self.path, self.policy)
        self.path.chmod(0o644)
        with self.assertRaisesRegex(ValueError, "owner-only"):
            Signer("test", self.path, self.policy)

    def test_worst_observed_error_and_undefined(self):
        kernels = dict(implementations=[implementation(i) for i in (1, 2)])
        rows = [measurement(1, 4, 1e-12), measurement(1, 5, 1e-9), measurement(2, 2, 1e-10)]
        entry, = stability(kernels, rows).values()
        self.assertEqual([r["kernel"] for r in entry["ranking"]], ["K000002", "K000001"])
        rows[-1]["stability"]["undefined"] = 1
        entry, = stability(kernels, rows).values()
        self.assertEqual([r["kernel"] for r in entry["ranking"]], ["K000001"])

    def test_no_registry_read_for_old_builds(self):
        repo = self.root
        git(repo, "init", "-q")
        queue = dict(head=None, pending=[], unsupported={})
        for n in (1, 2):
            m = dict(id=f"I{n:06}", layout="row-major", abi_version=3, symbols={"float64": "f"})
            path = repo / f"kernels/map-{n}/test/implementation.yml"
            path.parent.mkdir(parents=True)
            path.write_bytes(encode(m))
            git(repo, "add", ".")
            git(repo, "-c", "user.name=Test", "-c", "user.email=test@example.org", "commit", "-qm", "add")
            head = git(repo, "rev-parse", "HEAD")
            enqueue(repo, queue, head)
            self.assertEqual(queue["pending"], [[m["id"], f"kernels/map-{n}/test"]])
            queue["pending"].clear()
            with patch("yaml.safe_load", side_effect=AssertionError):
                enqueue(repo, queue, head)

    def test_append_library_reuses_candidate(self):
        old = dict(implementation(1), circuit_revision=1)
        iid, kid = old["id"], old["kernels"][0]["id"]
        n = Native(manifests={iid: {"id": iid}})
        n.append_only = True
        n.prior = Mock()
        n.prior.get.side_effect = [dict(measurements=[]), dict(implementations=[old])]
        live = {kid: {"_meta": {}}, old["circuit"]: {"_meta": {"revision": 2}}}
        n.restore("M000001", live, {}, set())
        n.by_kernel[kid].append(dict(old["kernels"][0]["artifacts"][0], sha256="f"*64))
        mapping = {"id": "M000001", "_meta": {"implementations": [iid]}}
        with patch("generator.native.params", side_effect=AssertionError):
            rows, _ = n.for_map(mapping, live)
        self.assertEqual(rows[0]["circuit_revision"], 2)
        self.assertEqual(len(rows[0]["kernels"][0]["artifacts"]), 2)
        self.assertEqual(len(old["kernels"][0]["artifacts"]), 1)

    def test_existing_bounds_are_not_revalidated(self):
        old = dict(results=[dict(id="R000001")], intervals=[dict(domain="D000001")],
                   instances={"M000001": {}})
        new = dict(old, results=old["results"] + [dict(id="R000002")])
        with patch.object(Contract, "check") as validate:
            check_response(Contract(), "bounds", new, old)
        validate.assert_called_once_with("bounds", dict(instances={}, intervals=[], results=[dict(id="R000002")]))

    def test_tampered_binary(self):
        raw = b"test"
        sha = digest(raw)
        desc = dict(sha256=sha, size_bytes=len(raw), format="so", os="linux", architecture="x86_64",
                    source_revision="a"*40, abi_version=3,
                    url=f"https://github.com/opentanuki/api/releases/download/v1-native-{'a'*32}/{sha}.so",
                    exports=[dict(map="M000001", algorithm="A000001", implementation="I000001",
                                  circuit="C000001", kernel="K000001", dtype="float64", layout="row-major",
                                  requires=[], symbol="ot_test")])
        (self.root / "lib.so").write_bytes(b"oops")
        inventory = dict(artifacts=[dict(file="lib.so", envelope=self.signer.envelope(encode(desc)))])
        with self.assertRaisesRegex(ValueError, "Wrong artifact bytes"):
            Native(inventory=inventory, trust=self.policy, folder=self.root).attach({}, None, Contract())
