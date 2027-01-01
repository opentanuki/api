"""Normalize release checks performed on the exact library being published."""
import math
from .common import require

RELEASES = "https://github.com/opentanuki/api/releases/download/"


def release_rows(d, report, path):
    """Relative error is measured on nonzero reference outputs only.

    The full check still includes zeros and reports the count separately.
    Each backend is compared with scalar by the kernel harness. When a fused
    result differs, the harness records a separate distribution for it.
    """
    require(report["commit"] == d["source_revision"] and report["machine"] == d["architecture"]
            and report["scalar_agreement"] is True and report["samples"] == 512 and report["seed"] == 44
            and len(report["implementations"]) == 1, "Unmatched release check")
    (slug, method), = report["implementations"].items()
    platform = dict(os=d["os"], architecture=d["architecture"], cpu=report["platform"])
    for export in d["exports"]:
        if export["layout"] != "row-major":
            continue
        backend, = [b for b in method["backends"] if method["kernels"].get(b) == export["kernel"]]
        require(method["id"] == export["implementation"] and export["dtype"] in method["precisions"],
                "Wrong implementation in release check")
        values = []
        for g in report["groups"]:
            if g["dtype"] != export["dtype"]:
                continue
            name = slug + "@fused" if method["fused_multiply_add"][backend] else slug
            stats = g["methods"].get(name, g["methods"][slug])["relative"]
            n = stats["count"]
            require(0 <= n == g["cases"] - g["zero_products"], "Incomplete release check")
            if n:
                require(all(math.isfinite(stats[k]) and stats[k] >= 0 for k in ("mean", "max")),
                        "Invalid error in release check")
                values.append((n, stats))
        count = sum(n for n, _ in values)
        if not count:
            continue
        yield dict(kernel=export["kernel"], artifact=d["sha256"], dtype=export["dtype"],
                   layout=export["layout"], platform=platform, benchmark=path, batch_size=1,
                   protocol="release-stability", workload="nonzero-reference/seed-44/samples-512",
                   stability=dict(samples=count, undefined=0, metric="relative-l2", normalization="l2",
                                  mean=math.fsum(n * s["mean"] for n, s in values) / count,
                                  maximum=max(s["max"] for _, s in values), p99=None))
