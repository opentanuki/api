"""Publish a plain dictionary of files through the incremental staging path, for tests."""
from generator.common import digest, encode
from generator.publish import Result, leaderboards
from generator.state import VERSION, Output, Prior, State
from generator.storage import load_state, locked, stage


def publish_files(out, contract, files, inputs, uid, now, state_path, leader_delta=None, signer=None):
    """Stage `files` as the whole snapshot. Without a matching state the publication is an audit."""
    with locked(out):
        state = State(state_path)
        previous, old = load_state(out)
        full = not state.bound_to(previous)
        prior = (Prior.from_snapshot(out.resolve() if out.exists() else None, old, {}) if full
                 else Prior(out.resolve(), state.outputs(), {}))
        outputs, writes = {}, {}
        for path, data in files.items():
            raw = encode(data)
            outputs[path] = Output("file", digest(raw), len(raw))
            before = None if full else prior.output.get(path)
            if before is None or before.sha256 != outputs[path].sha256:
                writes[path] = raw
        boards, fresh = leaderboards(outputs, writes, files, prior, contract, leader_delta,
                                     full or leader_delta is None)
        refresh = sorted(p for p in writes if full is False or old.get(p) != files[p])
        result = Result(outputs=outputs, writes=writes, docs=files, tables={}, table_writes=set(),
                        leaders=boards, leader_writes=fresh, rows={}, removed_rows=set(), stats={},
                        changes=dict(added=[], changed=[], retired=[]), refresh=refresh,
                        remove=sorted(old.keys() - files.keys()) if full else [], full=full)
        saved = dict(meta=dict(version=VERSION, codes={"snapshot": "test"}), passed_rows={}, passed_removed=set())
        try:
            return stage(out, contract, previous, result, inputs, uid, now, state, saved, signer=signer)
        finally:
            state.close()
