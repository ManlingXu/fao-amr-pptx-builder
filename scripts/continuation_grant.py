"""Issue the operator's single-use signature for one staging boot and authenticated session."""
import base64
import json
import os
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from presentation_search import evaluation_continuation as spec


RECEIPT = Path(__file__).resolve().parents[1] / "examples/corpus_release/staging-continuation.json"


def sign_once(challenge, signer_path, *, receipt=RECEIPT):
    """Return a boot-bound signature. Only the operator's local runner calls this function."""
    data = spec.message_bytes(challenge)
    pin = json.loads(receipt.read_bytes())
    if spec.checksum(pin) != spec.RECEIPT_SHA256:
        raise ValueError("The operator and server must use the same reviewed receipt.")
    path = Path(signer_path)
    key = Ed25519PrivateKey.from_private_bytes(path.read_bytes())
    public = key.public_key().public_bytes(serialization.Encoding.Raw,serialization.PublicFormat.Raw)
    if base64.b64encode(public).decode() != pin["signingPublicKey"]:
        raise ValueError("The signer does not match the reviewed continuation.")
    # Commit the grant target before signing. Concurrent runners and retries cannot issue
    # a signature for a second boot, even if a process exits between signing and removal.
    with path.with_suffix(".issued").open("xb") as record:
        record.write(spec.canonical(challenge))
        record.flush()
        os.fsync(record.fileno())
    signature = key.sign(data)
    path.unlink()
    return base64.b64encode(signature).decode()
