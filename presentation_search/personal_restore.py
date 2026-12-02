"""Reconcile the closed comparison and recover its single unclaimed personal offer."""
import base64
from contextlib import closing
import hashlib
import json
import os
import re
import secrets
import sqlite3
import time

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from .acceptance_evaluation import ORIGIN, public_bytes, release_digest
from .agent_provider import BILLION, EvaluationProvider, MINI, NANO, RATES
from .evaluation_continuation import canonical, checksum, RECEIPT_SHA256 as FIRST_RECEIPT
from .native_evaluation import CLAIM_SECONDS, PERSONAL_SECONDS, PERSONAL_TURNS, _utc_after


RECEIPT_SHA = "d6a43c479547cb951134ccb4be0d30a37c93d1ef7821ea57b5e22d4c95f28e41"
SETTLED_AT = "2026-12-01T00:36:49Z"
PERSONAL_CALLS = 12


def validate(carry, run_id, release_id):
    if (checksum(carry) != RECEIPT_SHA or carry["releaseReceiptSha256"] != release_id
            or carry["runId"] != run_id or carry["previousReceiptSha256"] != FIRST_RECEIPT
            or carry["settledAt"] != SETTLED_AT):
        raise ValueError("The settled personal carry-in receipt differs from the reviewed release.")
    rows = carry["attempts"]
    if ([a["model"] for a in rows] != [NANO] * 12 + [MINI] * 11
            or len({a["call_id"] for a in rows}) != 23 or len({a["response_id"] for a in rows}) != 23):
        raise ValueError("The historical attempts are incomplete.")
    total = 0
    for row in rows:
        uncached, cached, output = RATES[row["model"]]
        inputs, hits, outputs = (row[k] for k in ("input_tokens", "cached_tokens", "output_tokens"))
        cost = (inputs - hits) * uncached + hits * cached + outputs * output
        if (row["status"] != "completed" or row["http_status"] != 200 or not 0 <= hits <= inputs
                or not 0 <= cost == row["costNanousd"] <= row["reservedNanousd"]):
            raise ValueError("A historical attempt has unverified usage.")
        total += cost
    if total != carry["costNanousd"] or total != 35_502_300:
        raise ValueError("Historical spend is unsettled.")
    return RECEIPT_SHA


def read_receipt(path, release):
    carry = json.loads(path.read_bytes())
    validate(carry, "integrated-pilot-v1", release_digest(release))
    return carry


def validate_old_ledger(path, carry):
    if not path.exists():
        return
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        if db.execute("SELECT COUNT(*) FROM handoff").fetchone()[0]:
            raise ValueError("The prior personal offer has already been claimed.")
    audit = EvaluationProvider.read_audit(path)
    if (audit["calls"] != 23 or round(audit["committed_usd"] * BILLION) != carry["costNanousd"]
            or audit["committed_usd"] != audit["cost_usd"]):
        raise ValueError("The historical ledger differs from the closing receipt.")
    for actual, expected in zip(audit["attempts"], carry["attempts"], strict=True):
        normalized = {**actual, "costNanousd": round(actual["cost_usd"] * BILLION),
                      "reservedNanousd": round(actual["reserved_usd"] * BILLION)}
        if any(normalized.get(k) != v for k, v in expected.items()):
            raise ValueError("The historical ledger contains unreconciled activity.")


class PersonalProvider(EvaluationProvider):
    _carry_digest = staticmethod(validate)

    def _allowance(self, db, model, max_output):
        if model != MINI or db.execute("SELECT COUNT(*) FROM attempts").fetchone()[0] >= 23 + PERSONAL_CALLS:
            return 0
        return super()._allowance(db, model, max_output)


def terms(carry, public):
    return {"grant": "personal-restore-v1", "origin": ORIGIN, "receiptSha256": RECEIPT_SHA,
            "releaseReceiptSha256": carry["releaseReceiptSha256"], "publicKeySha256": hashlib.sha256(public).hexdigest(),
            "priorPersonalClaimed": False, "priorPersonalCalls": 0, "settledAt": SETTLED_AT,
            "personalTurns": PERSONAL_TURNS, "personalCalls": PERSONAL_CALLS, "imageCallsRemaining": 0}


def message_bytes(challenge, carry, public):
    fixed = terms(carry, public)
    if (not isinstance(challenge, dict) or set(challenge) != set(fixed) | {"boot", "session"}
            or canonical({k: challenge[k] for k in fixed}) != canonical(fixed)
            or any(not isinstance(challenge[k], str) or not re.fullmatch(r"[a-f0-9]{64}",challenge[k])
                   for k in ("session", "boot"))):
        raise ValueError("Invalid personal restore challenge.")
    return b"AMR Teams personal restore v1\0" + canonical(challenge)


class PersonalRestore:
    def __init__(self, evaluation, ledger, receipt, public_key):
        self.trial, self.ledger, self.receipt, self.public_key = evaluation, ledger, receipt, public_key
        self.boot = secrets.token_hex(32)
        self.issued_signature = self.claim_until = None

    def challenge(self, session):
        with self.trial.lock:
            if self.trial.provider or self.trial.closed or self.ledger.exists() or not os.getenv("OPENAI_API_KEY"):
                raise ValueError("A personal restore challenge is unavailable.")
            carry = read_receipt(self.receipt, self.trial.receipt)
            validate_old_ledger(self.trial.ledger, carry)
            return {**terms(carry, public_bytes(self.public_key)), "boot": self.boot,
                    "session": hashlib.sha256(session.session_id.encode()).hexdigest()}

    def activate(self, session, proof):
        trial = self.trial
        with trial.lock:
            if not isinstance(proof, dict) or set(proof) != {"signature"} or not isinstance(proof["signature"], str):
                raise ValueError("A signed personal restore is required.")
            if self.issued_signature is not None:
                if session.session_id != trial.owner or proof["signature"] != self.issued_signature:
                    raise ValueError("A personal restore was already issued.")
            else:
                challenge = self.challenge(session)
                carry = read_receipt(self.receipt, trial.receipt)
                public = public_bytes(self.public_key)
                try:
                    Ed25519PublicKey.from_public_bytes(public).verify(base64.b64decode(proof["signature"], validate=True),
                                                                    message_bytes(challenge, carry, public))
                except (InvalidSignature, ValueError):
                    raise ValueError("Invalid personal signature for this boot and session.") from None
                scope = dict(run_id=carry["runId"], operator_id=session.session_id, release_id=carry["releaseReceiptSha256"])
                provider = PersonalProvider(os.environ["OPENAI_API_KEY"], ledger_path=self.ledger)
                provider.activate(**scope, carry_in=carry)
                trial.owner, trial.scope, trial.provider = session.session_id, scope, provider
                trial.closed = True
                trial.claim_deadline = time.monotonic() + CLAIM_SECONDS
                self.issued_signature, self.claim_until = proof["signature"], _utc_after(CLAIM_SECONDS)
            return {"personalTrial": {"available": trial.claimable(), "claimUntil": self.claim_until,
                                      "maxTurns": PERSONAL_TURNS, "sessionMinutes": PERSONAL_SECONDS // 60}}
