"""Integration checks against a generated site. Set TANUKI_V1 to its v1 directory."""
import http.client
import json
import os
import threading
import unittest
from functools import partial
from http.server import ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory

import rfc8785

from generator.common import digest, encode
from generator.storage import load_state
from generator.serve import Handler


class Preview(unittest.TestCase):
    def test_cache(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp) / "v1"
            folder.mkdir()
            (folder / "manifest.json").write_text("{}")
            server = ThreadingHTTPServer(("127.0.0.1", 0), partial(Handler, directory=tmp))
            thread = threading.Thread(target=server.serve_forever)
            thread.start()
            try:
                c = http.client.HTTPConnection(*server.server_address)
                c.request("GET", "/v1/manifest.json")
                response = c.getresponse()
                self.assertEqual(response.getheader("Access-Control-Allow-Origin"), "*")
                self.assertEqual(response.read(), b"{}")
                c.request("GET", "/v1/manifest.json", headers={"If-None-Match": response.getheader("ETag")})
                self.assertEqual(c.getresponse().status, 304)
                c.request("GET", "/v1/missing")
                self.assertEqual(c.getresponse().status, 404)
                c.close()
            finally:
                server.shutdown()
                server.server_close()
                thread.join()


@unittest.skipUnless(os.environ.get("TANUKI_V1"), "Set TANUKI_V1 to check a generated catalogue")
class Catalogue(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = Path(os.environ["TANUKI_V1"])
        cls.manifest, cls.files = load_state(cls.root)

    def test_snapshot(self):
        self.assertEqual(self.manifest["api_version"], "1.0.0")
        for name, data in self.files.items():
            self.assertEqual((self.root / name).read_bytes(), encode(data), name)
        changes = json.loads((self.root / "changes.json").read_text())
        self.assertEqual(self.manifest["update"], changes["updates"][0])

    def test_lookups(self):
        q = self.files["objects/O000004.json"]
        self.assertIn("M000001", q["_meta"]["operations"]["multiplication"])
        self.assertIn("M000001", q["_meta"]["maps"])
        for mid, domain, inst, proof, value in [
            ("M000001", "D000001", "M000001", "R000003", 8),
            ("M000015", "D000003", "M000015__n4", "R003551", 16),
        ]:
            bounds = self.files[f"maps/{mid}/bounds.json"]
            self.assertTrue(any(r["instance"] == inst and r["domain"] == domain and
                                r["exact"] == value and proof in r["lower_results"]
                                for r in bounds["intervals"]))
        self.assertIn("D000010", self.files["domains.json"]["D000005"]["_meta"]["belongs_to"])

    def test_joins(self):
        shards = self.files["index.json"]["collections"]
        ids = {key: info for shard in shards.values() for key, info in self.files[shard]["ids"].items()}
        self.assertEqual(self.files[shards["objects"]]["slugs"]["quaternions"], "O000004")
        self.assertFalse(any(f"R{number:06d}" in ids for number in range(10489, 10493)))
        for path, bounds in self.files.items():
            if not path.endswith("/bounds.json"):
                continue
            mid = bounds["map"]
            self.assertEqual(self.files[f"maps/{mid}.json"]["_meta"]["results"], bounds["results"])
            for result in bounds["results"]:
                self.assertIn(result["instance"], bounds["instances"])
            for row in bounds["intervals"]:
                self.assertEqual(row["parameters"], bounds["instances"][row["instance"]])
                for rid in row["lower_results"] + row["upper_results"]:
                    self.assertEqual(self.files[f"results/{rid}.json"]["map"], mid)
            pair = [dict(self.files[f"maps/{mid}/{name}.json"]) for name in ("kernels", "performance")]
            keys = [index.pop("selection_id") for index in pair]
            self.assertEqual(keys, [digest(rfc8785.dumps(pair))]*2)
            board = json.loads((self.root / f"maps/{mid}/leaders.json").read_bytes())
            self.assertEqual((mid, pair[0]["revision"], keys[0]),
                             (board["map"], board["revision"], board["selection_id"]))
            for row in pair[1]["measurements"]:
                self.assertIn(row["instance"], bounds["instances"])
            for impl in pair[0]["implementations"]:
                self.assertEqual(impl["parameters"], bounds["instances"][impl["instance"]])
                for k in impl["kernels"]:
                    self.assertIn(k["id"], ids)
                    self.assertEqual(self.files[f"kernels/{k['id']}.json"]["implementation"], impl["id"])
        if self.manifest["kernels_revision"]:
            candidates = self.files["maps/M000001/kernels.json"]["implementations"]
            self.assertTrue(any(k["id"] == "K000018" for m in candidates for k in m["kernels"]))
