"""Gateway-scoped Teams sessions sharing the production ledger and fixed Sol profile."""
import hmac
import os
import re
from datetime import datetime, timezone

from .acceptance_evaluation import release_digest
from .phase_evaluation import SOL, PhaseEvaluation


class LeadershipAccess(PhaseEvaluation):
    def __init__(self, ledger_dir, phase, other_secrets):
        super().__init__(ledger_dir / f"leadership-{phase.boot}.sqlite", phase.receipt, phase.public_key, phase.manifest)
        self.phase = phase
        self.password = os.getenv("PPT_LEADERSHIP_PASSWORD", "")
        self.token = os.getenv("PPT_LEADERSHIP_GATEWAY_TOKEN", "")
        expiry = os.getenv("PPT_LEADERSHIP_EXPIRES_AT", "")
        self.enabled = bool(self.password or self.token or expiry)
        self.expires = None
        self.verified_evidence = {}
        if self.enabled and (not re.fullmatch(r"[!-~]{32,512}", self.token) or self.token in other_secrets):
            raise ValueError("Configure a distinct gateway credential.")
        if self.password and (len(self.password.strip()) < 16 or self.password == self.token or self.password in other_secrets):
            raise ValueError("Configure a distinct leadership credential.")
        if expiry:
            self.expires = datetime.fromisoformat(expiry)
            if self.expires.tzinfo is None:
                raise ValueError("The leadership expiry must include a time zone.")

    def gateway(self, header):
        return bool(self.enabled and self.configured() and isinstance(header, str)
                    and hmac.compare_digest(self.token.encode(), header.encode()))

    def authenticate(self, password):
        return bool(self.password and isinstance(password, str)
                    and hmac.compare_digest(self.password.encode(), password.encode()))

    def in_window(self):
        return bool(self.enabled and self.configured() and self.password and self.expires
                    and datetime.now(timezone.utc) < self.expires)

    def permits(self, role):
        if role == "anonymous":
            return self.enabled and self.configured()
        return role == "leadership" and self.in_window()

    def open(self, role, evidence, verify_release):
        from .leadership_budget import protect
        with self.lock:
            if not self.permits(role):
                raise ValueError("Leadership access has ended.")
            if self.phase.provider or self.phase.ledger.exists():
                raise ValueError("The operator phase must be reconciled before leadership access opens.")
            if self.verified_evidence.get(role) is not evidence:
                verify_release(evidence)
                self.verified_evidence[role] = evidence
            if self.provider is None:
                key = os.getenv("OPENAI_API_KEY")
                if not key:
                    raise ValueError("Leadership planning is unavailable.")
                scope = dict(run_id=self.run_id, operator_id=self.boot, release_id=release_digest(self.receipt))
                provider = self.provider_class(key, ledger_path=self.ledger)
                provider.activate(**scope)
                if not provider._settlement:
                    raise ValueError("The reviewed phase settlement is required.")
                protect(provider, self.token)
                with provider._transaction() as db:
                    db.execute("CREATE TABLE phase_turns (id TEXT PRIMARY KEY, digest TEXT NOT NULL, reply BLOB)")
                self.provider, self.scope = provider, scope
            if self.selection is None:
                self.provider.check_models([SOL])
                self.select({"profile": "leadership-review"})

    def holder(self, session):
        return bool(session and session.role in {"leadership", "anonymous"} and not session.retired)

    def require_planner(self, session):
        if not (self.holder(session) and self.permits(session.role) and self.provider):
            raise ValueError("The presentation session is unavailable.")

    def active(self, session):
        return self.holder(session) and self.permits(session.role) and super().active(session)
