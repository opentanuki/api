"""One reviewed transition of the private v1 checkpoint, never a general edit mode."""
from contextlib import closing
from hashlib import sha256
import json
import sqlite3
import subprocess
import sys

from .common import decode, digest, require

BASE = "b96e0511ff3a4683e8a64c39ed0912d85afb3d64"
TARGET = "c901494c3934e8e8c4db33e41bd3c45779c5688f"
OLD_EXPR = "ed8525f14e5d78b227500e3bfc3db7aefce0962568e3ff35a3a87bb514834349"
NEW_EXPR = "4f9751a09dafec6433450bda46b44425e54b854acb07ea2982832c79a8968d94"
REFERENCE = "P000800"
NEW = dict(zip((f"R{i:06}" for i in range(23108, 23115)),
               ("M001251", "M000013", "M000014", "M001252", "M001262", "M000013", "M000014"),
               strict=True))
EDITED = set(NEW.values()) | {REFERENCE} | {f"R{i:06}" for i in range(17778, 17786)}
CHANGED = EDITED | NEW.keys()


def applies(base, target):
    return (base, target) == (BASE, TARGET)


def policy(inc, root, expressions):
    """Reproduce protocol 2's rules digest, substituting only the reviewed parser."""
    versions = [inc.version(p) for p in ("PyYAML", "jsonschema", "referencing")]
    h = sha256(json.dumps([inc.SCHEMAS, sys.version, *versions], sort_keys=True).encode())
    for path in [root / "tools" / f"{name}.py" for name in inc.closure()] + [root / "vocabulary/terms.yml"]:
        h.update(path.name.encode())
        h.update(expressions if path.name == "expressions.py" else path.read_bytes())
    return h.hexdigest()


def transition(root, inc, state, files):
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=root)

    require(git("rev-parse", "HEAD^", "HEAD").decode().splitlines() == [BASE, TARGET],
            "Wrong logstar checkout or parent")
    old = git("show", BASE + ":tools/expressions.py")
    new = (root / "tools/expressions.py").read_bytes()
    require((digest(old), digest(new)) == (OLD_EXPR, NEW_EXPR), "Unreviewed expression code")
    current = inc.rules()
    require(state and state[0] == policy(inc, root, old) and current == policy(inc, root, new),
            "Incompatible logstar validation rules")
    # Match both sides of the inventory delta to Git before allowing any record reads.
    expected = json.loads(state[2])
    for line in git("diff", "--raw", "--no-abbrev", "--no-renames", BASE, TARGET).decode().splitlines():
        meta, name = line.split("\t")
        if "__pycache__" in name.split("/"):  # excluded by protocol 2
            continue
        _, _, before, after, status = meta.split()
        require(status in ("A", "M") and expected.get(name) == (None if status == "A" else "git:" + before),
                f"Unexpected logstar baseline for {name}")
        expected[name] = "git:" + after
    require(expected == files, "Unreviewed logstar inventory change")
    return current


class Migration:
    """Only the pinned delta can opt into this narrow reader policy."""
    def readers(self, items, root):
        # Assessments and citations do not change map semantics. The revision
        # of P000800 and its affected formalizations move together in TARGET.
        return set()


def migrate(root, cache, lint):
    from tools import incremental as inc

    class Delta(Migration, inc.Batch):
        pass

    require(lint.BATCH_PROTOCOL == inc.PROTOCOL == 2, "Review the database batch protocol")
    require(cache and cache.is_file() and not cache.is_relative_to(root), "Missing logstar checkpoint")
    with closing(sqlite3.connect(cache, timeout=120)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        state = db.execute("SELECT rules, token, inventory, warnings FROM audit").fetchone()
        files = inc.inventory(root)
        current = transition(root, inc, state, files)
        token = digest(json.dumps([current, files], sort_keys=True).encode())
        batch = Delta(cache=cache, root=root, policy=current, files=files, token=token)
        batch.previous_policy = state[0]
        inc.baseline(db, batch, state)
        require(batch.previous and EDITED <= batch.records.keys() and NEW.keys().isdisjoint(batch.records),
                "Unexpected logstar checkpoint records")
        batch.db = db
        try:
            _, batch.errors, batch.warnings = lint.check_batch(root, batch=batch)
        finally:
            batch.db = None
        require(not batch.errors, "\n".join(batch.errors[:30]))
        require(not batch.escalate and batch.evicted == EDITED and batch.added == CHANGED,
                "Unexpected logstar validation scope")
        require(current == inc.rules() and files == inc.inventory(root), "Inputs changed during validation")
        inc.store(db, batch)
        batch.saved = True
    print(f"Validated {len(batch.added)} records, reused {len(batch.records) - len(batch.added)} "
          f"(logstar: {len(NEW)} new, {len(EDITED)} edited)", flush=True)
    return batch


def verify(out):
    """Fail before publication if selection or indexing dropped a new result."""
    index = decode((out / "index/results.json").read_bytes())["ids"]
    for key, mid in NEW.items():
        record = decode((out / f"results/{key}.json").read_bytes())
        mapping = decode((out / f"maps/{mid}.json").read_bytes())
        bounds = decode((out / f"maps/{mid}/bounds.json").read_bytes())
        require(record["id"] == key and record["map"] == mid and key in index and "status" not in index[key]
                and any(r["id"] == key for r in mapping["_meta"]["results"])
                and any(r["id"] == key for r in bounds["results"]), f"Missing logstar result {key}")
    print("Verified v1 results, index, maps and bounds:", ", ".join(NEW), flush=True)
