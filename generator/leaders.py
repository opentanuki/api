"""Small, independently published leaderboards for exact benchmark profiles."""
from .common import digest, encode, require


def empty(kernels):
    return {**{k: kernels[k] for k in ("map", "revision", "selection_id")},
            "profiles": {}, "reference": None}


def candidates(kernels):
    return {k["id"]: (impl, k) for impl in kernels["implementations"] for k in impl["kernels"]}


def challenge(leaders, key, score, pick):
    """One comparison per available statistic, independent of the candidate count."""
    previous = leaders.get(key)
    candidate = dict(pick, score=score)

    def order(item):
        return item["score"], item["kernel"], item["artifact"], item["benchmark"]

    if previous is None or order(candidate) < order(previous):
        leaders[key] = candidate


def add(board, row, impl, kernel):
    """Only call after checking the measurement against the published export."""
    timing = row.get("timing") or {}
    stability = row.get("stability") or {}
    median = timing.get("median_ns_per_element")
    maximum = stability.get("maximum")
    dedicated = (row["protocol"] == "dedicated" or row["protocol"].startswith("dedicated/"))
    timed = dedicated and row.get("run_kind", "dedicated") == "dedicated" and median is not None and median > 0
    accurate = maximum is not None and stability["undefined"] == 0
    if not (timed or accurate):
        return
    profile = {k: row[k] for k in ("instance", "platform", "dtype", "layout", "batch_size",
                                    "protocol", "workload")}
    profile.update({k: impl[k] for k in ("domain", "basis", "input_dimensions", "output_dimension",
                                         "conditions")})
    key = digest(encode(profile))
    leaders = board["profiles"].setdefault(key, dict(profile=profile, leaders={}))["leaders"]
    pick = dict(algorithm=impl["algorithm"], circuit=impl["circuit"], implementation=impl["id"],
                kernel=kernel["id"], backend=kernel["backend"], artifact=row["artifact"],
                benchmark=row["benchmark"])
    if timed:
        challenge(leaders, "fastest", median, pick)
    if accurate:
        metrics = leaders.setdefault("most_accurate", {})
        challenge(metrics.setdefault(stability["metric"], {}), stability["normalization"], maximum, pick)


def select(board, strategy, *, profile_id=None, metric=None, normalization=None, reference=False):
    """Resolve an exact winner, without guessing a profile or relaxing a constraint."""
    tag = strategy.replace("-", "_")
    require(tag in ("fastest", "most_accurate"), "Unknown leaderboard strategy")
    if reference:
        require(profile_id is None and metric is None and normalization is None,
                "The website reference has its own fixed profile")
        entry = board["reference"]
    else:
        require(profile_id is not None, "Select an exact profile")
        entry = board["profiles"].get(profile_id)
    pick = entry and entry["leaders"].get(tag)
    if tag == "most_accurate" and not reference:
        require(metric and normalization, "Specify the error metric and normalization")
        pick = (pick or {}).get(metric, {}).get(normalization)
    if not pick:
        raise LookupError("No matching measured leader")
    return pick


def project(kernels, rows, previous=None):
    """Rebind a trusted projection on append. Rebuild from all rows on invalidation."""
    board = empty(kernels)
    if previous:
        board.update(profiles=previous["profiles"], reference=previous["reference"])
    if rows:
        index = candidates(kernels)
        for row in rows:
            add(board, row, *index[row["kernel"]])
    return board
