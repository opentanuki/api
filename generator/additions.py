"""Strict publication adapter for database batch protocol 2.

The general database CLI permits edits and rechecks their readers even in
append-only mode. Production may only extend its trusted checkpoint.
"""
from contextlib import closing
import json
import sqlite3

from .common import digest, require


def validate_additions(root, cache, lint):
    from tools import checks, incremental as inc
    from tools.catalogue import _target_ids

    require(lint.BATCH_PROTOCOL == inc.PROTOCOL == 2, "Review the database batch protocol")
    require(cache.is_file() and not cache.is_relative_to(root), "Missing private validation checkpoint")

    class Additions(inc.Batch):
        def evict(self, paths):
            # Called before loading changed files and again before loading their readers.
            require(not any(path in paths for key, (_, path) in self.sources.items() if key not in self.added),
                    "Existing entries cannot be edited, removed or rechecked in an append")
            return {}

        def readers(self, items, root):
            # check_external records a scan over all verifications. Only a newly
            # passed local run for that target and formalization can contradict
            # an existing external citation. Check this on the incoming edge.
            scan = ("scan", "V")
            if scan in items:
                external = super().readers({scan}, root)
                for key in self.added:
                    if self.sources[key][0] != "verification":
                        continue
                    row = self.records[key]
                    for target in external.intersection(_target_ids(row)):
                        if checks.has_passed_run(row, target, "opentanuki"):
                            require(all(c["reference"] != row["source"]["reference"]
                                        for c in checks.marked_external(self.records[target])),
                                    f"{key} contradicts an external proof on {target}")
            return super().readers(items - {scan}, root)

    with closing(sqlite3.connect(cache, timeout=120)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        state = db.execute("SELECT rules, token, inventory, warnings FROM audit").fetchone()
        policy = inc.rules()
        require(state and state[0] == policy, "No compatible checkpoint for an incremental run")
        files = inc.inventory(root)
        token = digest(json.dumps([policy, files], sort_keys=True).encode())
        batch = Additions(cache=cache, root=root, policy=policy, files=files, token=token)
        inc.baseline(db, batch, state)
        require(batch.previous, "Global inputs changed. An explicit audit is required")
        if batch.previous == token:
            return batch
        batch.db = db
        try:
            _, batch.errors, batch.warnings = lint.check_batch(root, batch=batch)
        finally:
            batch.db = None
        require(batch.previous and not batch.escalate and not batch.evicted, "Unsafe append")
        if not batch.errors:
            require(policy == inc.rules() and files == inc.inventory(root), "Inputs changed during validation")
            inc.store(db, batch)
            batch.saved = True
        return batch
