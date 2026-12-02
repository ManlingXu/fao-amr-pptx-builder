"""A single operator-signed, text-only grant for the controlled staging host."""
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import threading
from contextlib import closing

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from .agent_provider import EvaluationProvider
from .evaluation_continuation import canonical, checksum


ORIGIN = "https://amr-teams-controlled-staging-uq1u.onrender.com"
RUN = "automated-staging-acceptance-v1"
MAX_STEPS = 3
RELEASE = Path(__file__).resolve().parents[1] / "examples/corpus_release"


class AcceptanceProvider(EvaluationProvider):
    call_limit = 16
    image_limit = 0
    nanousd_limit = 500_000_000

    def activate(self, **scope):
        super().activate(**scope)
        with self._transaction() as db:
            db.execute("CREATE TABLE acceptance_release (receipt_sha256 TEXT NOT NULL)")
            db.execute("INSERT INTO acceptance_release VALUES (?)", (scope["release_id"],))

    def handoff(self, **kwargs):
        raise ValueError("This acceptance grant is bound to the signing session.")


def release_digest(receipt):
    return checksum(json.loads(receipt.read_bytes()))


def public_bytes(public_key):
    try:
        raw = base64.b64decode(public_key.read_text("ascii").strip(), validate=True)
        if len(raw) != 32:
            raise ValueError()
        return raw
    except (ValueError, OSError):
        raise ValueError("The staging acceptance verifier is unavailable.") from None


def grant_terms(receipt, public_key):
    return {"grant": RUN, "origin": ORIGIN, "callLimit": AcceptanceProvider.call_limit,
            "nanousdLimit": AcceptanceProvider.nanousd_limit, "imageLimit": 0, "maxSteps": MAX_STEPS,
            "releaseReceiptSha256": release_digest(receipt), "publicKeySha256": hashlib.sha256(public_key).hexdigest()}


def challenge_bytes(challenge, receipt, public_key):
    fixed = grant_terms(receipt, public_key)
    if (not isinstance(challenge, dict) or set(challenge) != set(fixed) | {"boot", "session"}
            or canonical({key: challenge[key] for key in fixed}) != canonical(fixed)
            or any(not isinstance(challenge[k], str) or not re.fullmatch(r"[a-f0-9]{64}", challenge[k])
                   for k in ("boot", "session"))):
        raise ValueError("Invalid staging acceptance challenge.")
    return b"AMR Teams automated acceptance grant v1\0" + canonical(challenge)


class AcceptanceEvaluation:
    provider_class = AcceptanceProvider
    run_id = RUN

    def __init__(self, ledger, receipt, public_key):
        self.ledger, self.receipt, self.public_key = ledger, receipt, public_key
        self.lock = threading.RLock()
        self.boot = secrets.token_hex(32)
        self.owner = self.scope = self.provider = None
        self.closed = False

    @staticmethod
    def configured():
        return (os.getenv("PUBLIC_ORIGIN") == ORIGIN and os.getenv("RENDER") == "true"
                and os.getenv("PPT_STUDIO_USE_CONTEXT") == "fao-internal-noncommercial-demo")

    def holder(self, session):
        return bool(session and self.owner == session.session_id and session.role == "user" and not session.retired)

    def active(self, session):
        with self.lock:
            return bool(self.holder(session) and not self.closed and self.configured()
                        and self.provider.can_plan(**self.scope))

    def challenge(self, session):
        with self.lock:
            if not self.configured() or self.provider or self.closed or self.ledger.exists():
                raise ValueError("The staging acceptance grant is unavailable.")
            if not os.getenv("OPENAI_API_KEY"):
                raise ValueError("The staging server has no OpenAI credential.")
            return {**self._terms(public_bytes(self.public_key)), "boot": self.boot,
                    "session": hashlib.sha256(session.session_id.encode()).hexdigest()}

    def _terms(self, public_key):
        return grant_terms(self.receipt, public_key)

    def _message(self, challenge, public_key):
        return challenge_bytes(challenge, self.receipt, public_key)

    def activate(self, session, proof):
        with self.lock:
            challenge = self.challenge(session)
            if not isinstance(proof, dict) or set(proof) != {"signature"} or not isinstance(proof["signature"], str):
                raise ValueError("A signed acceptance grant is required.")
            try:
                raw = public_bytes(self.public_key)
                Ed25519PublicKey.from_public_bytes(raw).verify(base64.b64decode(proof["signature"], validate=True),
                                                              self._message(challenge, raw))
            except (InvalidSignature, ValueError):
                raise ValueError("Invalid signature for this staging boot and session.") from None
            key = os.getenv("OPENAI_API_KEY")
            if not key:
                raise ValueError("The staging server has no OpenAI credential.")
            scope = dict(run_id=self.run_id, operator_id=session.session_id, release_id=challenge["releaseReceiptSha256"])
            provider = self.provider_class(key, ledger_path=self.ledger)
            provider.activate(**scope)
            self.scope, self.provider, self.owner = scope, provider, session.session_id

    def for_turn(self, session):
        sent = 0

        def approve():
            if not self.active(session):
                raise ValueError("This staging acceptance session has no available planning allowance.")

        def call(**kwargs):
            nonlocal sent
            with self.lock:
                approve()
                if sent >= MAX_STEPS or kwargs.get("image_png") is not None:
                    raise ValueError("The acceptance grant allows three text-only steps per turn.")
                sent += 1
                return self.provider.call(**self.scope, **kwargs)

        call.check_request = approve
        call.max_reasoning_steps = MAX_STEPS
        return call

    def close(self, session):
        with self.lock:
            if not self.holder(session):
                raise ValueError("Only the signing session can close the active acceptance grant.")
            if not self.closed:
                self.closed = True
                self.provider.close()

    def audit(self):
        with self.lock:
            if not self.ledger.is_file():
                raise ValueError("No acceptance ledger is available on this boot.")
            with closing(sqlite3.connect(self.ledger.resolve().as_uri() + "?mode=ro", uri=True)) as db:
                release = db.execute("SELECT receipt_sha256 FROM acceptance_release").fetchone()[0]
            return {**AcceptanceProvider.read_audit(self.ledger), "closed": self.closed or not self.provider,
                    "image_limit": 0, "max_steps_per_turn": MAX_STEPS,
                    "releaseReceiptSha256": release}
