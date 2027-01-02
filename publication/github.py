"""GitHub Releases transport for immutable native batches and a rolling v1 checkpoint."""
from base64 import b64decode
from datetime import datetime, timedelta, timezone
from hashlib import file_digest
import os
import re
import subprocess

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from generator import logstar
from generator.common import decode, encode, inside, pinned, require
from .publisher import KEY_ID, REPOS
from .queue import check_limit

REPO = "opentanuki/api"
STATE = "v1-publication-state"
PUBLIC_KEY = "sefSnLa2Xz2E1UZfVhszDkqImPwthkZKqYBNT/u8Tpc="
PREFIX = r"[0-9]{12}-[0-9a-f]{32}"


def gh(*args):
    return subprocess.check_output(["gh", *map(str, args)], text=True).strip()


def release(tag, *args):
    return gh("release", *args[:1], tag, "--repo", REPO, *args[1:])


def info(tag):
    return decode(gh("api", f"repos/{REPO}/releases/tags/{tag}"))


def assets(tag):
    value = info(tag)
    require(not value["draft"] and value["tag_name"] == tag, "Unexpected release")
    rows = value["assets"]
    if len(rows) >= 30:
        pages = decode(gh("api", "--paginate", "--slurp",
                          f"repos/{REPO}/releases/{value['id']}/assets?per_page=100"))
        rows = [item for page in pages for item in page]
    return {a["name"]: a for a in rows if a["state"] == "uploaded"}


def verify(files, remote):
    for file in files:
        entry = remote[file.name]
        with file.open("rb") as f:
            expected = "sha256:" + file_digest(f, "sha256").hexdigest()
        require(entry["size"] == file.stat().st_size and entry["digest"] == expected,
                "Asset upload verification failed: " + file.name)


def create(tag, title, *files):
    release(tag, "create", "--prerelease", "--latest=false", "--target", os.environ["GITHUB_SHA"],
            "--title", title, "--notes", title, *files)
    verify(files, assets(tag))


def download(name, dest):
    release(STATE, "download", "--pattern", name, "--dir", dest)
    return dest / name


def current(dest):
    listing = assets(STATE)
    cursors = sorted(k[:-5] for k in listing if re.fullmatch(PREFIX + r"\.json", k))
    require(cursors, "Missing checkpoint cursor. Restore the release. No full fallback.")
    name = cursors[-1]
    require(not any(k[:-5] > name for k in listing if re.fullmatch(PREFIX + r"\.live", k)),
            "Missing deployed checkpoint cursor. Restore the release.")
    require(name + ".bin" in listing, "Restore the missing encrypted checkpoint")
    envelope = decode(download(name + ".json", dest).read_bytes())
    # A backfill can check out these revisions, so authenticate before planning.
    require(envelope["key_id"] == KEY_ID, "Unexpected checkpoint signer")
    raw = b64decode(envelope["payload"], validate=True)
    key = Ed25519PublicKey.from_public_bytes(b64decode(PUBLIC_KEY, validate=True))
    key.verify(b64decode(envelope["signature"], validate=True), raw)
    cursor = decode(raw)
    require(name == prefix(cursor), "Wrong checkpoint name")
    return cursor, name, name + ".live" in listing


def prefix(cursor):
    return f'{cursor["generation"]:012d}-{cursor["update"]}'


def heads():
    refs = {name: gh("api", f"repos/opentanuki/{name}/commits/main", "--jq", ".sha") for name in REPOS}
    require(all(pinned(sha) for sha in refs.values()), "Invalid source revision")
    return refs


def slot(now):
    """Half-hour UTC windows starting at :24 and :54, matching pages.yml."""
    return (int(now.timestamp()) - 24 * 60) // 1800


def next_wake(window):
    return (window + 1) * 1800 + (24 + 2) * 60


def needs_migration(base, head):
    """Detect known append blockers. The generator still enforces append-only."""
    require(pinned(base) and pinned(head), "Invalid database revisions")
    paths = decode(gh("api", f"repos/opentanuki/database/compare/{base}...{head}",
                      "--jq", "[.files[] | [.filename, .status]]"))
    for path, status in paths:
        if path.startswith(("tools/", "schemas/", "vocabulary/")):
            return True
        if status != "added" and path.endswith((".yml", ".yaml")) and not path.startswith(".github/"):
            return True
    return False


def probe(dest, mode, limit, *, scheduled=False, after=""):
    check_limit(limit)
    require(not after or (mode == "update" and re.fullmatch(PREFIX, after)),
            "A continuation requires an update and a checkpoint name")
    if mode == "rehearse":
        return dict(active=True, recover=False, heads=heads(), name="", mode=mode, limit=1)
    if mode == "bootstrap":
        # This check must succeed. A missing token or network error is not an empty repository.
        existing = gh("api", "--paginate", f"repos/{REPO}/releases?per_page=100", "--jq", ".[].tag_name")
        require(STATE not in existing.splitlines(), "Already initialized. Select update.")
        old, name, deployed = {}, "", True
    else:
        old, name, deployed = current(dest)
    window = slot(datetime.now(timezone.utc))
    if after and (name != after or not deployed or not any(old["pending"].values())):
        print("Skipping stale or drained backfill continuation")
        return dict(active=False, recover=False, heads=old["heads"], name=name, mode=mode, limit=limit)
    if (after or scheduled) and deployed and old.get("slot", -1) >= window:
        print("Already published in this half-hour window")
        return dict(active=False, recover=False, heads=old["heads"], name=name, mode=mode, limit=limit)
    refs = heads()
    deferred = None
    if (mode == "update" and limit and deployed and any(old["pending"].values())
            and old["heads"]["database"] != refs["database"]
            and not logstar.applies(old["heads"]["database"], refs["database"])
            and (old.get("deferred_database") == refs["database"]
                 or needs_migration(old["heads"]["database"], refs["database"]))):
        # Use one coherent, previously signed set of inputs. Never mark newer
        # database records, implementations or proof graphs as consumed here.
        deferred = refs["database"]
        refs = old["heads"]
        require(set(refs) == set(REPOS) and all(pinned(v) for v in refs.values()),
                "Invalid checkpoint source revisions")
        print(f"::warning::Database {deferred} needs migration. Continuing the native queue "
              f"on published database {refs['database']}. New source changes remain pending.")
    active = (not deployed or mode in ("bootstrap", "retry") or old.get("heads") != refs
              or old.get("api_revision") != os.environ["GITHUB_SHA"]
              or (limit > 0 and any(old["pending"].values()))
              or datetime.now(timezone.utc) >= datetime.fromisoformat(old["renew_after"]))
    return dict(active=bool(active), recover=not deployed, heads=refs, name=name, mode=mode,
                limit=limit, slot=window, deferred_database=deferred)


def snapshot(work, cursor):
    root = work / "web/v1"
    manifest = decode((root / "manifest.json").read_bytes())
    name = "snapshot-" + cursor["update"] + ".json.gz"
    details = manifest["snapshot"]
    require(details["archive_url"] == f"https://github.com/{REPO}/releases/download/{STATE}/{name}",
            "Invalid snapshot location")
    source = inside(root, details["url"])
    with source.open("rb") as stream:
        require(file_digest(stream, "sha256").hexdigest() == details["sha256"], "Snapshot changed")
    dest = work / name
    os.link(source, dest)
    return dest


def commit(work, tag, cursor, envelope, sealed, first):
    """Upload and verify binaries first. Publish the signed cursor last as the commit point."""
    archive = snapshot(work, cursor)
    files = sorted((work / "assets").iterdir())
    if files:
        require(len(files) <= 1000 and re.fullmatch(r"v1-native-[0-9a-f]{32}", tag), "Bad release batch")
        create(tag, "Open TANUKI v1 native libraries and release checks", *files)
    name = prefix(cursor)
    binary, receipt = (work / (name + ext) for ext in (".bin", ".json"))
    sealed.rename(binary)
    receipt.write_bytes(encode(envelope))
    if first:
        create(STATE, "Open TANUKI v1 encrypted publication state", archive, binary, receipt)
    else:
        existing = assets(STATE)
        if archive.name in existing:
            verify([archive], existing)
        else:
            release(STATE, "upload", archive)
            verify([archive], assets(STATE))
        for file in (binary, receipt):
            release(STATE, "upload", file)
            verify([file], assets(STATE))
    return name


def prune(asset_id):
    """Cleanup runs after the verified live marker. A failed DELETE can wait until the next pass."""
    try:
        gh("api", "--silent", "-X", "DELETE", f"repos/{REPO}/releases/assets/{asset_id}")
    except subprocess.CalledProcessError:
        # A completed DELETE can also return an empty or truncated response.
        # The next listing selects any remaining obsolete assets again.
        print(f"::warning::Could not confirm cleanup of expired asset {asset_id}. "
              "Continuing backfill from the deployed checkpoint.")


def acknowledge(dest, name):
    """Only a successful Pages deployment advances the live marker. Keep two recovery points."""
    require(re.fullmatch(PREFIX, name), "Invalid publication name")
    listing = assets(STATE)
    ready = sorted(k[:-5] for k in listing if re.fullmatch(PREFIX + r"\.json", k))
    require(ready[-1] == name, "A newer deployment exists")
    live = dest / (name + ".live")
    if live.name not in listing:
        live.write_text(name)
        release(STATE, "upload", live)
        verify([live], assets(STATE))
    # A snapshot stays available for at least one day after replacement.
    archives = sorted((item["created_at"], item["id"]) for path, item in listing.items()
                      if re.fullmatch(r"snapshot-[0-9a-f]{32}\.json\.gz", path))
    cutoff = datetime.now(timezone.utc) - timedelta(days=1)
    for (_, asset_id), (replaced, _) in zip(archives, archives[1:]):
        if datetime.fromisoformat(replaced) < cutoff:
            prune(asset_id)
    for path, item in listing.items():
        if re.fullmatch(PREFIX + r"\.(?:bin|json|live)", path) and path.split(".")[0] < ready[-2:][0]:
            prune(item["id"])
