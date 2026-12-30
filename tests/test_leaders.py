"""Leaderboard scoring, isolated updates and publication boundaries."""
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from generator import leaderboard, leaders
from generator.common import decode, encode
from generator.leaders import project, select
from generator.schemas import Contract

if __package__:
    from .helpers import publish_files
else:  # unittest discover -s tests
    from helpers import publish_files


MID = "M000001"
BASE = f"maps/{MID}/"
SHA = "a" * 64


def implementation(n):
    artifact = dict(sha256=SHA, layouts=["rows"], data_types=["float64"], os="linux",
                    architecture="x86_64", abi_version=3)
    variant = dict(id=f"K{n:06}", backend="avx2", artifacts=[artifact])
    return dict(id=f"I{n:06}", algorithm=f"A{n:06}", circuit=f"C{n:06}", kernels=[variant],
                instance=MID, domain="D000001", conditions={}, basis=None,
                input_dimensions=[4, 4], output_dimension=4)


def measurement(n, time, error, **kwargs):
    return dict(dict(instance=MID, kernel=f"K{n:06}", artifact=SHA, dtype="float64", layout="rows",
                     platform=dict(os="linux", architecture="x86_64", cpu="A"), benchmark="B000001",
                     workload="uniform", protocol="dedicated", batch_size=4096,
                     timing=dict(samples=10, mean_ns_per_element=time, median_ns_per_element=time),
                     stability=dict(samples=100, metric="relative-l2", normalization="l2", undefined=0,
                                    maximum=error, mean=None, p99=None)), **kwargs)


class Leaders(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.contract = Contract()

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.out = self.root / "v1"
        self.board = self.out / BASE / "leaders.json"
        self.kernels = dict(map=MID, revision=1, selection_id="c"*64,
                            implementations=[implementation(i) for i in range(1, 4)])
        self.initial = [measurement(1, 5, 1e-16), measurement(2, 3, 2e-16)]
        self.inputs = dict(database_revision="a"*40, proof_graphs_revision="b"*40, api_revision="c"*40,
                           kernels_revision="d"*40, native_index="e"*64, signing_keys=[],
                           trust_revision="f"*64, attestations_revision="1"*64,
                           revocations={"keys": [], "artifacts": []})
        self.files = {}
        for n in range(1, 4):
            kid = f"K{n:06}"
            meta = dict(map=MID, benchmarks=["B000001"], circuit=f"C{n:06}", implementation=f"I{n:06}",
                        algorithm=f"A{n:06}")
            self.files[f"kernels/{kid}.json"] = dict(id=kid, _meta=meta, data_types=["float64"],
                                                     source={"path": "kernels/test/name/avx2.c"})
        self.files[BASE+"kernels.json"] = self.kernels
        self.files[BASE+"performance.json"] = dict(map=MID, measurements=self.initial)
        self.state = self.build("first")

    def build(self, uid, previous=None, old=None, delta=None):
        # The publication state on disk replaces the previous manifest and files of the old interface.
        return publish_files(self.out, self.contract, self.files, self.inputs, uid, datetime.now(timezone.utc),
                             self.root / "state.sqlite3", leader_delta=delta)

    def lookup(self):
        return self.contract.check("leaders", decode(self.board.read_bytes()))

    def update(self, *rows):
        report = self.root / "delta.json"
        report.write_bytes(encode(rows))
        return leaderboard.publish(self.out, MID, report=report)

    def test_profiles_and_ties(self):
        board = self.lookup()
        pid, = board["profiles"]
        self.assertEqual(select(board, "fastest", profile_id=pid)["kernel"], "K000002")
        self.assertEqual(select(board, "most-accurate", profile_id=pid, metric="relative-l2",
                                normalization="l2")["kernel"], "K000001")
        with self.assertRaises(LookupError):
            select(board, "most_accurate", profile_id=pid, metric="absolute", normalization="l2")
        with self.assertRaises(ValueError):
            select(board, "fastest")
        rows = [measurement(1, 3, None), measurement(2, 1, 1e-17, batch_size=33),
                measurement(3, 1, 0, workload="extreme")]
        self.assertTrue(self.update(*rows))
        new = self.lookup()
        self.assertEqual(len(new["profiles"]), 3)
        self.assertEqual(select(new, "fastest", profile_id=pid)["kernel"], "K000001")
        self.assertEqual(new, project(self.kernels, list(reversed(rows + self.initial))))

    def test_missing_errors_and_shared_timing(self):
        bad = measurement(3, .01, 0, protocol="shared-ci")
        bad["stability"]["undefined"] = 1
        self.assertFalse(self.update(bad, measurement(3, None, None), measurement(2, 0, None)))
        other = measurement(2, None, 0)
        other["stability"]["normalization"] = "coordinate"
        self.update(other)
        board = self.lookup()
        pid, = board["profiles"]
        self.assertEqual(select(board, "most_accurate", profile_id=pid, metric="relative-l2",
                                normalization="coordinate")["score"], 0)
        self.assertEqual(select(board, "most_accurate", profile_id=pid, metric="relative-l2",
                                normalization="l2")["score"], 1e-16)

    def test_append_only_reads_and_failure(self):
        row = measurement(3, 2, 1e-18)
        original = Path.read_bytes
        touched = []
        def trace(path):
            touched.append(path.name)
            return original(path)
        with patch.object(Path, "read_bytes", trace), patch.object(
                leaderboard, "measurements", wraps=leaderboard.measurements) as check:
            self.assertTrue(self.update(row))
            check.assert_called_once_with(row)
        self.assertCountEqual(touched, ["leaders.json", "kernels.json", "K000003.json", "delta.json"])
        self.assertEqual(self.lookup(), project(self.kernels, self.initial + [row]))
        inode = self.board.stat().st_ino
        self.assertFalse(self.update(measurement(1, 5, 1e-14)))
        for change in [dict(artifact="b"*64), dict(instance=MID+"__n4"), dict(benchmark="B999999"),
                       dict(dtype="float32"), dict(kernel="../unsafe"), dict(batch_size=0)]:
            with self.assertRaises(ValueError):
                self.update(measurement(1, 1, 0), dict(row, **change))
        self.assertEqual(inode, self.board.stat().st_ino)

    def test_append_publication_and_reset(self):
        self.update(measurement(3, 2, 1e-17))
        inode = self.board.stat().st_ino
        with patch("generator.leaders.add", side_effect=AssertionError):
            second = self.build("second", self.state, self.files, {})
        self.assertEqual(inode, self.board.stat().st_ino)
        old = deepcopy(self.files)
        self.kernels["selection_id"] = "e"*64
        row = measurement(1, 1, 5e-17)
        self.initial.append(row)
        with patch.object(leaders, "challenge", wraps=leaders.challenge) as score:
            third = self.build("third", second, old, {MID: [row]})
            self.assertEqual(score.call_count, 2)
        board = self.lookup()
        self.assertEqual(board["selection_id"], "e"*64)
        self.assertEqual(board, project(self.kernels, self.initial + [measurement(3, 2, 1e-17)]))
        self.initial.clear()
        self.build("audit", third, self.files)
        self.assertEqual(self.lookup()["profiles"], {})

    def test_website_uses_only_winners(self):
        folder = self.root / MID
        folder.mkdir()
        profile = dict(map=MID, processor="CPU", platform="linux", protocol={"seed": 44},
                       profile=dict(dtype="float64", layout="rows", backend="avx2", batch=4096),
                       leaders=dict(fastest="C000002", most_accurate="C000001"))
        (folder / "profile.json").write_bytes(encode(profile))
        for n in (1, 2):
            row = dict(implementation=f"I{n:06}", algorithm=f"A{n:06}", kernel=f"K{n:06}",
                       kernels_revision="e"*40, timing_digest=SHA, stability_digest=SHA,
                       median_ns=5-n, max_relative=n*1e-16)
            (folder / f"C{n:06}.json").write_bytes(encode(row))
        (folder / "C000003.json").write_text("must never open")
        self.assertTrue(leaderboard.publish(self.out, MID, website=self.root))
        board = self.lookup()
        self.assertEqual(select(board, "fastest", reference=True)["kernel"], "K000002")
        pick = select(board, "most-accurate", reference=True)
        self.assertEqual(pick["kernel"], "K000001")
        self.assertNotIn("artifact", pick)
        with patch.object(leaderboard, "read", wraps=leaderboard.read) as read:
            self.assertFalse(leaderboard.publish(self.out, MID, website=self.root))
            self.assertEqual(read.call_count, 3)
        (folder / "C000001.json").write_bytes(encode(row))
        with self.assertRaises(ValueError):
            leaderboard.publish(self.out, MID, website=self.root)
        self.assertEqual(self.lookup(), board)
