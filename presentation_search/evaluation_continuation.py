"""Verify the settled first deployment and authorize one boot of its continuation."""
import base64
import hashlib
import json
import re

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from .agent_provider import MINI, NANO, RATES


RECEIPT_SHA256 = "3f2b87129e9cfa84ef06555a87feeb93f96dce3b1757944917226eb4b5cf8239"


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def checksum(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def read_receipt(path, release, briefs):
    r = json.loads(path.read_bytes())
    if (checksum(r) != RECEIPT_SHA256 or r["version"] != 1 or r["runId"] != "integrated-pilot-v1"
            or r["releaseReceiptSha256"] != checksum(json.loads(release.read_bytes()))
            or r["holdoutsSha256"] != checksum(json.loads(briefs.read_bytes()))
            or r["observationCount"] != 6):
        raise ValueError("The continuation receipt, release or evaluation briefs differ from the approved run.")
    attempts = r["attempts"]
    if (len(attempts) != 15 or len({a["call_id"] for a in attempts}) != 15
            or len({a["response_id"] for a in attempts}) != 15
            or [a["model"] for a in attempts] != [NANO] * 12 + [MINI] * 3):
        raise ValueError("The original paid attempts are incomplete.")
    for a in attempts:
        inputs, cached, outputs = (a[k] for k in ("input_tokens", "cached_tokens", "output_tokens"))
        p_in, p_cache, p_out = RATES[a["model"]]
        if (a["status"] != "completed" or a["http_status"] != 200 or not 0 <= cached <= inputs
                or not all(type(a[k]) is int and a[k] >= 0 for k in
                           ("latency_ms","input_tokens","cached_tokens","output_tokens","hits","costNanousd","reservedNanousd"))
                or a["costNanousd"] != (inputs - cached) * p_in + cached * p_cache + outputs * p_out
                or a["costNanousd"] > a["reservedNanousd"]):
            raise ValueError("The carried accounting cannot be reconciled.")
    if sum(a["costNanousd"] for a in attempts) != r["costNanousd"] or r["costNanousd"] != 13_571_550:
        raise ValueError("Unexpected settled amount for the original deployment.")
    return r


def message_bytes(challenge):
    if (not isinstance(challenge, dict) or set(challenge) != {"version", "boot", "session", "receiptSha256"}
            or type(challenge["version"]) is not int or challenge["version"] != 1
            or challenge["receiptSha256"] != RECEIPT_SHA256 or not all(isinstance(challenge[k],str)
                and re.fullmatch(r"[a-f0-9]{64}",challenge[k]) for k in ("boot", "session"))):
        raise ValueError("Invalid continuation challenge.")
    return b"AMR Teams evaluation continuation v1\0" + canonical(challenge)


def verify_grant(challenge, proof, receipt):
    if (not isinstance(proof, dict) or set(proof) != {"signature", "knowledgeCards", "receiptSha256"}
            or proof["receiptSha256"] != RECEIPT_SHA256
            or not isinstance(proof["signature"], str)
            or not isinstance(proof["knowledgeCards"], list)
            or len(proof["knowledgeCards"]) != receipt["observationCount"]
            or checksum(proof["knowledgeCards"]) != receipt["observationsSha256"]):
        raise ValueError("The continuation requires the signed grant and original observations.")
    try:
        key = Ed25519PublicKey.from_public_bytes(base64.b64decode(receipt["signingPublicKey"], validate=True))
        key.verify(base64.b64decode(proof["signature"], validate=True), message_bytes(challenge))
    except (InvalidSignature, ValueError):
        raise ValueError("The continuation grant is invalid for this boot and session.") from None
