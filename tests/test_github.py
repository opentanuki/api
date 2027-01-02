"""Publication boundaries. No test needs live Releases, credentials or a persistent machine."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import subprocess
import unittest
from unittest.mock import patch

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from generator.common import decode, digest, encode
from generator.incremental import state_path
from publication import __main__ as cli, github
from publication.publisher import identity
from publication.queue import plan
from publication.state import open_cursor, pages, restore, seal
from signing.keys import public_base64


class Releases(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.heads = dict(database="a"*40, kernels="b"*40)
        self.cursor = dict(heads=self.heads, generation=2, update="f"*32, sequence=3,
                           pending={}, failed={}, api_revision="c"*40,
                           renew_after=(datetime.now(timezone.utc) + timedelta(days=10)).isoformat())
        self.name = github.prefix(self.cursor)
        self.work = self.root / "state"
        self.work.mkdir()
        self.sealed = self.root / "sealed.bin"
        pem = self.root / "key.pem"
        from cryptography.hazmat.primitives.serialization import Encoding, PrivateFormat, NoEncryption
        pem.write_bytes(Ed25519PrivateKey.generate().private_bytes(
            Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()))
        pem.chmod(0o600)
        self.signer, _ = identity(pem)

    def test_only_authenticated_state_survives_changing_workspace(self):
        cache = self.work / "validation.sqlite3"
        out = self.work / "web/v1"
        out.mkdir(parents=True)
        (out / "manifest.json").write_bytes(encode(self.cursor))
        cache.write_bytes(b"validation")
        state_path(out, cache).write_bytes(b"publication")
        (self.work / "inventory.json").write_bytes(b"{}")
        (self.work / "do-not-pack.pem").write_bytes(b"private")
        receipt = seal(self.work, self.sealed, self.signer, self.cursor)
        other = self.root / "new-runner"
        restore(other, self.sealed, self.signer, receipt)
        self.assertEqual(state_path(other / "web/v1", other / cache.name).read_bytes(), b"publication")
        self.assertFalse((other / "do-not-pack.pem").exists())
        self.assertEqual((other / cache.name).read_bytes(), b"validation")
        with self.assertRaises(ValueError):
            open_cursor(self.signer, dict(receipt, key_id="bad"))
        self.sealed.write_bytes(self.sealed.read_bytes()[:-1])
        with self.assertRaisesRegex(ValueError, "digest"):
            restore(self.root / "damaged", self.sealed, self.signer, receipt)
        self.assertFalse((self.root / "damaged").exists())

    def test_missing_state_never_bootstraps(self):
        with patch.object(github, "assets", return_value={}):
            with self.assertRaisesRegex(ValueError, "Missing checkpoint"):
                github.probe(self.work, "update", 1)
        with patch.object(github, "assets", return_value={self.name+".json": {}}):
            with self.assertRaisesRegex(ValueError, "missing encrypted"):
                github.current(self.work)
        newer = github.prefix(dict(self.cursor, generation=3))
        with patch.object(github, "assets", return_value={
                self.name+".json": {}, self.name+".bin": {}, newer+".live": {}}):
            with self.assertRaisesRegex(ValueError, "Missing deployed"):
                github.current(self.work)
        with patch.object(github, "gh", return_value=github.STATE):
            with self.assertRaisesRegex(ValueError, "Already initialized"):
                github.probe(self.work, "bootstrap", 1)

    def test_idle_and_retry_deployment(self):
        with patch.dict("os.environ", GITHUB_SHA="c"*40), patch.object(
                github, "heads", return_value=self.heads), patch.object(github, "current") as current:
            current.return_value = (self.cursor, self.name, True)
            self.assertFalse(github.probe(self.work, "update", 1)["active"])
            current.return_value = (self.cursor, self.name, False)
            retry = github.probe(self.work, "update", 1)
            self.assertTrue(retry["recover"] and retry["active"])
            self.cursor["pending"]["aarch64"] = [["I000001", "path"]]
            current.return_value = (self.cursor, self.name, True)
            self.assertTrue(github.probe(self.work, "update", 1)["active"])
            self.assertFalse(github.probe(self.work, "update", 0)["active"])

    def test_probe_authenticates_source_revisions_before_checkout(self):
        file = self.root / (self.name + ".json")
        envelope = self.signer.envelope(encode(self.cursor))
        file.write_bytes(encode(envelope))
        listing = {self.name + suffix: {} for suffix in (".json", ".bin", ".live")}
        with patch.object(github, "assets", return_value=listing), \
                patch.object(github, "download", return_value=file), \
                patch.object(github, "PUBLIC_KEY", public_base64(self.signer.key)):
            self.assertEqual(github.current(self.root), (self.cursor, self.name, True))
            changed = self.signer.envelope(encode(dict(self.cursor, heads={})))
            file.write_bytes(encode(dict(envelope, payload=changed["payload"])))
            with self.assertRaises(InvalidSignature):
                github.probe(self.root, "update", 64)

    def test_backfill_defers_incompatible_catalogue_without_consuming_new_heads(self):
        self.heads["proof-graphs"] = "d"*40
        newer = dict(self.heads, database="e"*40, kernels="f"*40)
        self.cursor["pending"]["aarch64"] = [["I000001", "queued"]]
        with patch.dict("os.environ", GITHUB_SHA="c"*40), patch.object(github, "heads", return_value=newer), \
                patch.object(github, "current", return_value=(self.cursor, self.name, True)), \
                patch.object(github, "gh") as compare:
            compare.return_value = '[["results/R000001.yml", "added"]]'
            self.assertEqual(github.probe(self.work, "update", 64)["heads"], newer)
            for path in ("tools/expressions.py", "maps/example/map.yml"):
                compare.return_value = encode([[path, "modified"]])
                req = github.probe(self.work, "update", 64)
                self.assertEqual(req["heads"], self.heads)
                self.assertEqual(req["deferred_database"], newer["database"])
            self.cursor["deferred_database"] = newer["database"]
            compare.reset_mock()
            self.assertEqual(github.probe(self.work, "update", 64)["heads"], self.heads)
            self.assertEqual(github.probe(self.work, "update", 0)["heads"], newer)
            self.cursor["pending"].clear()
            self.assertEqual(github.probe(self.work, "update", 64)["heads"], newer)
            compare.assert_not_called()

    def test_logstar_only_resumes_the_reviewed_pair_and_keeps_both_queues(self):
        from generator import logstar
        self.heads.update({"database": logstar.BASE, "proof-graphs": "d"*40})
        self.cursor["deferred_database"] = logstar.TARGET
        newer = dict(self.heads, database=logstar.TARGET)
        for arch in ("x86_64", "aarch64"):
            self.cursor["pending"][arch] = [[f"I{i:06}", arch] for i in range(1, 67)]
        with patch.dict("os.environ", GITHUB_SHA="c"*40), patch.object(github, "heads", return_value=newer), \
                patch.object(github, "current", return_value=(self.cursor, self.name, True)), \
                patch.object(github, "needs_migration", side_effect=AssertionError):
            req = github.probe(self.work, "update", 64)
            self.assertEqual(req["heads"], newer)
            self.assertIsNone(req["deferred_database"])
            batch = plan(self.work, req["heads"], self.cursor, req["limit"])
            for arch, pending in self.cursor["pending"].items():
                self.assertEqual(batch["todo"][arch], pending[:64])
                self.assertEqual(batch["pending"][arch], pending[64:])
            self.heads["database"] = "a"*40
            self.assertEqual(github.probe(self.work, "update", 64)["heads"], self.heads)

    def test_backfill_wakes_after_next_half_hour_boundary(self):
        now = datetime(2027, 1, 1, 23, 24, tzinfo=timezone.utc)
        for step in range(3):
            start = now + timedelta(minutes=30 * step)
            window = github.slot(start)
            self.assertEqual(github.slot(start - timedelta(seconds=1)), window - 1)
            self.assertEqual(github.slot(start + timedelta(seconds=1799)), window)
            self.assertEqual(github.next_wake(window), int(start.timestamp()) + 1920)

    def test_timer_only_for_pending_work_with_positive_limit(self):
        self.cursor["failed"]["x86_64"] = [["I000003", "failed"]]
        for limit, pending, armed in [(64, [], False), (0, [["I000001", "a"]], False),
                                      (64, [["I000001", "a"]], True)]:
            self.cursor["pending"] = {"x86_64": [], "aarch64": pending}
            emitted = {}
            with patch.object(cli, "output", side_effect=emitted.__setitem__):
                cli.deployment(self.name, dict(limit=limit, slot=77), self.cursor)
            self.assertEqual(emitted, dict(name=self.name, wake=github.next_wake(77))
                             if armed else dict(name=self.name))

    def test_backfill_and_cron_share_one_window(self):
        self.cursor["pending"]["aarch64"] = [["I000001", "path"]]
        with patch.dict("os.environ", GITHUB_SHA="c"*40), patch.object(
                github, "heads", return_value=self.heads) as heads, patch.object(
                github, "current", return_value=(self.cursor, self.name, True)):
            # A legacy checkpoint has no slot. Either event can resume it.
            fallback = github.probe(self.work, "update", 64, after=self.name)
            self.assertTrue(fallback["active"])
            self.assertTrue(github.probe(self.work, "update", 64, scheduled=True)["active"])
            self.cursor["slot"] = fallback["slot"]
            with patch.object(github, "slot", return_value=fallback["slot"]):
                heads.reset_mock()
                self.assertFalse(github.probe(self.work, "update", 64, scheduled=True)["active"])
                self.assertFalse(github.probe(self.work, "update", 64, after=self.name)["active"])
                heads.assert_not_called()
                self.assertTrue(github.probe(self.work, "update", 64)["active"])
            with patch.object(github, "slot", return_value=fallback["slot"] + 1):
                self.assertTrue(github.probe(self.work, "update", 64, after=self.name)["active"])
                self.assertTrue(github.probe(self.work, "update", 64, scheduled=True)["active"])

    def test_continuation_requires_live_matching_pending_checkpoint(self):
        new = github.prefix(dict(self.cursor, generation=3))
        with patch.object(github, "heads", side_effect=AssertionError("unnecessary source lookup")), \
                patch.object(github, "current") as current:
            current.return_value = (self.cursor, self.name, True)
            self.assertFalse(github.probe(self.work, "update", 64, after=self.name)["active"])
            self.cursor["pending"]["aarch64"] = [["I000001", "path"]]
            self.assertFalse(github.probe(self.work, "update", 64, after=new)["active"])
            current.return_value = (self.cursor, self.name, False)
            self.assertFalse(github.probe(self.work, "update", 64, after=self.name)["active"])
            for mode in ("bootstrap", "retry", "rehearse"):
                with self.assertRaisesRegex(ValueError, "continuation"):
                    github.probe(self.work, mode, 64, after=self.name)
            with self.assertRaisesRegex(ValueError, "continuation"):
                github.probe(self.work, "update", 64, after="bad")

    def test_queue_is_independent_per_target(self):
        self.cursor["pending"] = {"aarch64": [["I000001", "a"]]}
        self.cursor["failed"] = {"x86_64": [["I000002", "b"]]}
        selected = plan(None, self.heads, self.cursor, 1)
        self.assertFalse(selected["todo"]["x86_64"])
        self.assertEqual(selected["todo"]["aarch64"], [["I000001", "a"]])
        self.assertEqual(plan(None, self.heads, self.cursor, 1, True)["todo"]["x86_64"],
                         [["I000002", "b"]])

    def test_scheduled_batch_preserves_each_queue_without_registry_reads(self):
        jobs = [[f"I{i:06}", f"kernels/map-{i}/direct"] for i in range(1, 68)]
        pending = {"x86_64": jobs, "aarch64": jobs[2:]}
        self.cursor["pending"] = pending
        transfer = self.root / "transfer"
        with patch.dict("os.environ", GITHUB_SHA="c"*40, MODE="update", LIMIT=""), \
                patch.object(cli, "TRANSFER", transfer), patch.object(cli, "output"), \
                patch.object(github, "heads", return_value=self.heads), \
                patch.object(github, "current", return_value=(self.cursor, self.name, True)), \
                patch("publication.queue.git", side_effect=AssertionError("registry scan")), \
                patch("publication.queue.load", side_effect=AssertionError("manifest reread")):
            cli.schedule()
            request = decode((transfer / "request.json").read_bytes())
            self.assertEqual(request["limit"], 64)
            self.assertTrue(request["active"])
            batch = plan(None, self.heads, self.cursor, request["limit"])
            tail = plan(None, self.heads, batch, request["limit"])
            for target, queue in pending.items():
                self.assertEqual(batch["todo"][target], queue[:64])
                self.assertEqual(tail["todo"][target], queue[64:])
                self.assertFalse(tail["pending"][target])
            paused = plan(None, self.heads, self.cursor, 0)
            self.assertEqual(paused["pending"], pending)
            self.assertFalse(any(paused["todo"].values()))

    def test_invalid_limit_rejected_before_planning_or_probing(self):
        for limit in (-1, 65):
            with self.subTest(limit=limit):
                with self.assertRaisesRegex(ValueError, "0 to 64"):
                    github.probe(self.work, "update", limit)
                with self.assertRaisesRegex(ValueError, "0 to 64"):
                    plan(None, self.heads, self.cursor, limit)

    def test_no_cursor_before_binary_and_checkpoint_upload_succeed(self):
        (self.work / "assets").mkdir()
        (self.work / "assets/lib.so").write_bytes(b"new build")
        self.sealed.write_bytes(b"state")
        tag = "v1-native-" + "a"*32
        archive = self.work / "snapshot.json.gz"
        archive.write_bytes(b"test")
        with patch.object(github, "snapshot", return_value=archive), \
                patch.object(github, "create") as create, patch.object(github, "release") as release, \
                patch.object(github, "assets", return_value={
                    archive.name: dict(size=4, digest="sha256:" + digest(b"test")),
                    self.name+".bin": dict(size=5, digest="sha256:" + "0"*64)}):
            with self.assertRaisesRegex(ValueError, "upload verification"):
                github.commit(self.work, tag, self.cursor, {}, self.sealed, False)
            self.assertEqual(create.call_args.args[0], tag)
            self.assertEqual([c.args[-1].suffix for c in release.call_args_list], [".bin"])

    def test_state_cleanup_is_narrow_and_only_after_deployment(self):
        names = [github.prefix(dict(self.cursor, generation=i)) for i in (0, 1, 2)]
        existing = {key+ext: dict(id=i) for i, key in enumerate(names) for ext in (".bin",".json",".live")}
        existing["unrelated.bin"] = dict(id=99)
        with patch.object(github, "assets", return_value=existing), patch.object(github, "gh") as command:
            with self.assertRaisesRegex(ValueError, "newer deployment"):
                github.acknowledge(self.root, names[1])
            command.assert_not_called()
            github.acknowledge(self.root, self.name)
            self.assertEqual(command.call_count, 3)
            self.assertTrue(all(c.args[-1].endswith("/assets/0") for c in command.call_args_list))

    def test_cleanup_failure_cannot_block_timer_but_live_marker_failure_does(self):
        names = [github.prefix(dict(self.cursor, generation=i)) for i in (0, 1, 2)]
        listing = {key + ".json": dict(id=i) for i, key in enumerate(names)}
        failure = subprocess.CalledProcessError(1, "gh")
        with patch.object(github, "assets", return_value=listing), \
                patch.object(github, "gh", side_effect=failure) as command:
            with self.assertRaises(subprocess.CalledProcessError):
                github.acknowledge(self.root, self.name)
            self.assertEqual(command.call_args.args[:2], ("release", "upload"))
            listing[self.name + ".live"] = dict(id=3)
            command.reset_mock()
            github.acknowledge(self.root, self.name)
            command.assert_called_once_with("api", "--silent", "-X", "DELETE",
                                            "repos/opentanuki/api/releases/assets/0")

    def test_pages_does_not_follow_links_or_include_keys(self):
        site = self.work / "web/v1"
        site.mkdir(parents=True)
        (site / "manifest.signed.json").write_bytes(b"public")
        (site / "oops").symlink_to(self.root / "key.pem")
        with self.assertRaisesRegex(ValueError, "Invalid Pages entry"):
            pages(self.work, self.root / "public")
