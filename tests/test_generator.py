import base64
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.exceptions import InvalidSignature

from generator.bounds import PREDICATE_SEMANTICS, instance, intervals, domain_facts, specialization
from generator.common import encode, digest
from generator.native import Native, params, verify
from generator.publish import Result, revise
from generator.schemas import Contract
from generator.state import VERSION, Output, State
from generator.storage import crc32_combine, locked, load_state, stage


def b64(raw):
    return base64.b64encode(raw).decode()


class Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.contract = Contract()

    def test_instances(self):
        self.assertEqual(instance("M000013", {"n": 4}), "M000013__n4")
        self.assertEqual(specialization({"base_ring": "K"}, {"n": 4, "K": "D000003"}), {"n": 4})
        self.assertEqual(PREDICATE_SEMANTICS["congruent"]["operands"], ["modulus", "value"])
        self.assertEqual(instance("M", {"a": 1, "b": 2}), instance("M", {"b": 2, "a": 1}))
        self.assertNotEqual(instance("M", {"n2": 1}), instance("M", {"n": 21}))
        m = dict(id="I", algorithm="A", circuit="C", parameters={"n": 4})
        self.assertEqual(params({"A": {}, "C": {}}, m), {"n": 4})
        with self.assertRaises(ValueError):
            params({"A": {"parameters": {"n": 3}}, "C": {}}, m)

    def test_bounds(self):
        domains = {
            "R": dict(slug="real-numbers", kind="individual", type="field", characteristic=0, _meta={}),
            "F": dict(slug="finite-field-4", kind="individual", type="finite-field", characteristic=2, _meta={}),
            "D": dict(slug="fields-characteristic-2", kind="class", type="field", characteristic=2, _meta={})}
        for k, v in domains.items():
            v["id"] = k
        domain_facts(domains)
        common = dict(model={"id": "MOD000001", "version": 1}, measure={"id": "MEAS000001", "version": 1})
        claims = [
            dict(common, id="R1", relation="lower-bound", value=0, assumptions=[dict(parameter="K", predicate="field")]),
            dict(common, id="R2", relation="upper-bound", value=0, domain="D"),
            dict(common, id="R3", relation="upper-bound", value=1, domain="R", parameters={"n": 5}),
            dict(common, id="R4", relation="upper-bound", value=2, assumptions=[dict(parameter="K", predicate="custom")]),
            dict(common, id="R5", relation="big-o", value=1)]
        m = dict(id="M", base_ring="K", parameters={"n": {}, "K": {"type": "field"}}, _meta=dict(results=claims))
        rows = intervals(m, domains, [{"n": 4}], lambda v, *_: v)
        results = {r["domain"]: r for r in rows}
        self.assertEqual(results["F"]["exact"], 0)
        self.assertEqual(results["F"]["upper_results"], ["R2"])
        self.assertEqual(results["R"]["lower_results"], ["R1"])
        self.assertIsNone(results["R"]["upper"])
        claims.append(dict(common, id="R6", relation="upper-bound", value=1,
                           parameters={"K": "R"},
                           assumptions=[dict(parameter="n", predicate="congruent", modulus=3, value=1)]))
        rows = intervals(m, domains, [{"n": 4}], lambda v, *_: v)
        results = {r["domain"]: r for r in rows}
        self.assertEqual(results["R"]["upper_results"], ["R6"])
        self.assertEqual(results["F"]["upper_results"], ["R2"])

    def test_collection_index_schemas(self):
        directory = {"collections": {"maps": "index/maps.json"}}
        shard = {"collection": "maps", "ids": {"M000001": {"collection": "maps", "name": "Example"}},
                 "slugs": {"example": "M000001"}, "aliases": {}}
        self.assertEqual(self.contract.check("directory", directory), directory)
        self.assertEqual(self.contract.check("index", shard), shard)
        self.assertTrue(self.contract.schemas["index"]["$id"].startswith("https://api.opentanuki.com/v1/schemas/"))

    def test_revisions(self):
        old = {"id": "M", "_meta": {"revision": 2, "changed": "first"}}
        new = {"id": "M", "_meta": {}}
        revise(new, old, "second")
        self.assertEqual(old, new)
        new = {"id": "M", "_meta": {"maps": ["M1"]}}
        revise(new, old, "second")
        self.assertEqual(new["_meta"]["revision"], 3)

    def test_signed_artifact(self):
        key = Ed25519PrivateKey.generate()
        trust = dict(keys={"test": b64(key.public_key().public_bytes_raw())},
                     revocations=dict(keys=[], artifacts=[]))
        sha = digest(b"abc")
        export = dict(kernel="K", map="M", algorithm="A", circuit="C", implementation="I",
                      dtype="float64", layout="row-major", requires=[], symbol="test")
        payload = encode(dict(sha256=sha, size_bytes=3, format="so", os="linux", architecture="x86_64",
                              url="https://github.com/opentanuki/kernels/releases/download/build/lib.so",
                              source_revision="1"*40, abi_version=3, exports=[export]))
        env = dict(key_id="test", payload=b64(payload), signature=b64(key.sign(payload)))
        self.assertEqual(verify(env, trust, self.contract)["sha256"], sha)
        with self.assertRaises(InvalidSignature):
            verify(dict(env, payload=b64(payload+b" ")), trust, self.contract)
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            library = root / "test.so"
            library.write_bytes(b"bad")
            native = Native(inventory={"artifacts": [{"file": library.name, "envelope": env}]},
                            trust=trust, folder=root)
            with self.assertRaisesRegex(ValueError, "Wrong artifact"):
                native.attach({}, None, self.contract)
            library.write_bytes(b"abc")
            m = dict(id="I", map="M", algorithm="A", circuit="C", abi_version=3,
                     layout="row-major", symbols={"float64": "test"}, parameters={"n": 4})
            live = {"K": dict(implementation="I", abi_version=3, architecture="generic",
                              data_types=["float64"], source={"revision": "1"*40},
                              _meta={"artifacts": [], "benchmarks": ["B"]}),
                    "I": {"id": "I"}, "B": {"map": "M"}, "M": {"base_ring": "K"}, "A": {}, "C": {}}
            native.manifests = {"I": m}
            report = dict(kernel="K", artifact=sha, dtype="float64", layout="row-major",
                          benchmark="B", platform=dict(os="linux", architecture="x86_64", cpu="test"),
                          workload="uniform", protocol="dedicated", batch_size=16,
                          timing=dict(samples=2, mean_ns_per_element=2, median_ns_per_element=2),
                          stability=dict(samples=2, metric="relative-l2", normalization="l2", undefined=0,
                                         mean=0, maximum=0, p99=0))
            data = encode([report])
            (root / "report.json").write_bytes(data)
            native.inventory["reports"] = [dict(file="report.json", sha256=digest(data))]
            emitted = []
            native.attach(live, lambda *args: emitted.append(args), self.contract)
            self.assertEqual(emitted[0][0], f"artifacts/{sha}.json")
            self.assertEqual(native.rows["M"][0]["instance"], "M__n4")
            live["K"]["abi_version"] = 4
            with self.assertRaisesRegex(ValueError, "Invalid export"):
                native.attach(live, lambda *args: None, self.contract)
            trust["revocations"]["artifacts"].append(sha)
            native.attach({}, None, self.contract)
        trust["revocations"]["keys"].append("test")
        with self.assertRaisesRegex(ValueError, "Untrusted"):
            verify(env, trust, self.contract)

    def test_two_updates_and_rollback(self):
        with TemporaryDirectory() as tmp:
            out = Path(tmp)/"v1"
            inputs = dict(database_revision="a"*40, proof_graphs_revision="b"*40, api_revision="c"*40,
                          kernels_revision=None, native_index=None, signing_keys=[],
                          trust_revision="d"*64, attestations_revision="e"*64,
                          revocations={"keys": [], "artifacts": []})
            now = datetime.now(timezone.utc)
            changes = dict(added=[], changed=[], retired=[])
            data = {"collections": {}}
            raw = encode(data)
            info = Output("file", digest(raw), len(raw), "directory")

            def publish(uid, delta, fields):
                with locked(out):
                    state = State(Path(tmp) / "state.sqlite3")
                    previous = load_state(out)[0]
                    full = not state.bound_to(previous)
                    result = Result(outputs={"index.json": info}, writes={"index.json": raw} if full else {},
                                    docs={"index.json": data}, tables={}, table_writes=set(), leaders={},
                                    leader_writes={}, rows={}, removed_rows=set(), stats={}, changes=changes,
                                    refresh=["index.json"] if not previous else [], remove=[], full=full)
                    saved = dict(meta=dict(version=VERSION, codes={"snapshot": "test"}), passed_rows={},
                                 passed_removed=set())
                    try:
                        return stage(out, self.contract, previous, result, fields, uid,
                                     now + timedelta(hours=delta), state, saved)
                    finally:
                        state.close()
            a = publish("a", 0, inputs)
            b = publish("b", 1, inputs)
            self.assertEqual(b["previous_update"], "a")
            self.assertTrue((out / a["snapshot"]["url"]).is_file())
            with self.assertRaises(ValueError):
                publish("broken", 2, {})
            self.assertEqual(load_state(out)[0], b)
            self.assertEqual(load_state(out)[1], {"index.json": data})
            publish("c", 26, inputs)
            self.assertFalse((out / a["snapshot"]["url"]).exists())
            self.assertTrue((out / b["snapshot"]["url"]).exists())
            e = publish("e", 27, inputs)
            self.assertEqual(load_state(out), (e, {"index.json": data}))
            publish("d", 24*100, inputs)
            self.assertFalse((out / "changes/a.json").exists())
            self.assertEqual(len(list(Path(tmp).glob(".v1-build-*"))), 2)

    def test_crc_combine(self):
        import zlib
        for a, b in ((b"", b"x"), (b"abc", b""), (b"hello ", b"world" * 1000), (bytes(range(256)) * 9, b"\0" * 70001)):
            self.assertEqual(crc32_combine(zlib.crc32(a), zlib.crc32(b), len(b)), zlib.crc32(a + b))

    def test_schema(self):
        with self.assertRaises(ValueError):
            self.contract.check("map", {"id": "M000001"})
        with self.assertRaises(ValueError):
            self.contract.check("performance", {"measurements": []})
