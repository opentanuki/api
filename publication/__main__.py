"""Short-lived GitHub Actions jobs. Native workers have neither write access nor secrets."""
from base64 import b64decode
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from generator.common import decode, encode, require
from . import github
from .publisher import identity, publish, ROOT
from .queue import MAX_BATCH_SIZE, git, plan, worker
from .state import open_cursor, pages, restore, seal

BASE = ROOT.parent
TRANSFER = BASE / "transfer"


def output(name, value):
    data = encode(value).decode() if not isinstance(value, str) else value
    require("\n" not in data and "\r" not in data, "Invalid output")
    with open(os.environ["GITHUB_OUTPUT"], "a") as f:
        f.write(f"{name}={data}\n")


def schedule():
    TRANSFER.mkdir()
    mode = os.environ.get("MODE") or "update"
    limit = int(os.environ.get("LIMIT") or MAX_BATCH_SIZE)
    require(mode in ("bootstrap", "update", "retry", "rehearse"), "Bad mode")
    request = github.probe(TRANSFER, mode, limit, scheduled=os.getenv("GITHUB_EVENT_NAME") == "schedule",
                           after=os.getenv("AFTER_CHECKPOINT", ""))
    (TRANSFER / "request.json").write_bytes(encode(request))
    output("active", request["active"])
    output("heads", request["heads"])
    output("recover", request["recover"])


def select():
    request = decode((TRANSFER / "request.json").read_bytes())
    old = {}
    if request["name"]:
        receipt = decode((TRANSFER / (request["name"] + ".json")).read_bytes())
        old = decode(b64decode(receipt["payload"], validate=True))
    chosen = plan(BASE / "kernels", request["heads"], old,
                  0 if request["recover"] else request["limit"], request["mode"] == "retry")
    (TRANSFER / "selection.json").write_bytes(encode(chosen))
    targets = [target for target, jobs in chosen["todo"].items() if jobs]
    output("targets", targets)
    print("Selected", {t: len(jobs) for t, jobs in chosen["todo"].items()})


def deployment(name, request, cursor):
    output("name", name)
    if request["limit"] and any(cursor["pending"].values()):
        output("wake", github.next_wake(request["slot"]))


def stage(temp, rehearsal):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    request = decode((TRANSFER / "request.json").read_bytes())
    chosen = decode((TRANSFER / "selection.json").read_bytes())
    require(request["heads"] == chosen["heads"], "Source mismatch")
    require(rehearsal == (request["mode"] == "rehearse"), "Invalid publication mode")
    token = os.environ.pop("GH_TOKEN", None)
    pem = temp / "key.pem"
    if rehearsal:
        from cryptography.hazmat.primitives.serialization import Encoding, PrivateFormat, NoEncryption
        data = Ed25519PrivateKey.generate().private_bytes(
            Encoding.PEM, PrivateFormat.PKCS8, NoEncryption())
    else:
        data = os.environ.pop("OT_V1_SIGNING_KEY").encode()
    pem.write_bytes(data)
    pem.chmod(0o600)
    signer, trust = identity(pem)
    print("Client public key", signer.id, trust["keys"][signer.id])
    work, sealed = temp / "state", temp / "next.bin"
    receipt = previous = None
    old = {}
    if request["name"]:
        require(not rehearsal and request["mode"] != "bootstrap", "Unexpected prior publication")
        os.environ["GH_TOKEN"] = token
        _, name, deployed = github.current(temp)
        require(name == request["name"] and deployed != request["recover"], "Stale publication plan")
        receipt = decode((temp / (name + ".json")).read_bytes())
        old = open_cursor(signer, receipt)
        previous = github.download(name + ".bin", temp)
        os.environ.pop("GH_TOKEN")
    else:
        require(request["mode"] in ("bootstrap", "rehearse"), "Refusing an implicit bootstrap")
    if request["recover"]:
        cursor = restore(work, previous, signer, receipt)
        pages(work, BASE / "site")
        deployment(request["name"], request, cursor)
        return
    expected = plan(BASE / "kernels", request["heads"], old, request["limit"], request["mode"] == "retry")
    require(dict(expected, tag=chosen["tag"]) == chosen, "Queue changed")
    cursor = publish(BASE, work, chosen, BASE / "builds", pem, receipt, previous)
    if not rehearsal:
        cursor["slot"] = request["slot"]
        if request.get("deferred_database"):
            cursor["deferred_database"] = request["deferred_database"]
    pages(work, BASE / "site")
    envelope = seal(work, sealed, signer, cursor)
    for target, jobs in cursor["failed"].items():
        if jobs:
            print(f"::warning::{len(jobs)} withheld builds on {target}. Retry only after review.")
    if rehearsal:
        github.snapshot(work, cursor)
        restored = temp / "second-workspace"
        restore(restored, sealed, signer, envelope)
        require(all(not jobs for jobs in cursor["failed"].values()), "Build rehearsal failed")
        print("Verified static Pages package and encrypted state. No release or deployment.")
        return
    os.environ["GH_TOKEN"] = token
    name = github.commit(work, chosen["tag"], cursor, envelope, sealed, receipt is None)
    deployment(name, request, cursor)


def main(command):
    require(os.environ["GITHUB_REPOSITORY"] == github.REPO and os.environ["GITHUB_REF"] == "refs/heads/main"
            and git(ROOT, "rev-parse", "HEAD") == os.environ["GITHUB_SHA"], "Wrong workflow source")
    if command == "probe":
        schedule()
    elif command == "plan":
        select()
    elif command == "build":
        selected = decode((TRANSFER / "selection.json").read_bytes())
        for repo in ("database", "kernels"):
            require(git(BASE / repo, "rev-parse", "HEAD") == selected["heads"][repo], "Checkout moved")
        worker(BASE, selected, BASE / "built")
    elif command in ("stage", "rehearse"):
        with TemporaryDirectory() as temp:
            stage(Path(temp), command == "rehearse")
    elif command == "ack":
        with TemporaryDirectory() as temp:
            github.acknowledge(Path(temp), os.environ["PUBLICATION"])
    else:
        raise ValueError("Unknown operation")


if __name__ == "__main__":
    main(sys.argv[1])
