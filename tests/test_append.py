"""Exercise the real database and static API together when the sibling project is available."""
from contextlib import ExitStack
from datetime import datetime, timedelta, timezone
import importlib.util
import json
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from generator import __main__ as cli
from generator.common import digest
from generator.incremental import state_path
from generator.schemas import Contract
from generator.storage import load_state

DB = Path(__file__).resolve().parents[2] / "database"


@unittest.skipUnless((DB / "tools/incremental.py").exists(), "requires the sibling database checkout")
class AppendPublication(unittest.TestCase):
    def setUp(self):
        sys.path.insert(0, str(DB))
        self.addCleanup(sys.path.remove, str(DB))
        spec = importlib.util.spec_from_file_location("fixture", DB / "tests/test_lint.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        fixture = module.CatalogueGraph()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.fixture = fixture
        self.db = fixture.root
        from tools.lint import load
        terms = load(DB / "vocabulary/terms.yml")
        terms.pop("disjoint_conditions", None)
        self.write("vocabulary/terms.yml", terms)
        fixture.obj.pop("specialized_assessments")
        fixture.square.pop("complexity_assessment")
        self.result = fixture.result
        self.v = fixture.verification
        for path, data in fixture.data.items():
            self.write(path, data)
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.out = self.root / "v1"
        (self.root / "graphs").mkdir()
        self.cache = self.root / "private.sqlite3"

    def write(self, path, data):
        dest = self.db / path
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(json.dumps(data) if isinstance(data, dict) else data)

    def add(self, n, result=True, proof=True, dependencies=()):
        rid, vid = f"R{n:06}", f"V{n:06}"
        source = dict(reference="P000002", path=f"{rid}.lean", declaration=f"Proof.{rid}", revision="a"*40)
        if result:
            row = dict(self.result, id=rid, evidence=[dict(role="formalization", citation=source)])
            if dependencies:
                row["dependencies"] = list(dependencies)
            self.write(f"results/{rid}.yml", row)
        if proof:
            v = dict(self.v, id=vid, method="proof-assistant", target={"result": rid},
                     source=source, checker=dict(name="Lean", version="4.35.0"),
                     formalization={"statement": "theorem proof : True"},
                     runs=[dict(date="2026-12-25", origin="opentanuki", outcome="passed")])
            self.write(f"verifications/{vid}.yml", v)

    def publish(self, n, mode=None, extra=(), out=None, pinned=False):
        """Publish with revision n. With `pinned`, the update ID and clock depend only on n."""
        from tools import lint
        out = out or self.out
        args = ["generator", "--database", str(self.db), "--proof-graphs", str(self.root),
                "--output", str(out), "--cache", str(self.cache)]
        args.extend(extra)
        if mode:
            args.append(mode)
        def revision(path, provided):
            return str(n)*40 if path == self.db else "a"*40

        class Clock:
            @staticmethod
            def now(tz=None):
                return datetime(2026, 12, 1, tzinfo=timezone.utc) + timedelta(hours=n)
        with ExitStack() as stack:
            stack.enter_context(patch.object(lint, "ROOT", self.db))
            stack.enter_context(patch.object(cli, "revision", revision))
            stack.enter_context(patch.object(sys, "argv", args))
            if pinned:
                stack.enter_context(patch.object(cli, "uuid", SimpleNamespace(
                    uuid4=lambda: SimpleNamespace(hex=f"{n:032x}"))))
                stack.enter_context(patch.object(cli, "datetime", Clock))
            cli.main()
        return load_state(out)

    def tree(self, out):
        root = out.resolve()
        return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}

    def test_assessment_may_cite_a_database_only_result(self):
        # R000001 is accepted editorially but lacks a matching Lean verification.
        square = dict(self.fixture.square, complexity_assessment=self.fixture.review)
        obj = dict(self.fixture.obj, specialized_assessments=[self.fixture.review])
        self.write("maps/quaternion-squaring/map.yml", square)
        self.write("objects/quaternions/object.yml", obj)
        _, files = self.publish(1)
        self.assertNotIn("results/R000001.json", files)
        self.assertEqual(files["maps/M000002.json"]["complexity_assessment"]["based_on"], ["R000001"])
        self.assertEqual(files["objects/O000004.json"]["specialized_assessments"][0]["based_on"], ["R000001"])
        self.assertEqual(files["maps/M000002/bounds.json"]["results"], [])

    def test_edit_add_remove_matches_audit(self):
        """An edit, an addition and a removal publish only what changed, and equal an audit byte for byte."""
        from tools import lint
        self.add(2)
        self.add(3, proof=False)
        self.publish(1, pinned=True)
        twin = self.root / "twin" / "v1"
        twin.parent.mkdir()
        shutil.copytree(self.out.parent, twin.parent, symlinks=True, dirs_exist_ok=True)
        shutil.copyfile(state_path(self.out, self.cache), state_path(twin, self.cache))
        before = self.tree(self.out)
        inode = (self.out / "maps/M000001.json").stat().st_ino
        edited = json.loads((self.db / "results/R000002.yml").read_text())
        edited["statement"] = "An edited statement."
        self.write("results/R000002.yml", edited)
        self.write("references/P000777.yml", dict(lint.load(self.db / "references/P000002.yml"), id="P000777"))
        (self.db / "results/R000003.yml").unlink()
        checked = []
        original = Contract.check
        def check(contract, name, data):
            if isinstance(data, dict) and "id" in data:
                checked.append(data["id"])
            return original(contract, name, data)
        with patch.object(cli, "load_state", side_effect=AssertionError("read the snapshot")), \
                patch.object(Contract, "check", check):
            manifest, files = self.publish(2, pinned=True)
        # Only the edited and the new record need full validation. Changed links are checked alone.
        self.assertEqual(sorted(checked), ["P000777", "R000002"])
        log = json.loads((self.out / f"changes/{manifest['update']}.json").read_text())
        self.assertEqual((log["added"], log["changed"]), (["P000777"], ["M000002", "R000002"]))
        self.assertIn("index/results.json", log["refresh"])
        self.assertNotIn("results/R000002.json", log["remove"])
        self.assertEqual(inode, (self.out / "maps/M000001.json").stat().st_ino)
        incremental = self.tree(self.out)
        changed = {p for p in incremental if before.get(p) != incremental[p]}
        self.assertLessEqual({p for p in changed if not p.startswith(("changes", "snapshots", "manifest"))},
                             {"results/R000002.json", "references/P000777.json", "maps/M000002.json",
                              "maps/M000002/bounds.json", "maps/M000002/kernels.json",
                              "maps/M000002/performance.json", "maps/M000002/leaders.json",
                              "index/results.json", "index/references.json"})
        self.publish(2, "--full", out=twin, pinned=True)
        self.assertEqual(self.tree(twin), incremental)
        # A further append reuses the spare tree, and still matches an audit.
        self.add(4)
        self.publish(3, pinned=True)
        self.publish(3, "--full", out=twin, pinned=True)
        self.assertEqual(self.tree(twin), self.tree(self.out))

    def test_unselected_records_are_retired_and_return(self):
        """A published result whose check fails is retired with its verification, equals an audit, and returns."""
        self.add(2)
        self.publish(1, pinned=True)
        twin = self.root / "twin" / "v1"
        twin.parent.mkdir()
        shutil.copytree(self.out.parent, twin.parent, symlinks=True, dirs_exist_ok=True)
        shutil.copyfile(state_path(self.out, self.cache), state_path(twin, self.cache))
        passing = json.loads((self.db / "verifications/V000002.yml").read_text())
        self.write("verifications/V000002.yml", dict(passing, runs=[dict(passing["runs"][0], outcome="failed")]))
        manifest, _ = self.publish(2, pinned=True)
        for path in ("results/R000002.json", "verifications/V000002.json"):
            meta = json.loads((self.out / path).read_text())["_meta"]
            self.assertEqual((meta["retired"]["status"], meta["revision"]), ("unverified", 2))
        log = json.loads((self.out / f"changes/{manifest['update']}.json").read_text())
        self.assertEqual(log["retired"], ["R000002", "V000002"])
        summaries = json.loads((self.out / "maps/M000002.json").read_text())["_meta"]["results"]
        self.assertNotIn("R000002", [row["id"] for row in summaries])
        index = json.loads((self.out / "index/results.json").read_text())
        self.assertEqual(index["ids"]["R000002"]["status"], "unverified")
        self.publish(2, "--full", out=twin, pinned=True)
        self.assertEqual(self.tree(twin), self.tree(self.out))
        self.write("verifications/V000002.yml", passing)
        self.publish(3, pinned=True)
        meta = json.loads((self.out / "results/R000002.json").read_text())["_meta"]
        self.assertEqual((meta.get("retired"), meta["revision"]), (None, 3))

    def test_published_record_removed_from_database_stops(self):
        """The database retires records, so a published record whose source disappears stops the build."""
        self.add(2)
        self.publish(1, pinned=True)
        (self.db / "results/R000002.yml").unlink()
        (self.db / "verifications/V000002.yml").unlink()
        for mode in (None, "--full"):
            with self.assertRaisesRegex(Exception, "missing from the database"):
                self.publish(2, mode)

    def test_warm_publication_and_full_equivalence(self):
        from tools import lint, publication
        self.add(2)
        self.add(3, proof=False)
        self.add(4, dependencies=["R000003"])
        state, old = self.publish(1)
        self.assertIn("results/R000002.json", old)
        self.assertNotIn("results/R000004.json", old)
        untouched = self.out / "results/R000002.json"
        inode = untouched.stat().st_ino
        self.add(3, result=False)
        self.add(5, dependencies=["R000002"])
        checked = []
        def check(contract, name, data):
            if isinstance(data, dict) and "id" in data:
                checked.append(data["id"])
            return original(contract, name, data)
        original = Contract.check
        with ExitStack() as stack:
            for attr in ("program", "circuit_program", "realization_links"):
                stack.enter_context(patch.object(lint, attr, side_effect=AssertionError(attr)))
            stack.enter_context(patch.object(Contract, "check", check))
            records = stack.enter_context(patch.object(lint, "check_record", wraps=lint.check_record))
            proofs = stack.enter_context(patch.object(publication, "passed_targets", wraps=publication.passed_targets))
            release = stack.enter_context(patch.object(publication, "release_results", wraps=publication.release_results))
            updated, new = self.publish(2, "--append-only")
            self.assertEqual({r["id"] for r in release.call_args.args[0]}, {"R000003", "R000004", "R000005"})
            self.assertIn("R000002", release.call_args.kwargs["known"])
            self.assertEqual({x.args[1]["id"] for x in records.call_args_list}, {"V000003", "R000005", "V000005"})
            self.assertEqual({x.args[0]["id"] for x in proofs.call_args_list}, {"V000003", "V000005"})
            self.assertFalse({"R000002", "V000002", "C000001", "M000001", "M000002"} & set(checked))
        self.assertEqual(updated["previous_update"], state["update"])
        self.assertEqual(untouched.stat().st_ino, inode)
        log = json.loads((self.out / "changes" / (updated["update"] + ".json")).read_text())
        self.assertNotIn("results/R000002.json", log["refresh"])
        self.assertIn("maps/M000002/bounds.json", log["refresh"])
        for k in ("R000003", "R000004", "R000005"):
            self.assertIn(f"results/{k}.json", new)
        self.assertEqual(new["maps/M000001.json"], old["maps/M000001.json"])
        self.assertEqual(self.publish(3, "--full")[1], new)
        self.write("results/R000006.yml", {"id": "R000006"})
        with self.assertRaises(ValueError):
            self.publish(4, "--append-only")
        self.assertEqual(load_state(self.out)[1], new)

    def test_external_proof_is_never_rechecked_by_an_unrelated_verification(self):
        from tools import lint
        circuit = self.fixture.circuit
        circuit["evidence"][0]["citation"]["external"] = True
        self.write("circuits/square/circuit.yml", circuit)
        self.publish(1)
        self.add(2)
        with patch.object(lint, "check_record", wraps=lint.check_record) as records:
            _, updated = self.publish(2, "--append-only")
            self.assertEqual(sorted(c.args[1]["id"] for c in records.call_args_list), ["R000002", "V000002"])
        self.assertEqual(self.publish(3, "--full")[1], updated)
        v = json.loads((self.db / "verifications/V000002.yml").read_text())
        self.write("verifications/V000003.yml", dict(v, id="V000003", target={"circuit": "C000001"}))
        with patch.object(lint, "check_record", side_effect=AssertionError):
            with self.assertRaisesRegex(ValueError, "contradicts an external proof"):
                self.publish(4, "--append-only")
        self.assertEqual(load_state(self.out)[1], updated)

    def test_logstar_delta_reuses_unchanged_proofs_and_resumes_ordinary_appends(self):
        from generator import logstar
        from tools import incremental, lint, publication

        self.add(2)
        _, before = self.publish(1)
        ref = self.fixture.data["references/P000002.yml"]
        ref["acceptance"] = dict(status="accepted", basis="Audited Lean proof.", date="2027-01-01")
        self.write("references/P000002.yml", ref)
        self.write("maps/quaternion-squaring/map.yml",
                   dict(self.fixture.square, complexity_assessment=self.fixture.review))
        citation = dict(reference="P000002", revision=ref["repository"]["revision"],
                        path="New.lean", declaration="Proof.new", external=True)
        self.write("results/R000003.yml", dict(self.result, id="R000003",
                   evidence=[dict(role="formalization", citation=citation)]))

        # Small stand-in for the reviewed Git delta. Use the real lint cache,
        # publication state, evidence selection, wire validation and staging.
        edited = {"M000002", "P000002"}
        with patch.multiple(logstar, BASE="1"*40, TARGET="2"*40, REFERENCE="P000002",
                            NEW={"R000003": "M000002"}, EDITED=edited, CHANGED=edited | {"R000003"},
                            transition=lambda *a: incremental.rules()), \
                patch.object(lint, "check_record", wraps=lint.check_record) as checks, \
                patch.object(publication, "passed_targets", side_effect=AssertionError), \
                patch.object(publication, "release_results", wraps=publication.release_results) as release:
            _, after = self.publish(2, "--append-only")
            self.assertCountEqual([c.args[1]["id"] for c in checks.call_args_list], logstar.CHANGED)
            self.assertEqual([r["id"] for r in release.call_args.args[0]], ["R000003"])
            self.assertEqual(after["results/R000002.json"], before["results/R000002.json"])
            self.assertEqual(after["references/P000002.json"]["acceptance"], ref["acceptance"])
        with patch.object(lint, "check_record", side_effect=AssertionError):
            self.assertEqual(self.publish(3, "--append-only")[1], after)
            self.write("references/P000002.yml", dict(ref, title="Unexpected edit"))
            with self.assertRaisesRegex(ValueError, "Existing entries"):
                self.publish(4, "--append-only")

    def test_existing_entry_edit_or_deletion_fails_before_validation(self):
        from tools import lint
        self.add(2)
        self.publish(1)
        path = self.db / "results/R000002.yml"
        path.write_text(path.read_text() + " ")
        with patch.object(lint, "validate", side_effect=AssertionError), \
                patch.object(lint, "check_record", side_effect=AssertionError):
            with self.assertRaisesRegex(ValueError, "Existing entries"):
                self.publish(2, "--append-only")
            path.unlink()
            with self.assertRaisesRegex(ValueError, "Existing entries"):
                self.publish(3, "--append-only")

    def test_shared_checkpoint_and_retry_after_publication_failure(self):
        from tools import incremental, lint
        self.add(2)
        self.publish(1)
        self.add(3)
        validated = incremental.validate(self.db, self.cache, append_only=True)
        self.assertEqual(validated.added, {"V000003", "R000003"})
        with patch.object(lint, "check_record", side_effect=AssertionError):
            with patch.object(cli, "stage", side_effect=OSError("staging failed")):
                with self.assertRaises(OSError):
                    self.publish(2, "--append-only")
            self.assertNotIn("results/R000003.json", load_state(self.out)[1])
            self.assertIn("results/R000003.json", self.publish(2, "--append-only")[1])

    def test_new_native_manifest_is_checked_once(self):
        from tools import kernels
        from generator.incremental import Append, registry
        spec = importlib.util.spec_from_file_location("kernel_fixture", DB / "tests/test_kernels.py")
        fixture = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(fixture)
        path = self.root / "kernels/square/direct/implementation.yml"
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps(fixture.MANIFEST))
        receipt = (None, {})
        registry(self.root, kernels, fixture.RECORDS, None, receipt, False)
        plan = Append(set(), {}, False, True)
        with patch("yaml.safe_load", side_effect=AssertionError):
            registry(self.root, kernels, fixture.RECORDS, plan, receipt, True)
        records = dict(fixture.RECORDS, A000002=dict(id="A000002", map="M000001"))
        records["I000001"] = dict(records["I000001"], algorithm="A000002")
        held = (None, {})
        self.assertEqual(registry(self.root, kernels, records, None, held, False, quarantine=True), {})
        self.assertIn("I000001", held[1]["withheld"])
        plan.registry_unchanged = True
        self.assertEqual(registry(self.root, kernels, {}, plan, held, True, quarantine=True), {})
        plan.registry_unchanged = False
        records["K000001"] = dict(records["K000001"], architecture="unknown")
        with self.assertRaisesRegex(ValueError, "architecture"):
            registry(self.root, kernels, records, None, (None, {}), False, quarantine=True)
        path.unlink()
        with self.assertRaises(ValueError):
            registry(self.root, kernels, fixture.RECORDS, plan, receipt, True)

    def test_inventory_append_reuses_verified_exports_and_scores(self):
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        from generator.common import digest, encode
        from generator import native, leaders
        if __package__:
            from .test_generator import b64
            from .test_leaders import measurement
        else:  # unittest discover -s tests
            from test_generator import b64
            from test_leaders import measurement
        from tools import lint
        f = self.fixture
        f.add_kernels()
        folder = "kernels/square/direct"
        f.impl.update(source=dict(reference="P001974", path=folder))
        f.data["references/P001974.yml"] = lint.load(DB / "references/P001974.yml")
        manifest = dict(id="I000001", map="M000002", algorithm="A000001", circuit="C000001",
                        abi_version=3, input_dimensions=[4], output_dimension=4, layout="rows",
                        batched=True, symbols={"float64": "square"}, variants={})
        exports = []
        for i, backend in enumerate(("avx2", "avx512f"), 1):
            kid = f"K{i:06}"
            k = f.data[f"kernels/{kid}.yml"]
            k["abi_version"] = 3
            k["source"]["path"] = folder + "/" + backend + ".c"
            manifest["variants"][backend] = dict(kernel=kid, requires=[backend], architecture="x86_64",
                                                  source=backend+".c", fused_multiply_add=False)
            exports.append(dict(map="M000002", algorithm="A000001", circuit="C000001", implementation="I000001",
                                kernel=kid, requires=[backend], dtype="float64", layout="rows", symbol="square"))
        for path, data in f.data.items():
            self.write(path, data)
        (self.root / folder).mkdir(parents=True)
        (self.root / folder / "implementation.yml").write_bytes(encode(manifest))
        key = Ed25519PrivateKey.generate()
        trust = dict(keys={"test": b64(key.public_key().public_bytes_raw())}, revocations=dict(keys=[], artifacts=[]))
        (self.root / "trust.json").write_bytes(encode(trust))
        lib = self.root / "lib.so"
        lib.write_bytes(b"abc")
        sha = digest(b"abc")
        payload = encode(dict(sha256=sha, size_bytes=3, format="so", os="linux", architecture="x86_64",
                              url="https://github.com/opentanuki/kernels/releases/download/test/lib.so",
                              source_revision="a"*40, abi_version=3, exports=exports))
        env = dict(key_id="test", payload=b64(payload), signature=b64(key.sign(payload)))
        inventory = dict(artifacts=[dict(file=lib.name, envelope=env)], reports=[])
        args = ["--kernels", str(self.root), "--trust", str(self.root / "trust.json"),
                "--inventory", str(self.root / "inventory.json")]

        def submit(n):
            data = encode([measurement(n, 4-n, n*1e-16, instance="M000002", artifact=sha)])
            report = self.root / f"{n}.json"
            report.write_bytes(data)
            inventory["reports"].append(dict(file=report.name, sha256=digest(data)))
            (self.root / "inventory.json").write_bytes(encode(inventory))

        submit(1)
        self.publish(1, extra=args)
        submit(2)
        with ExitStack() as stack:
            from generator import publish
            for obj, field in ((native, "verify"), (native, "params"), (lint, "check_record"), (native.Native, "for_map"),
                               (publish, "intervals")):
                stack.enter_context(patch.object(obj, field, side_effect=AssertionError(field)))
            check = stack.enter_context(patch.object(native, "measurements", wraps=native.measurements))
            score = stack.enter_context(patch.object(leaders, "add", wraps=leaders.add))
            _, warm = self.publish(2, "--append-only", args)
            self.assertEqual(check.call_count, 1)
            self.assertEqual(score.call_count, 1)
        path = self.out / "maps/M000002/leaders.json"
        board = json.loads(path.read_bytes())
        entry, = board["profiles"].values()
        self.assertEqual(entry["leaders"]["fastest"]["kernel"], "K000002")
        self.assertEqual(entry["leaders"]["most_accurate"]["relative-l2"]["l2"]["kernel"], "K000001")
        self.assertEqual(self.publish(3, "--full", args)[1], warm)
        self.assertEqual(json.loads(path.read_bytes()), board)
        inventory["reports"].pop()
        (self.root / "inventory.json").write_bytes(encode(inventory))
        with self.assertRaisesRegex(ValueError, "Native inputs changed"):
            self.publish(4, "--append-only", args)
        trust["revocations"]["artifacts"].append(sha)
        (self.root / "trust.json").write_bytes(encode(trust))
        self.publish(5, "--full", args)
        self.assertEqual(json.loads(path.read_bytes())["profiles"], {})
