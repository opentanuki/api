"""Join available native builds and reports without executing downloaded code."""
from base64 import b64decode
from collections import defaultdict
import math
import re

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from .checks import ORIGIN, release_rows
from .bounds import instance, specialization
from .common import decode, digest, encode, inside, pinned, require


def verify(envelope, trust, contract):
    contract.check("envelope", envelope)
    key = envelope["key_id"]
    require(key in trust["keys"] and key not in trust["revocations"]["keys"], "Untrusted signing key")
    raw = b64decode(envelope["payload"], validate=True)
    public = Ed25519PublicKey.from_public_bytes(b64decode(trust["keys"][key], validate=True))
    public.verify(b64decode(envelope["signature"], validate=True), raw)
    d = contract.check("descriptor", decode(raw.decode("utf-8")))
    require(pinned(d["source_revision"]) and d["exports"], "Missing pinned source or exports")
    require(re.fullmatch(r"https://github\.com/opentanuki/kernels/releases/download/[\w.+-]+/[\w.+-]+",
                         d["url"]) or (d["format"] == "so" and d["url"] == ORIGIN + d["sha256"] + ".so"),
            "Unapproved artifact location")
    return d


def check_profile(row, artifact):
    require(all(row["platform"][k] == artifact[k] for k in ("os", "architecture"))
            and isinstance(row["platform"]["cpu"], str) and row["platform"]["cpu"]
            and row["workload"] and isinstance(row["protocol"], str) and row["protocol"]
            and type(row["batch_size"]) is int and row["batch_size"] > 0,
            "Incompatible benchmark profile")


def measurements(row):
    require(row.get("timing") or row.get("stability"), "Empty measurement")
    for key, fields in (("timing", ["mean_ns_per_element", "median_ns_per_element"]),
                        ("stability", ["mean", "maximum", "p99"])):
        stats = row.get(key)
        if stats is None:
            continue
        require(type(stats["samples"]) is int and stats["samples"] > 0, "Missing samples")
        for field in fields:
            v = stats[field]
            require(v is None or (type(v) in (float, int) and math.isfinite(v) and v >= 0),
                    f"Invalid {field}")
        if key == "stability":
            require(all(isinstance(stats[k], str) and stats[k] for k in ("metric", "normalization"))
                    and type(stats["undefined"]) is int and
                    0 <= stats["undefined"] <= stats["samples"], "Missing accuracy metadata")


class Native:
    def __init__(self, manifests=(), inventory=None, trust=None, folder=None):
        self.manifests = dict(manifests)
        self.trust = trust or {"keys": {}, "revocations": {"keys": [], "artifacts": []}}
        self.inventory = dict(inventory or {})
        self.folder = folder
        self.by_kernel = defaultdict(list)
        self.rows = defaultdict(list)
        self.delta = defaultdict(list)
        self.prior = None
        self.touched = set()
        self.unbound = set()
        self.assets = {}
        self.restored = set()
        self.candidates = {}
        self.append_only = False

    def checkpoint(self, plan, receipt, previous, inputs, old, append_only):
        """Only a trusted, prefix-preserving inventory can reuse signed exports and reports."""
        data = receipt[1]
        saved = data.get("inventory", {})
        fields = ("artifacts", "reports", "reviewed_guarantees")
        counts = {k: len(self.inventory[k]) for k in fields if k in self.inventory}
        data["inventory"] = dict(counts=counts, unbound=[])
        if not plan:
            return
        before = saved.get("counts", {})
        prefix = {k: v for k, v in self.inventory.items() if k not in fields}
        prefix.update({k: self.inventory[k][:n] for k, n in before.items() if k in self.inventory})
        reusable = (plan.registry_append and inputs["trust_revision"] == previous["trust_revision"]
                    and saved and (digest(encode(prefix)) if prefix else None) == previous["native_index"])
        require(reusable or not append_only, "Native inputs changed outside the append batch")
        if reusable:
            self.prior = old
            self.append_only = append_only
            self.unbound.update(saved["unbound"])
            for k in ("artifacts", "reports"):
                self.inventory[k] = self.inventory.get(k, [])[before.get(k, 0):]

    def restore(self, mid, live, published, available):
        """Read only the affected map. Other maps keep their candidate files and kernel links."""
        base = f"maps/{mid}/"
        if self.prior is None or mid in self.restored or not self.prior.exists(base + "kernels.json"):
            return
        self.restored.add(mid)
        self.rows[mid].extend(self.prior.get(base + "performance.json")["measurements"])
        for impl in self.prior.get(base + "kernels.json")["implementations"]:
            if self.append_only:
                self.candidates[impl["id"]] = impl
            for kernel in impl["kernels"]:
                kid, items = kernel["id"], kernel["artifacts"]
                self.by_kernel[kid].extend(items)
                live[kid]["_meta"]["artifacts"] = [a["sha256"] for a in items]
                for a in items:
                    sha = a["sha256"]
                    published.setdefault(sha, a)
                    available.update((kid, sha, t, f) for t in a["data_types"] for f in a["layouts"])

    def instance_for(self, live, m):
        if m["id"] in self.candidates:
            return self.candidates[m["id"]]["instance"]
        return instance(m["map"], specialization(live[m["map"]], params(live, m)))

    def attach(self, live, emit, contract):
        published = {}
        available = set()
        if self.prior is not None:
            for mid in self.touched:
                self.restore(mid, live, published, available)
        revoked = self.trust["revocations"]
        for item in self.inventory.get("artifacts", []):
            env = item["envelope"]
            if env["key_id"] in revoked["keys"]:
                continue
            d = verify(env, self.trust, contract)
            sha = d["sha256"]
            if sha in revoked["artifacts"]:
                continue
            raw = inside(self.folder, item["file"]).read_bytes()
            require(len(raw) == d["size_bytes"] and digest(raw) == sha, "Wrong artifact bytes")
            require(sha not in self.unbound, "Previously unbound measurements require a full rebuild")
            require(sha not in published and not (self.prior and self.prior.exists(f"artifacts/{sha}.json")),
                    "Duplicate artifact")
            if d["url"] == ORIGIN + sha + ".so":
                self.assets[f"binaries/{sha}.so"] = (raw, sha)
            published[sha] = d
            emit(f"artifacts/{sha}.json", "envelope", env)
            for e in d["exports"]:
                kid = e["kernel"]
                self.touched.add(e["map"])
                self.restore(e["map"], live, published, available)
                k = live[kid]
                impl = live[k["implementation"]]
                m = self.manifests[impl["id"]]
                require(all(e[f] == m[f] for f in ("map", "algorithm", "circuit")) and
                        e["implementation"] == m["id"] and d["abi_version"] == m["abi_version"] == k["abi_version"]
                        and k["architecture"] in ("generic", d["architecture"])
                        and sorted(e["requires"]) == sorted(k.get("instruction_sets", []))
                        and e["dtype"] in k["data_types"] and e["layout"] in layouts(m)
                        and pinned(k["source"].get("revision"))
                        and k["source"]["revision"] == d["source_revision"], f"Invalid export for {kid}")
                symbol = m["symbols"][e["dtype"]] + ("_planar" if e["layout"] == "planar" else "")
                require(e["symbol"] == symbol, f"Unknown symbol for {kid}")
                available.add((kid, sha, e["dtype"], e["layout"]))
                if sha not in k["_meta"]["artifacts"]:
                    k["_meta"]["artifacts"].append(sha)
                    k["_meta"]["artifacts"].sort()
                    targets = [x for x in d["exports"] if x["kernel"] == kid]
                    types = sorted({x["dtype"] for x in targets})
                    formats = sorted({x["layout"] for x in targets})
                    require(all(any(x["dtype"] == t and x["layout"] == f for x in targets)
                                for t in types for f in formats), "Incomplete export matrix")
                    platform = {x: d[x] for x in ("os", "architecture", "abi_version", "libc",
                                                  "minimum_libc", "runtime") if x in d}
                    self.by_kernel[kid].append(dict(platform, sha256=sha, layouts=formats, data_types=types))
            if "check" in item:
                check = item["check"]
                source = inside(self.folder, check["file"]).read_bytes()
                require(digest(source) == check["sha256"], "Corrupt release check")
                report = decode(source)
                require(report["artifact"] == sha, "Check covers different library bytes")
                path = f"checks/{check['sha256']}.json"
                self.assets[path] = (source, check["sha256"])
                for row in release_rows(d, report, path):
                    m = self.manifests[live[row["kernel"]]["implementation"]]
                    measurements(row)
                    row["instance"] = self.instance_for(live, m)
                    self.rows[m["map"]].append(row)
                    self.delta[m["map"]].append(row)
        for report in self.inventory.get("reports", []):
            raw = inside(self.folder, report["file"]).read_bytes()
            require(digest(raw) == report["sha256"], "Report digest mismatch")
            for row in decode(raw):
                kid, sha = row["kernel"], row["artifact"]
                if self.prior and kid in live:
                    self.restore(self.manifests[live[kid]["implementation"]]["map"], live, published, available)
                if sha not in published:
                    require(not self.prior or not self.prior.exists(f"artifacts/{sha}.json"),
                            "Unmatched measurement")
                    self.unbound.add(sha)
                    continue
                require((kid, sha, row["dtype"], row["layout"]) in available, "Unmatched measurement")
                k = live[kid]
                m = self.manifests[k["implementation"]]
                b = live[row["benchmark"]]
                require(b["map"] == m["map"] and row["benchmark"] in k["_meta"].get("benchmarks", []),
                        "Benchmark does not cover this kernel")
                check_profile(row, published[sha])
                measurements(row)
                for guarantee in row.get("guarantees", []):
                    proof = live[guarantee["proof"]]
                    require(proof["id"].startswith("R") and proof["map"] == m["map"]
                            and guarantee["scope"] == {"kernel": kid, "artifact": sha, "dtype": row["dtype"]}
                            and guarantee in self.inventory.get("reviewed_guarantees", []),
                            "Unreviewed guarantee")
                row["instance"] = self.instance_for(live, m)
                self.rows[m["map"]].append(row)
                self.delta[m["map"]].append(row)

    def for_map(self, mapping, live):
        candidates = []
        for key in mapping["_meta"]["implementations"]:
            if key not in self.manifests:
                continue
            if key in self.candidates:
                # Only the linked circuit revision or appended binaries can
                # change on an existing candidate in an append-only batch.
                old = self.candidates[key]
                revision = live[old["circuit"]]["_meta"]["revision"]
                kernels = [dict(k, artifacts=sorted(self.by_kernel[k["id"]], key=lambda x: x["sha256"]))
                           for k in old["kernels"]]
                candidates.append(dict(old, circuit_revision=revision, kernels=kernels))
                continue
            m = self.manifests[key]
            c, a = live[m["circuit"]], live[m["algorithm"]]
            bindings = params(live, m)
            fixed = specialization(mapping, bindings)
            domain = c.get("domain", a.get("domain", bindings.get(mapping.get("base_ring"))))
            require(not m.get("placeholder_references") and m["map"] == mapping["id"] and
                    len(m["input_dimensions"]) == len(mapping["inputs"]), f"Invalid manifest {key}")
            conditions = {k: m[k] for k in ("nonvanishing", "input_domain", "fallback") if k in m}
            conditions["assumptions"] = a.get("assumptions", []) + c.get("assumptions", [])
            for field in ("nonvanishing", "input_domain"):
                if field in c:
                    conditions[field] = c[field]
            kernels = []
            for backend, variant in sorted(m["variants"].items()):
                kid = variant["kernel"]
                require(live[kid]["abi_version"] == m["abi_version"], f"Wrong ABI for {kid}")
                kernels.append(dict(id=kid, backend=backend, architecture=variant["architecture"],
                                    requires=variant["requires"], fused_multiply_add=variant["fused_multiply_add"],
                                    artifacts=sorted(self.by_kernel[kid], key=lambda x: x["sha256"])))
            candidates.append(dict(id=key, slug=live[key]["slug"], algorithm=a["id"], circuit=c["id"],
                                   circuit_revision=c["_meta"]["revision"], parameters=fixed,
                                   domain=domain, basis=m.get("basis"),
                                   input_dimensions=m["input_dimensions"], output_dimension=m["output_dimension"],
                                   layouts=layouts(m), data_types=sorted(m["symbols"]), kernels=kernels,
                                   conditions=conditions, batched=m["batched"], default=m.get("default", False),
                                   instance=instance(mapping["id"], fixed)))
        return candidates, sorted(self.rows[mapping["id"]], key=encode)


def params(live, manifest):
    fixed = {}
    for source in (live[manifest["algorithm"]], live[manifest["circuit"]], manifest):
        for name, value in source.get("parameters", {}).items():
            # Circuit literal wrappers are part of the public instance key.
            # The kernel registry writes the same string without its wrapper.
            expected = fixed.setdefault(name, value)
            if source is manifest and isinstance(value, str) and expected == {"literal": value}:
                continue
            require(type(expected) is type(value) and expected == value,
                    f"Conflicting {name} on {manifest['id']}")
    return fixed


def layouts(m):
    return [m["layout"]] + (["planar"] if m.get("planar") else [])
