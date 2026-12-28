"""Exercise the real database and static API together when the sibling project is available."""
from contextlib import ExitStack
import importlib.util
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from generator import __main__ as cli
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

    def publish(self, n, mode=None):
        from tools import lint
        args = ["generator", "--database", str(self.db), "--proof-graphs", str(self.root),
                "--output", str(self.out), "--cache", str(self.cache)]
        if mode:
            args.append(mode)
        def revision(path, provided):
            return str(n)*40 if path == self.db else "a"*40
        with patch.object(lint, "ROOT", self.db), patch.object(cli, "revision", revision), patch.object(sys, "argv", args):
            cli.main()
        return load_state(self.out)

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
            updated, new = self.publish(2, "--append-only")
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
        path.unlink()
        with self.assertRaises(ValueError):
            registry(self.root, kernels, fixture.RECORDS, plan, receipt, True)
