"""Operator-owned, session-bound approval for the initial hosted comparison."""
import hashlib
import hmac
import json
import os
import secrets
from pathlib import Path
import threading
import time
from datetime import datetime, timezone

from .agent_provider import EvaluationProvider


PERSONAL_TURNS = 4
CLAIM_SECONDS = 2 * 3600
PERSONAL_SECONDS = 45 * 60


def _utc_after(seconds):
    return datetime.fromtimestamp(time.time() + seconds, timezone.utc).isoformat(timespec="seconds")


class NativeEvaluation:
    def __init__(self, ledger, receipt, briefs, *, continuation_path=None):
        self.ledger, self.receipt, self.briefs = ledger, receipt, briefs
        self.lock = threading.RLock()
        self.owner = self.provider = self.scope = None
        self.used_messages = set()
        self.submitted_messages = set()
        self.continuation_path = continuation_path
        self.challenge_nonce = secrets.token_hex(32)
        self.closed = False
        self.claim_deadline = self.personal_deadline = 0.0
        self.personal_owner = self.personal_expires = None
        self.remaining_turns = 0

    def authenticate(self, submitted):
        secret=os.getenv("PPT_AGENT_EVALUATION_TOKEN","")
        return len(secret)>=32 and isinstance(submitted,str) and hmac.compare_digest(secret.encode(),submitted.encode())

    def operator_active(self, session):
        return bool(session and self.provider and self.owner==session.session_id and not self.closed)

    def personal_holder(self, session):
        return bool(session and self.personal_owner == session.session_id)

    def personal_session(self, session):
        return self.personal_holder(session) and time.monotonic() < self.personal_deadline

    def active(self, session):
        with self.lock:
            return self.operator_active(session) or bool(self.personal_session(session) and self.remaining_turns > 0
                                                         and self.provider.can_plan(**self.scope))

    def personal_status(self, session):
        with self.lock:
            if self.personal_session(session):
                usable = self.remaining_turns if self.provider.can_plan(**self.scope) else 0
                return {"remainingTurns": usable, "expiresAt": self.personal_expires}
            return None

    def claimable(self):
        with self.lock:
            return bool(self.closed and self.provider and time.monotonic() < self.claim_deadline
                        and not self.personal_owner and self.provider.can_plan(**self.scope))

    def claim(self, session):
        with self.lock:
            if not self.claimable():
                raise ValueError("The personal session is unavailable.")
            self.scope = self.provider.handoff(**self.scope, new_operator_id=session.session_id)
            self.claim_deadline = 0
            self.personal_owner = session.session_id
            self.personal_deadline = time.monotonic() + PERSONAL_SECONDS
            self.personal_expires = _utc_after(PERSONAL_SECONDS)
            self.remaining_turns = PERSONAL_TURNS

    def end_personal(self, session):
        with self.lock:
            if session and session.session_id == self.personal_owner:
                self.personal_deadline = self.remaining_turns = 0
                self.personal_owner = None
                self.provider.close()

    def verify_inputs(self, evidence):
        evidence.check_current()
        reviewed=json.loads(self.receipt.read_bytes())["releaseFiles"]
        # The evaluation is authorized for the approved public release only.
        paths={"search.sqlite":getattr(evidence.index,"path",None),"verified.csv":evidence.inputs[1],
               "coverage.json":evidence.coverage_path}
        for name,path in paths.items():
            if path is None:
                raise ValueError("The live collection is missing a reviewed release input.")
            with path.open("rb") as stream:
                if hashlib.file_digest(stream,"sha256").hexdigest()!=reviewed[name]["sha256"]:
                    raise ValueError("The live collection differs from the approved evaluation release.")
        evidence.check_current()

    def challenge(self, session):
        from . import evaluation_continuation as spec
        with self.lock:
            if (not self.continuation_path or self.provider or self.closed
                    or os.getenv("PPT_AGENT_ACTIVATION_DISABLED") == "1"):
                raise ValueError("The continuation cannot issue an activation challenge.")
            spec.read_receipt(self.continuation_path,self.receipt,self.briefs)
            return {"version":1,"boot":self.challenge_nonce,"session":hashlib.sha256(session.session_id.encode()).hexdigest(),
                    "receiptSha256":spec.RECEIPT_SHA256}

    def activate(self, session, *, proof=None):
        with self.lock:
            if os.getenv("PPT_AGENT_ACTIVATION_DISABLED") == "1" or (self.continuation_path and not proof):
                raise ValueError("A new evaluation activation is unavailable.")
            if self.operator_active(session):
                return
            if self.provider or self.closed:
                raise ValueError("This evaluation has already been activated.")
            key=os.getenv("OPENAI_API_KEY")
            if not key:
                raise ValueError("The staging server has no OpenAI credential.")
            release=hashlib.sha256(json.dumps(json.loads(self.receipt.read_bytes()),sort_keys=True,
                                               separators=(",",":"),ensure_ascii=False).encode()).hexdigest()
            cases=json.loads(self.briefs.read_bytes())["cases"]
            self.allowed={case[field] for case in cases for field in ("brief","revision")}
            carry = None
            if self.continuation_path:
                from . import evaluation_continuation as spec
                from .knowledge_cards import KnowledgeCardStore
                carry=spec.read_receipt(self.continuation_path,self.receipt,self.briefs)
                spec.verify_grant(self.challenge(session),proof,carry)
                store=KnowledgeCardStore(Path(os.environ["PPT_AGENT_CARDS"]))
                store.restore_observations(Path(os.environ["PPT_AGENT_PILOT_BUNDLE"]),proof["knowledgeCards"])
            scope=dict(run_id="integrated-pilot-v1",operator_id=session.session_id,release_id=release)
            provider=EvaluationProvider(key,ledger_path=self.ledger)
            provider.activate(**scope,carry_in=carry)
            self.scope,self.provider,self.owner=scope,provider,session.session_id

    def for_turn(self, session, message):
        taken=False
        with self.lock:
            comparison = bool(self.continuation_path and self.operator_active(session))
            if comparison and message in self.allowed:
                self.submitted_messages.add(message)
        steps = 2 if comparison else 3
        sent = 0
        def approve():
            with self.lock:
                if self.personal_session(session):
                    if (taken or self.remaining_turns > 0) and self.provider.can_plan(**self.scope):
                        return
                elif self.operator_active(session) and message in self.allowed:
                    return
                raise ValueError("This message is outside the approved evaluation or remaining personal allowance.")
        def call(**kwargs):
            nonlocal taken, sent
            with self.lock:
                approve()
                if sent >= steps:
                    raise ValueError("This turn has used its reasoning steps.")
                if not taken:
                    if self.personal_session(session):
                        self.remaining_turns -= 1
                    else:
                        if message in self.used_messages:
                            raise ValueError("This approved brief or revision already ran.")
                        self.used_messages.add(message)
                    taken=True
                sent += 1
                return self.provider.call(**self.scope,**kwargs)
        call.check_request=approve
        call.max_reasoning_steps=steps
        if self.personal_session(session):
            call.planning_variant = "agentic"
            call.use_visual_cards = True
        return call

    def next_card(self, session):
        from .knowledge_cards import (KnowledgeCardStore, VISION_SCHEMA, annotate_pilot, PILOT_MODEL)
        with self.lock:
            if self.continuation_path or not self.operator_active(session):
                raise ValueError("No active evaluation.")
            def vision(*,model,instructions,evidence,png_bytes):
                if model != PILOT_MODEL:
                    raise ValueError("Unexpected card model.")
                spec={"type":"function","name":"submit_card","description":"Submit verified visual observations.",
                      "strict":True,"parameters":VISION_SCHEMA}
                return self.provider.call(**self.scope,instructions=instructions,data=evidence,tools=[spec],
                    max_output_tokens=1400,image_png=png_bytes)["arguments"]
            return annotate_pilot(Path(os.environ["PPT_AGENT_PILOT_BUNDLE"]),
                                  KnowledgeCardStore(Path(os.environ["PPT_AGENT_CARDS"])),PILOT_MODEL,vision,max_calls=1)

    def close(self, *, allow_personal=False):
        with self.lock:
            if self.closed:
                raise ValueError("This evaluation is already closed.")
            self.closed = True
            comparison_done = not self.continuation_path or self.submitted_messages == self.allowed
            if allow_personal and comparison_done and self.provider.can_plan(**self.scope):
                self.claim_deadline = time.monotonic() + CLAIM_SECONDS
                return {"available": True, "claimUntil": _utc_after(CLAIM_SECONDS), "maxTurns": PERSONAL_TURNS,
                        "sessionMinutes": PERSONAL_SECONDS // 60}
            self.provider.close()
            return {"available": False}
