"""Private publication state, kept beside the validation cache and never served.

The state describes the live tree: the digest of every file, the fingerprints
from which each record was derived, the compressed snapshot segments, the
recent updates and the paths that the last publication changed. A publication
compares fresh fingerprints with these rows, so it reads, validates and writes
only the outputs whose inputs or generating code changed. Like the database
checkpoint, the state is trusted build state. It is bound to one manifest, and
any mismatch makes the next publication rebuild from the verified snapshot.
"""
import ast
from dataclasses import dataclass
import hashlib
import importlib.metadata
import marshal
from pathlib import Path
import sqlite3
import zlib

from . import logstar
from .common import decode, digest, encode, inside, require

VERSION = 1


def fingerprint(*parts):
    """Digest JSON values in canonical form, for small values such as links and summaries."""
    return hashlib.blake2b(encode(list(parts)), digest_size=16).hexdigest()


def content(value):
    """Digest a record quickly without canonical JSON.

    Equal digests imply equal values. Equal values in a different key order can
    differ, which only costs a comparison with the published file.
    """
    try:
        raw = b"m" + marshal.dumps(value, 2)
    except ValueError:
        raw = b"j" + encode(value)
    return hashlib.blake2b(raw, digest_size=16).hexdigest()


def code_fingerprints(lint):
    """Digest the code behind each output kind, so that a code change regenerates only its outputs.

    Values computed afresh on every run need no entry here. The groups cover
    work that a publication reuses instead of repeating: record assembly,
    proof filtering, links, parsed programs, bounds, native candidates,
    leaderboards and the compressed snapshot.
    """
    generator = Path(__file__).resolve().parent
    tools = Path(lint.__file__).resolve().parent

    def files(base, *names):
        hashes = {name: digest((base / name).read_bytes()) for name in names}
        # logstar was invalid in every prior expression. Old link and bound
        # fingerprints stay valid. New records have their own input digests.
        if base == tools and hashes.get("expressions.py") == logstar.NEW_EXPR:
            hashes["expressions.py"] = logstar.OLD_EXPR
        return hashes

    def definitions(path, *names):
        # Read the source file rather than the live objects, which tests may replace.
        source = path.read_text(encoding="utf-8")
        return [ast.get_source_segment(source, node) for node in ast.parse(source).body
                if getattr(node, "name", None) in names]

    try:
        canonical = importlib.metadata.version("rfc8785")
    except importlib.metadata.PackageNotFoundError:
        import rfc8785
        canonical = digest(Path(rfc8785.__file__).read_bytes())
    common = files(generator, "common.py")
    groups = {
        "records": [files(generator, "publish.py", "catalogue.py", "additions.py")],
        "evidence": [files(generator, "catalogue.py"), files(tools, "publication.py")],
        "links": [files(generator, "catalogue.py"),
                  files(tools, "relationships.py", "assessments.py", "values.py", "expressions.py")],
        "programs": [files(generator, "catalogue.py"), files(tools, "circuits.py"),
                     definitions(Path(lint.__file__), "Loader", "load", "local_file", "program",
                                 "circuit_program")],
        "bounds": [files(generator, "bounds.py", "publish.py"),
                   files(tools, "checks.py", "expressions.py", "values.py")],
        "native": [files(generator, "native.py", "checks.py", "bounds.py", "publish.py"), canonical],
        "leaders": [files(generator, "leaders.py")],
        "schemas": [files(generator, "schemas.py"),
                    files(generator.parent / "schemas", *(p.name for p in sorted(
                        (generator.parent / "schemas").glob("*.schema.json"))))],
        "snapshot": [files(generator, "storage.py"), zlib.ZLIB_RUNTIME_VERSION],
    }
    return {name: fingerprint(VERSION, common, *parts) for name, parts in groups.items()}


def schema_fingerprints(schemas):
    """Digest each wire schema together with every schema that it references."""
    def refs(node, found):
        if isinstance(node, dict):
            for key, value in node.items():
                if key == "$ref" and isinstance(value, str) and ".schema.json" in value:
                    found.add(value.split(".schema.json")[0].rsplit("/", 1)[-1])
                refs(value, found)
        elif isinstance(node, list):
            for value in node:
                refs(value, found)
        return found

    direct = {name: refs(schema, set()) for name, schema in schemas.items()}
    result = {}
    for name in schemas:
        seen, queue = {name}, [name]
        while queue:
            for other in direct.get(queue.pop(), ()):
                if other in schemas and other not in seen:
                    seen.add(other)
                    queue.append(other)
        result[name] = fingerprint(*[[n, schemas[n]] for n in sorted(seen)])
    return result


@dataclass
class Output:
    kind: str
    sha256: str
    size: int
    schema: str | None = None
    sfp: str | None = None
    fp: str | None = None


@dataclass
class Row:
    kind: str
    locator: str | None
    retired: bool
    revision: int | None
    changed: str | None
    fp: str | None
    src: str | None
    body: str | None
    nav: str | None
    prog: str | None
    extra: str | None
    art: str | None


ROW_FIELDS = "kind locator retired revision changed fp src body nav prog extra art".split()


class State:
    """One SQLite file per output path. Writes stay in one transaction until commit()."""

    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.path, isolation_level=None, timeout=120)
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
            CREATE TABLE IF NOT EXISTS outputs (path TEXT PRIMARY KEY, kind TEXT, sha256 TEXT,
                size INTEGER, schema TEXT, sfp TEXT, fp TEXT);
            CREATE TABLE IF NOT EXISTS records (ident TEXT PRIMARY KEY, kind TEXT, locator TEXT,
                retired INTEGER, revision INTEGER, changed TEXT, fp TEXT, src TEXT, body TEXT, nav TEXT,
                prog TEXT, extra TEXT, art TEXT);
            CREATE TABLE IF NOT EXISTS passed (verification TEXT PRIMARY KEY, key TEXT, targets TEXT);
            CREATE TABLE IF NOT EXISTS segments (seq INTEGER PRIMARY KEY, ident TEXT, offset INTEGER,
                length INTEGER, crc INTEGER, size INTEGER, digest TEXT);
            CREATE TABLE IF NOT EXISTS history (update_id TEXT PRIMARY KEY, generated_at TEXT);
            CREATE TABLE IF NOT EXISTS delta (path TEXT PRIMARY KEY);
        """)
        self.meta = {k: decode(v.encode()) for k, v in self.db.execute("SELECT key, value FROM meta")}

    def close(self):
        self.rollback()
        self.db.close()

    def bound_to(self, manifest):
        """True when the rows describe the publication of this manifest."""
        return (bool(manifest) and self.meta.get("version") == VERSION
                and self.meta.get("manifest") == digest(encode(manifest)))

    def outputs(self):
        return {p: Output(*rest) for p, *rest in self.db.execute(
            "SELECT path, kind, sha256, size, schema, sfp, fp FROM outputs")}

    def records(self):
        return {ident: Row(kind, locator, bool(retired), *rest) for ident, kind, locator, retired, *rest
                in self.db.execute("SELECT ident, " + ", ".join(ROW_FIELDS) + " FROM records")}

    def passed(self):
        return {v: (key, decode(targets.encode())) for v, key, targets in self.db.execute(
            "SELECT verification, key, targets FROM passed")}

    def segments(self):
        return list(self.db.execute("SELECT ident, offset, length, crc, size, digest FROM segments ORDER BY seq"))

    def history(self):
        return dict(self.db.execute("SELECT update_id, generated_at FROM history"))

    def delta(self):
        return {p for (p,) in self.db.execute("SELECT path FROM delta")}

    def set_meta(self, key, value):
        self.meta[key] = value
        self.db.execute("INSERT OR REPLACE INTO meta VALUES (?, ?)", (key, encode(value).decode()))

    def begin(self):
        self.db.execute("BEGIN IMMEDIATE")

    def commit(self):
        self.db.execute("COMMIT")

    def rollback(self):
        if self.db.in_transaction:
            self.db.execute("ROLLBACK")

    def reset(self):
        """Forget everything before recording a publication that rebuilt the whole tree."""
        for table in ("outputs", "records", "passed", "segments", "history", "delta"):
            self.db.execute(f"DELETE FROM {table}")

    def put_outputs(self, rows, removed=()):
        self.db.executemany("INSERT OR REPLACE INTO outputs VALUES (?,?,?,?,?,?,?)",
                            ((p, o.kind, o.sha256, o.size, o.schema, o.sfp, o.fp) for p, o in rows.items()))
        self.db.executemany("DELETE FROM outputs WHERE path=?", ((p,) for p in removed))

    def put_records(self, rows, removed=()):
        self.db.executemany("INSERT OR REPLACE INTO records VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                            ((i, *(getattr(r, f) for f in ROW_FIELDS)) for i, r in rows.items()))
        self.db.executemany("DELETE FROM records WHERE ident=?", ((i,) for i in removed))

    def put_passed(self, rows, removed=()):
        self.db.executemany("INSERT OR REPLACE INTO passed VALUES (?,?,?)",
                            ((v, key, encode(targets).decode()) for v, (key, targets) in rows.items()))
        self.db.executemany("DELETE FROM passed WHERE verification=?", ((v,) for v in removed))

    def put_segments(self, rows):
        self.db.execute("DELETE FROM segments")
        self.db.executemany("INSERT INTO segments VALUES (?,?,?,?,?,?,?)",
                            ((i, *row) for i, row in enumerate(rows)))

    def put_history(self, rows, removed=()):
        self.db.executemany("INSERT OR REPLACE INTO history VALUES (?,?)", rows.items())
        self.db.executemany("DELETE FROM history WHERE update_id=?", ((u,) for u in removed))

    def put_delta(self, paths):
        self.db.execute("DELETE FROM delta")
        self.db.executemany("INSERT INTO delta VALUES (?)", ((p,) for p in sorted(paths)))


class Prior:
    """The previous publication, read lazily from the live tree or held in memory after an audit.

    Lazy reads check each file against its recorded digest, so a damaged copy
    stops the build instead of propagating.
    """

    def __init__(self, root=None, outputs=None, rows=None, files=None, records=None):
        self.root = root
        self.files = files
        self.output = outputs if outputs is not None else {}
        self.rows = rows if rows is not None else {}
        self.docs = records
        self.cache = {}

    @classmethod
    def from_snapshot(cls, root, files, records):
        return cls(root=root, files=files, records=records)

    def exists(self, path):
        return path in self.files if self.files is not None else path in self.output

    def paths(self, prefix=""):
        source = self.files if self.files is not None else self.output
        return [p for p in source if p.startswith(prefix)]

    def get(self, path, verify=True):
        """Decode one published file. Leaderboards change between publications, so skip their check."""
        if self.files is not None and path in self.files:
            return self.files[path]
        if path not in self.cache:
            raw = inside(self.root, path).read_bytes()
            info = self.output.get(path)
            require(not verify or info is None or (len(raw) == info.size and digest(raw) == info.sha256),
                    f"Published file differs from the publication state: {path}")
            self.cache[path] = decode(raw)
        return self.cache[path]

    def record(self, ident):
        """The published document of a record, found through its locator."""
        if self.docs is not None:
            return self.docs.get(ident)
        row = self.rows.get(ident)
        if not row or not row.locator:
            return None
        path, _, inner = row.locator.partition("#")
        doc = self.get(path)
        for part in inner.split("/") if inner else ():
            doc = doc[part]
        return doc
