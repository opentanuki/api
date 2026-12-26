"""Shared serialization and path checks."""
import hashlib
import json
import re


def require(test, message):
    if not test:
        raise ValueError(message)


def unique(pairs):
    data = dict(pairs)
    require(len(data) == len(pairs), "Duplicate JSON field")
    return data


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                      allow_nan=False).encode()


def decode(raw):
    value = json.loads(raw, object_pairs_hook=unique)
    encode(value)
    return value


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def pinned(value):
    return isinstance(value, str) and bool(re.fullmatch("[0-9a-f]{40}", value))


def inside(root, name):
    path = (root / name).resolve()
    require(path.is_relative_to(root.resolve()) and path.is_file(), f"Missing or unsafe file: {name}")
    return path
