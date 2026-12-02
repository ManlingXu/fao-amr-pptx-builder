"""Initialize a protected one-time operator key or sign a controlled staging challenge."""
import argparse
import base64
import json
import os
from pathlib import Path
import sys

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from presentation_search.acceptance_evaluation import RELEASE, challenge_bytes, public_bytes
from presentation_search.evaluation_continuation import canonical


def _exclusive(path, data):
    with os.fdopen(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())
    if os.name == "posix":
        parent = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(parent)
        finally:
            os.close(parent)


def _public(key):
    raw = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return base64.b64encode(raw).decode("ascii")


def _paths(signer_path):
    path = Path(signer_path).resolve()
    if path.is_relative_to(Path(__file__).resolve().parents[1]):
        raise ValueError("Place the operator signing key in a protected directory outside the checkout.")
    return path, path.with_name(path.name + ".issued")


def init_key(signer_path):
    path, marker = _paths(signer_path)
    if marker.exists():
        raise ValueError("The grant at this location was already issued.")
    key = Ed25519PrivateKey.generate()
    raw = key.private_bytes(serialization.Encoding.Raw, serialization.PrivateFormat.Raw,
                            serialization.NoEncryption())
    _exclusive(path, raw)
    return _public(key)


def sign_once(challenge, signer_path, *, receipt=RELEASE / "receipt.json",
              public_key=RELEASE / "staging-acceptance.pub"):
    message = challenge_bytes(challenge, receipt, public_bytes(public_key))
    return sign_validated(challenge, message, signer_path, public_key)


def sign_validated(challenge, message, signer_path, public_key):
    path, marker = _paths(signer_path)
    key = Ed25519PrivateKey.from_private_bytes(path.read_bytes())
    if _public(key) != public_key.read_text("ascii").strip():
        raise ValueError("The acceptance signer differs from the pinned public key.")
    _exclusive(marker, canonical(challenge))
    return {"signature": base64.b64encode(key.sign(message)).decode("ascii")}


def main(signer=sign_once):
    parser = argparse.ArgumentParser(description=__doc__)
    ops = parser.add_subparsers(dest="operation", required=True)
    ops.add_parser("init").add_argument("--key", required=True, type=Path)
    sign = ops.add_parser("sign", help="Read the JSON challenge from standard input.")
    sign.add_argument("--key", required=True, type=Path)
    opts = parser.parse_args()
    if opts.operation == "init":
        print(init_key(opts.key))
    else:
        print(json.dumps(signer(json.load(sys.stdin), opts.key)))


if __name__ == "__main__":
    main()
