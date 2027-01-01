"""Exercise the pinned interpolation binary and its corrected reference through release signing."""
from pathlib import Path
import platform
from tempfile import TemporaryDirectory
import unittest

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat

from generator.checks import release_rows
from generator.common import decode, digest, encode
from generator.native import verify
from generator.schemas import Contract
from publication.publisher import identity
from publication.queue import collect, worker

ROOT = Path(__file__).resolve().parents[2]
SOURCE = "66a4ae8f4f54b6f536fa1ff8fd333f875799a5a4"
REFERENCE = "ba919bb951034c0880ad7d131c44822408cbb354"


class Interpolation(unittest.TestCase):
    def test_release(self):
        machine = platform.machine()
        iid = "I006475"
        batch = dict(todo={machine: [[iid, "kernels/polynomial-interpolation-n4/direct"]]},
                     failed={machine: []}, tag="v1-native-" + "a" * 32)
        with TemporaryDirectory() as tmp:
            work = Path(tmp)
            builds = work / "builds"
            worker(ROOT, batch, builds / machine)
            result = builds / machine / (iid + ".json")
            self.assertTrue(result.is_file(), "The interpolation build was withheld")
            key = work / "key.pem"
            key.write_bytes(Ed25519PrivateKey.generate().private_bytes(
                Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()))
            key.chmod(0o600)
            signer, trust = identity(key)
            item, = collect(ROOT, batch, builds, signer, work / "assets")
            descriptor = verify(item["envelope"], trust, Contract())
            self.assertEqual(descriptor["source_revision"], SOURCE)
            self.assertEqual(descriptor["sha256"], digest((work / item["file"]).read_bytes()))
            check = item["check"]
            raw = (work / check["file"]).read_bytes()
            self.assertEqual(digest(raw), check["sha256"])
            report = decode(raw)
            self.assertEqual(report["reference_override"]["revision"], REFERENCE)
            self.assertEqual(report["cases"], 7168)
            rows = list(release_rows(descriptor, report, check["file"]))
            self.assertEqual({row["dtype"] for row in rows}, {"float32", "float64"})
            # Reject a report stripped of its reference provenance before signing.
            del report["reference_override"]
            result.write_bytes(encode(report))
            with self.assertRaisesRegex(ValueError, "Wrong stability report"):
                collect(ROOT, batch, builds, signer, work / "invalid")
