"""Seal or verify the exact native staging release and twelve pinned public pilot inputs."""
import argparse
import base64
import hashlib
import io
import json
import os
from pathlib import Path
import re
import tempfile
from urllib.request import HTTPRedirectHandler, build_opener
from zipfile import ZIP_DEFLATED, ZipFile


MAGIC = b"AMR-STAGE-1\0"
LIMIT = 64 * 1024 * 1024
NAMES = {"search.sqlite", "coverage.json", "verified.csv"}
ROOT = Path(__file__).resolve().parents[1]


def digest(blob):
    return hashlib.sha256(blob).hexdigest()


def valid_digest(value):
    return isinstance(value, str) and re.fullmatch(r"[a-f0-9]{64}", value) is not None


def bounded(path, limit=LIMIT):
    with path.open("rb") as stream:
        if os.fstat(stream.fileno()).st_size > limit:
            raise ValueError("Staging input exceeds its size limit.")
        data = stream.read(limit + 1)
    if not 0 < len(data) <= limit:
        raise ValueError("Invalid staging input size.")
    return data


def aes(key):
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    raw = base64.b64decode(key, validate=True)
    if len(raw) != 32:
        raise ValueError("The staging key must contain 32 random bytes.")
    return AESGCM(raw)


def expected(receipt, pins):
    release = receipt["releaseFiles"]
    if set(release) != NAMES or len(pins) != 12:
        raise ValueError("Incomplete release receipt or pilot pin list.")
    members = {"release/" + name: (r["sha256"], r["bytes"]) for name, r in release.items()}
    for stem, pin in pins.items():
        if not re.fullmatch(r"[a-f0-9]{64}-p[1-9][0-9]*", stem):
            raise ValueError("Invalid approved pilot locator.")
        members["pilot/" + stem + ".png"] = pin["imageSha256"], None
        members["pilot/" + stem + ".json"] = pin["objectiveSha256"], None
    if not all(valid_digest(h) for h, _ in members.values()):
        raise ValueError("Invalid approved file digest.")
    members["semantic.json"] = None, None
    return members


def verified(name, blob, members):
    sha, size = members[name]
    actual = digest(blob)
    if not blob or (sha is not None and actual != sha) or (size is not None and len(blob) != size):
        raise ValueError("Staging member differs from the reviewed release: " + name)
    if name == "semantic.json" and json.loads(blob).get("database_sha256") != members["release/search.sqlite"][0]:
        raise ValueError("The semantic model was trained against another index.")
    return {"bytes": len(blob), "sha256": actual}


def seal(release, semantic, pilot, receipt, pins, key, out):
    members = expected(receipt, pins)
    manifest, total = {}, 0
    archive = io.BytesIO()
    with ZipFile(archive, "w", compression=ZIP_DEFLATED, compresslevel=3) as z:
        for name in sorted(members):
            if name == "semantic.json":
                path = semantic
            else:
                scope, filename = name.split("/")
                path = (release if scope == "release" else pilot) / filename
            data = bounded(path, LIMIT - total)
            total += len(data)
            manifest[name] = verified(name, data, members)
            z.writestr(name, data)
        encoded = json.dumps(manifest, separators=(",", ":"), sort_keys=True).encode("ascii")
        z.writestr("manifest.json", encoded)
    manifest_sha = digest(encoded)
    nonce = os.urandom(12)
    ciphertext = MAGIC + nonce + aes(key).encrypt(nonce, archive.getvalue(), MAGIC + bytes.fromhex(manifest_sha))
    if len(ciphertext) > LIMIT:
        raise ValueError("Sealed capsule exceeds 64 MiB.")
    with out.open("xb") as stream:
        stream.write(ciphertext)
    return {"capsule_sha256": digest(ciphertext), "manifest_sha256": manifest_sha, "bytes": len(ciphertext)}


def unpack(blob, destination, receipt, pins, key, capsule_sha, manifest_sha):
    from cryptography.exceptions import InvalidTag
    if not valid_digest(capsule_sha) or not valid_digest(manifest_sha):
        raise ValueError("Both staging digest pins are required.")
    ciphertext = bounded(blob)
    if digest(ciphertext) != capsule_sha or not ciphertext.startswith(MAGIC):
        raise ValueError("Ciphertext digest or version differs from the image pin.")
    start = len(MAGIC)
    try:
        raw = aes(key).decrypt(ciphertext[start:start+12], ciphertext[start+12:], MAGIC + bytes.fromhex(manifest_sha))
    except InvalidTag:
        raise ValueError("Staging capsule authentication failed.") from None
    del ciphertext
    members = expected(receipt, pins)
    with tempfile.TemporaryDirectory(dir=destination.parent) as temp, ZipFile(io.BytesIO(raw)) as z:
        names = z.namelist()
        if (len(names) != len(members) + 1 or set(names) != set(members) | {"manifest.json"}
                or sum(info.file_size for info in z.infolist()) > LIMIT + 64_000
                or z.getinfo("manifest.json").file_size > 64_000):
            raise ValueError("Unexpected capsule inventory.")
        encoded = z.read("manifest.json")
        if digest(encoded) != manifest_sha:
            raise ValueError("Staging manifest changed.")
        manifest = json.loads(encoded)
        if set(manifest) != set(members):
            raise ValueError("Incomplete staging manifest.")
        ready = Path(temp) / "ready"
        ready.mkdir(mode=0o700)
        for name in members:
            data = z.read(name)
            if manifest[name] != verified(name, data, members):
                raise ValueError("Staging member differs from its manifest.")
            path = ready / name
            path.parent.mkdir(mode=0o700, exist_ok=True)
            path.write_bytes(data)
            path.chmod(0o400)
        if destination.exists():
            raise ValueError("Use a fresh private destination.")
        ready.rename(destination)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def fetch(host, sha, out):
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*\.onrender\.com", host) or not valid_digest(sha):
        raise ValueError("Use the staging service hostname and exact ciphertext digest.")
    url = f"https://{host}/stage-capsule/{sha}"
    with build_opener(NoRedirect()).open(url, timeout=100) as response:
        data = response.read(LIMIT + 1)
    if not data.startswith(MAGIC) or len(data) > LIMIT or digest(data) != sha:
        raise ValueError("Downloaded capsule differs from the approved pin.")
    with out.open("xb") as stream:
        stream.write(data)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    subs = cli.add_subparsers(dest="action", required=True)
    pack = subs.add_parser("seal")
    for name in ("release", "semantic", "pilot", "out"):
        pack.add_argument("--" + name, type=Path, required=True)
    get = subs.add_parser("fetch")
    get.add_argument("--host", required=True)
    get.add_argument("--digest", required=True)
    get.add_argument("--out", type=Path, required=True)
    unpacker = subs.add_parser("unpack")
    unpacker.add_argument("--capsule", type=Path, required=True)
    unpacker.add_argument("--out", type=Path, required=True)
    unpacker.add_argument("--digest", required=True)
    unpacker.add_argument("--manifest", required=True)
    args = cli.parse_args()
    if args.action == "fetch":
        fetch(args.host, args.digest, args.out)
        return
    receipt = json.loads((ROOT / "examples/corpus_release/receipt.json").read_bytes())
    pins = json.loads((ROOT / "examples/knowledge_cards/pins.json").read_bytes())
    key = os.environ["PPT_STAGE_CAPSULE_KEY"]
    if args.action == "seal":
        print(json.dumps(seal(args.release, args.semantic, args.pilot, receipt, pins, key, args.out)))
    else:
        unpack(args.capsule, args.out, receipt, pins, key, args.digest, args.manifest)


if __name__ == "__main__":
    main()
