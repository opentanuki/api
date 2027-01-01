"""Sign the exact staged bytes, with one increasing counter per publication."""
from base64 import b64encode
from datetime import datetime, timedelta

from generator.common import decode, digest, encode, inside, require
from generator.state import Output
from generator.leaders import stability
from .keys import KEY_ID, load_private, public_base64


class Signer:
    def __init__(self, key_id, path, policy):
        require(key_id and KEY_ID.fullmatch(key_id), "Missing or invalid signing key ID")
        require(path.is_file() and not path.stat().st_mode & 0o077, "Private key must be owner-only")
        self.key = load_private(path)
        self.id = key_id
        require(policy["keys"].get(key_id) == public_base64(self.key)
                and key_id not in policy["revocations"]["keys"], "Inactive or mismatched signing key")

    def envelope(self, raw):
        signature = self.key.sign(raw)
        self.key.public_key().verify(signature, raw)
        return dict(key_id=self.id, payload=b64encode(raw).decode(), signature=b64encode(signature).decode())

    def due(self, previous, now):
        return (previous.get("publisher") != self.id or not previous.get("renew_after")
                or now >= datetime.fromisoformat(previous["renew_after"]))

    def boards(self, result, previous, prior, root, now):
        sequence = previous.get("sequence", 0) + 1
        renew = self.due(previous, now) or result.full
        expires = (now + timedelta(days=30)).isoformat()
        renew_after = (now + timedelta(days=21)).isoformat() if renew else previous["renew_after"]
        for path in list(result.leaders):
            signed = path.removesuffix(".json") + ".signed.json"
            if not renew and path not in result.leader_writes and signed in prior:
                result.leaders[signed] = prior[signed]
                continue
            raw = result.leader_writes.get(path)
            if raw is None:
                raw = inside(root, path).read_bytes()
                require(digest(raw) == prior[path].sha256, f"Changed board outside publication: {path}")
            doc = decode(raw)
            if path in result.leader_writes or "stability" not in doc:
                def read(name):
                    key = path.removesuffix("leaders.json") + name
                    if key in result.docs:
                        return result.docs[key]
                    data = inside(root, key).read_bytes()
                    require(digest(data) == prior[key].sha256, f"Damaged measurement input: {key}")
                    return decode(data)
                doc["stability"] = stability(read("kernels.json"), read("performance.json")["measurements"])
            board = encode(dict(doc, sequence=sequence, expires=expires))
            for name, data in ((path, board), (signed, encode(self.envelope(board)))):
                result.leader_writes[name] = data
                result.leaders[name] = Output("leaders", digest(data), len(data))
        return dict(sequence=sequence, expires=expires, publisher=self.id, renew_after=renew_after)
