"""Re-offer the unused personal trial on the pinned staging host, without claiming it."""
import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import re

import httpx
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from presentation_search.acceptance_evaluation import ORIGIN, RELEASE, public_bytes
from presentation_search.evaluation_continuation import canonical, checksum
from presentation_search.personal_restore import message_bytes, read_receipt, SETTLED_AT
from scripts.acceptance_grant import _exclusive, _paths, _public


COOKIE = "ppt_studio_session"
PREFIX = "/api/personal-restore/"


def _journal_paths(key):
    path, _ = _paths(key)
    return path, path.with_name(path.name + ".personal-restore.issued"), path.with_name(path.name + ".personal-restore.proof")


def _post(client, path, body, token=None):
    headers = {"Origin": ORIGIN}
    if token:
        headers["X-AMR-Evaluation"] = token
    response = client.post(ORIGIN + path, json=body, headers=headers, follow_redirects=False)
    if response.status_code != 200:
        raise ValueError(f"{path} returned HTTP {response.status_code}.")
    return response.json()


def issue(client, key_path, password, token, *, owner_confirmed_unused, directory=RELEASE):
    if owner_confirmed_unused is not True:
        raise ValueError("The owner must first confirm that the personal offer was never claimed or used since " + SETTLED_AT)
    if not password or not isinstance(token, str) or len(token) < 32:
        raise ValueError("Participant sign-in and operator authorization are required.")
    path, marker, proof_path = _journal_paths(key_path)
    if marker.exists() or proof_path.exists():
        raise ValueError("A restore was already issued. Resume its stored proof.")
    carry = read_receipt(directory/"personal-restore-receipt.json", directory/"receipt.json")
    public = public_bytes(directory/"personal-restore.pub")
    key = Ed25519PrivateKey.from_private_bytes(path.read_bytes())
    if base64.b64decode(_public(key)) != public:
        raise ValueError("The personal signer differs from the staging restore pin.")
    if client.cookies.get(COOKIE):
        raise ValueError("Start the restore in a fresh staging session.")
    login = _post(client, "/api/login", {"role":"user", "password":password, "participantOnly":True})
    session = login.get("sessionId")
    if (login.get("authenticated") is not True or login.get("role") != "user" or login.get("nativeAgent")
            or login.get("personalTrial") or not isinstance(session, str) or not session):
        raise ValueError("The restore requires a separate ordinary participant session.")
    challenge = _post(client, PREFIX+"challenge", {}, token)
    message = message_bytes(challenge, carry, public)
    if challenge["session"] != hashlib.sha256(session.encode()).hexdigest():
        raise ValueError("The challenge belongs to a different participant session.")
    cookie = client.cookies.get(COOKIE)
    if not isinstance(cookie, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{32,128}", cookie):
        raise ValueError("Missing staging session cookie.")
    # Reserve the one signing event first. A crash before the proof is durable fails
    # closed. After this checkpoint, resume can only retransmit identical signed data.
    _exclusive(marker, canonical({"challenge":challenge, "ownerConfirmedUnusedSince":SETTLED_AT}))
    proof = {"signature":base64.b64encode(key.sign(message)).decode("ascii")}
    _exclusive(proof_path, canonical({"challengeSha256":checksum(challenge), "proof":proof, "sessionCookie":cookie}))
    return _post(client, PREFIX+"activate", proof, token)


def resume(client, key_path, token, *, directory=RELEASE):
    if not isinstance(token, str) or len(token) < 32:
        raise ValueError("Operator authorization is required.")
    _, marker, proof_path = _journal_paths(key_path)
    record = json.loads(marker.read_bytes())
    if not proof_path.is_file():
        raise ValueError("Issuance was interrupted before the proof was saved. No further signature can be issued.")
    saved = json.loads(proof_path.read_bytes())
    challenge = record["challenge"]
    if record.get("ownerConfirmedUnusedSince") != SETTLED_AT or checksum(challenge) != saved["challengeSha256"]:
        raise ValueError("The local restore journal differs from its issuance record.")
    public = public_bytes(directory/"personal-restore.pub")
    carry = read_receipt(directory/"personal-restore-receipt.json", directory/"receipt.json")
    Ed25519PublicKey.from_public_bytes(public).verify(base64.b64decode(saved["proof"]["signature"], validate=True),
                                                     message_bytes(challenge, carry, public))
    client.cookies.set(COOKIE, saved["sessionCookie"], domain=httpx.URL(ORIGIN).host, path="/")
    return _post(client, PREFIX+"activate", saved["proof"], token)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    ops = parser.add_subparsers(dest="operation", required=True)
    first = ops.add_parser("issue")
    first.add_argument("--key", required=True, type=Path)
    first.add_argument("--owner-confirmed-unused", action="store_true", required=True,
        help="The owner has reconciled that they never claimed or used the former personal offer since " + SETTLED_AT)
    ops.add_parser("resume").add_argument("--key", required=True, type=Path)
    args = parser.parse_args()
    token = os.getenv("PPT_AGENT_EVALUATION_TOKEN")
    with httpx.Client(timeout=90, follow_redirects=False) as client:
        if args.operation == "issue":
            result = issue(client,args.key,os.getenv("PPT_STUDIO_USER_PASSWORD"),token,
                           owner_confirmed_unused=args.owner_confirmed_unused)
        else:
            result = resume(client,args.key,token)
    print(json.dumps({"personalTrial":result["personalTrial"]}, indent=2))


if __name__ == "__main__":
    main()
