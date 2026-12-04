"""Staging-only, operator-signed shared allowance for planner comparisons and reviewed cards."""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
from contextlib import closing

import httpx

from . import phase_continuation as continuation
from .acceptance_evaluation import AcceptanceEvaluation, AcceptanceProvider, ORIGIN, RELEASE, public_bytes, release_digest
from .agent_provider import BILLION, MINI, NANO, RATES
from .evaluation_continuation import canonical, checksum

RUN = "staging-planning-and-cards-v1"
PUBLIC_KEY = RELEASE / "staging-phase.pub"
CARD_MANIFEST = RELEASE.parent / "knowledge_cards" / "phase-cards.json"
FULL = "gpt-5.4-2026-03-05"
FULL_55 = "gpt-5.5-2026-04-23"
SOL = "gpt-6.2-sol"
ASTRA = "gpt-6.2-astra"
MINI_41 = "gpt-4.1-mini-2025-04-14"
MINI_5 = "gpt-5-mini-2025-08-07"
# The 6.2 model pages publish one undated ID each. Require an exact match
# from model discovery and each Responses usage receipt.
PHASE_RATES = {**RATES, FULL: (2500, 250, 15000), FULL_55: (5000, 500, 30000),
               MINI_41: (400, 100, 1600), MINI_5: (250, 25, 2000),
               SOL: (2000, 100, 10000), ASTRA: (8000, 400, 40000)}
CACHE_WRITE_RATES = {SOL: (2500, 5000), ASTRA: (10000, 20000)}
DISCOVERY_ONLY = {ASTRA}
MODELS_ENDPOINT = "https://api.openai.com/v1/models/"
STEPS = {"previous": 3, "seeded": 3, "agentic": 6}
TEXT_OUTPUT_LIMIT = 1800
IMAGE_OUTPUT_LIMIT = 2400


class PhaseProvider(AcceptanceProvider):
    call_limit = 240
    image_limit = 50
    nanousd_limit = 5 * BILLION
    rates = PHASE_RATES
    cache_write_rates = CACHE_WRITE_RATES
    # Bound server-defined tools and all text to 96k UTF-8 bytes. 160k input tokens
    # also covers provider framing and the single, manifest-pinned rendered slide.
    # This is below the full model's 272k long-context price threshold.
    max_prompt_bytes = 96_000
    reservation_input_tokens = 160_000

    def __init__(self, *args, settlement_source=None, **kwargs):
        super().__init__(*args, **kwargs)
        self._settlement_source = settlement_source
        self._settlement = None
        self._get = httpx.get
        self.checked = {}

    def activate(self, **scope):
        source = self._settlement_source or (RELEASE / "receipt.json", public_bytes(PUBLIC_KEY), CARD_MANIFEST)
        self._settlement = continuation.load_settlement(*source)
        super().activate(**scope, carry_in=self._settlement)
        if self._settlement is not None:
            with self._transaction() as db:
                for a in self._settlement["attempts"]:
                    db.execute("INSERT INTO diagnostics VALUES(?,?,?)",
                               (a["call_id"], a["function_name"], a["error_class"]))
                    if "cache_write_30m_tokens" in a:
                        db.execute("INSERT INTO cache_writes VALUES(?,?,?)",
                                   (a["call_id"], a["cache_write_30m_tokens"], a["cache_write_12h_tokens"]))
                if "committedNanousd" in self._settlement:
                    db.execute("CREATE TABLE phase_carry_commitment (committedNanousd INTEGER NOT NULL, "
                               "unresolvedReservedNanousd INTEGER NOT NULL, unresolvedCalls INTEGER NOT NULL)")
                    db.execute("INSERT INTO phase_carry_commitment VALUES (?,?,?)", (
                        self._settlement["committedNanousd"], self._settlement["unresolvedReservedNanousd"],
                        self._settlement["unresolvedCalls"]))

    def _carry_digest(self, carry, run_id, release_id):
        if (carry is not self._settlement or carry["runId"] != run_id or carry["releaseReceiptSha256"] != release_id
                or not carry.get("receiptSha256")):
            raise ValueError("Unverified phase settlement.")
        return carry["receiptSha256"]

    @classmethod
    def read_audit(cls, ledger_path):
        audit = super().read_audit(ledger_path)
        if "carryIn" in audit:
            from pathlib import Path
            with closing(sqlite3.connect(Path(ledger_path).resolve().as_uri() + "?mode=ro", uri=True)) as db:
                db.row_factory = sqlite3.Row
                if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='phase_carry_commitment'").fetchone():
                    audit["carryIn"].update(dict(db.execute("SELECT * FROM phase_carry_commitment").fetchone()))
        return audit

    def check_models(self, models=None):
        for model in self.rates if models is None else models:
            rates = self.rates[model]
            if self.checked.get(model, {}).get("available"):
                continue
            available, status = False, None
            try:
                response = self._get(MODELS_ENDPOINT + model,
                                     headers={"Authorization": "Bearer " + self._key},
                                     timeout=httpx.Timeout(6, connect=3), follow_redirects=False)
                status = response.status_code
                if status == 200:
                    info = response.json()
                    available = isinstance(info, dict) and info.get("id") == model and info.get("object") == "model"
            except (httpx.HTTPError, ValueError):
                pass
            self.checked[model] = {
                "model": model, "available": available, "httpStatus": status,
                "purpose": "image" if model == NANO else "text", "dispatchAllowed": model not in DISCOVERY_ONLY,
                "inputPerMillionUsd": rates[0] / 1000, "cachedInputPerMillionUsd": rates[1] / 1000,
                "outputPerMillionUsd": rates[2] / 1000,
                "pricingUrl": "https://developers.openai.com/api/docs/models/" + re.sub(r"-\d{4}-\d{2}-\d{2}$", "", model),
            }
            if model in self.cache_write_rates:
                short, long = self.cache_write_rates[model]
                self.checked[model].update(cacheWrite30mPerMillionUsd=short/1000, cacheWrite12hPerMillionUsd=long/1000)
        return {"models": list(self.checked.values())}

    def require_checked(self, model):
        if (not isinstance(model, str) or model in DISCOVERY_ONLY
                or not self.checked.get(model, {}).get("available")):
            raise ValueError("Check account availability and select a model authorized for dispatch.")

    def call(self, **kwargs):
        image = kwargs.get("image_png")
        self.require_checked(self.text_model if image is None else self.image_model)
        limit = TEXT_OUTPUT_LIMIT if image is None else IMAGE_OUTPUT_LIMIT
        if type(kwargs.get("max_output_tokens", 1600)) is not int or kwargs.get("max_output_tokens", 1600) > limit:
            raise ValueError("The output ceiling exceeds the signed phase limit.")
        return super().call(**kwargs)

    def estimate(self, body):
        if set(body) != {"model", "calls", "kind"}:
            raise ValueError("Specify a model, call count and kind for the batch.")
        model, calls, kind = body["model"], body["calls"], body["kind"]
        self.require_checked(model)
        if (type(calls) is not int or not 1 <= calls <= self.call_limit
                or kind != ("image" if model == self.image_model else "text")):
            raise ValueError("Invalid batch size, kind or snapshot.")
        limit = IMAGE_OUTPUT_LIMIT if kind == "image" else TEXT_OUTPUT_LIMIT
        worst = calls * self.reservation(model, limit)
        with self._transaction() as db:
            count, committed, images = db.execute(
                "SELECT COUNT(*), COALESCE(SUM(COALESCE(cost,reserved)),0), "
                "COUNT(CASE WHEN model=? THEN 1 END) FROM attempts", (self.image_model,)).fetchone()
        remaining = self.nanousd_limit - committed
        return {"model": model, "kind": kind, "calls": calls, "maximumUsd": worst / BILLION,
                "remainingUsd": remaining / BILLION, "fits": worst <= remaining and calls + count <= self.call_limit
                and (kind != "image" or calls + images <= self.image_limit)}


def original_terms(receipt, public_key, manifest):
    return {"grant": RUN, "origin": ORIGIN, "callLimit": PhaseProvider.call_limit,
            "imageLimit": PhaseProvider.image_limit, "nanousdLimit": PhaseProvider.nanousd_limit,
            "steps": STEPS.copy(), "ratesNanousd": {k: list(v) for k, v in PHASE_RATES.items()},
            "cacheWriteRatesNanousd": {k: list(v) for k, v in CACHE_WRITE_RATES.items()},
            "discoveryOnlyModels": sorted(DISCOVERY_ONLY),
            "textOutputLimit": TEXT_OUTPUT_LIMIT, "imageOutputLimit": IMAGE_OUTPUT_LIMIT,
            "maxPromptBytes": PhaseProvider.max_prompt_bytes, "reservedInputTokens": PhaseProvider.reservation_input_tokens,
            "releaseReceiptSha256": release_digest(receipt), "cardManifestSha256": release_digest(manifest),
            "publicKeySha256": hashlib.sha256(public_key).hexdigest()}


def grant_terms(receipt, public_key, manifest):
    terms = original_terms(receipt, public_key, manifest)
    carry = continuation.load_settlement(receipt, public_key, manifest)
    if carry is not None:
        terms["carryIn"] = continuation.carry_terms(carry)
    return terms


def message_bytes(challenge, terms):
    if (not isinstance(challenge, dict) or set(challenge) != set(terms) | {"boot", "session"}
            or canonical({key: challenge[key] for key in terms}) != canonical(terms)
            or any(not isinstance(challenge[k], str) or not re.fullmatch(r"[a-f0-9]{64}", challenge[k])
                   for k in ("boot", "session"))):
        raise ValueError("Invalid signed phase terms.")
    return b"AMR Teams staging planning and cards v1\0" + canonical(challenge)


def challenge_bytes(challenge, receipt, public_key, manifest=CARD_MANIFEST):
    return message_bytes(challenge, grant_terms(receipt, public_key, manifest))


class PhaseEvaluation(AcceptanceEvaluation):
    run_id = RUN

    def __init__(self, ledger, receipt, public_key=PUBLIC_KEY, manifest=CARD_MANIFEST):
        super().__init__(ledger, receipt, public_key)
        self.manifest = manifest
        self.selection = None

    def provider_class(self, key, *, ledger_path):
        source = (self.receipt, public_bytes(self.public_key), self.manifest)
        return PhaseProvider(key, ledger_path=ledger_path, settlement_source=source)

    def _terms(self, public_key):
        return grant_terms(self.receipt, public_key, self.manifest)

    def _message(self, challenge, public_key):
        return challenge_bytes(challenge, self.receipt, public_key, self.manifest)

    def activate(self, session, proof):
        with self.lock:
            super().activate(session, proof)
            with self.provider._transaction() as db:
                db.execute("CREATE TABLE phase_manifest (digest TEXT NOT NULL)")
                db.execute("INSERT INTO phase_manifest VALUES (?)", (release_digest(self.manifest),))
                db.execute("CREATE TABLE phase_turns (id TEXT PRIMARY KEY, digest TEXT NOT NULL, reply BLOB)")

    def require_owner(self, session):
        if not self.configured() or self.closed or not self.holder(session):
            raise ValueError("This operation requires the active signing session.")

    def require_planner(self, session):
        self.require_owner(session)

    def active(self, session):
        return bool(self.selection and super().active(session))

    def select(self, body):
        if body == {"profile": "leadership-review"}:
            # Matched hosted exports favored Sol with seeded candidates. The usual
            # account check, signed step ceiling and ledger still authorize dispatch.
            body = {"model":SOL, "planningVariant":"seeded", "useVisualCards":False, "stepLimit":2}
        required = {"model", "planningVariant", "useVisualCards"}
        if (set(body) not in (required, required | {"stepLimit"})
                or not isinstance(body["planningVariant"], str) or body["planningVariant"] not in STEPS
                or type(body["useVisualCards"]) is not bool or body["model"] == NANO):
            raise ValueError("Invalid phase planner selection.")
        if "stepLimit" in body and (not self.provider or self.provider._settlement is None
                or type(body["stepLimit"]) is not int or not 1 <= body["stepLimit"] <= STEPS[body["planningVariant"]]):
            raise ValueError("The successor step limit must fit its signed planner variant.")
        self.provider.require_checked(body["model"])
        self.selection = dict(body)
        self.provider.text_model = body["model"]
        return dict(self.selection)

    def run_identified_turn(self, session, request_id, inputs, run):
        """A lost HTTP reply can be recovered without applying the turn to a changed draft."""
        if not isinstance(request_id, str) or not re.fullmatch(r"[a-zA-Z0-9._:-]{1,128}", request_id):
            raise ValueError("Invalid phase requestId.")
        with session.lock:
            self.require_planner(session)
            key = checksum([session.session_id, request_id])
            # Reset retires the old draft and its artifacts even though it preserves the grant.
            digest = checksum([session.folder.name, self.selection, inputs])
            with self.provider._transaction() as db:
                old = db.execute("SELECT digest,reply FROM phase_turns WHERE id=?", (key,)).fetchone()
                if old:
                    if old["digest"] != digest or old["reply"] is None:
                        raise ValueError("Phase turn already attempted. Reconcile history and audit before continuing.")
                    return json.loads(old["reply"])
                db.execute("INSERT INTO phase_turns VALUES (?,?,NULL)", (key, digest))
            reply = run()
            with self.provider._transaction() as db:
                db.execute("UPDATE phase_turns SET reply=? WHERE id=?", (canonical(reply), key))
            return reply

    def for_turn(self, session):
        selected = self.selection
        variant = (selected or {}).get("planningVariant", "seeded")
        step_limit = (selected or {}).get("stepLimit", STEPS[variant])
        sent = 0

        def approve():
            self.require_planner(session)
            if not selected or self.selection != selected or not self.provider.can_plan(**self.scope):
                raise ValueError("Select an available planning model with remaining budget.")

        def call(**kwargs):
            nonlocal sent
            with self.lock:
                approve()
                if kwargs.get("image_png") is not None or sent >= step_limit:
                    raise ValueError("The phase planning turn has reached its permitted text steps.")
                sent += 1
                return self.provider.call(**self.scope, **kwargs,
                                          cache_namespace=session.session_id if session.role in {"leadership", "anonymous"} else None)

        call.check_request = approve
        call.planning_variant = variant
        call.max_reasoning_steps = step_limit
        call.use_visual_cards = bool(selected and selected["useVisualCards"])
        return call

    def card(self, body):
        from .phase_cards import annotate_phase_card
        self.provider.require_checked(NANO)
        directory = os.getenv("PPT_AGENT_CARDS")
        if not directory:
            raise ValueError("Phase card storage is unavailable.")
        with self.provider._transaction() as db:
            signed_digest = db.execute("SELECT digest FROM phase_manifest").fetchone()[0]
        if release_digest(self.manifest) != signed_digest:
            raise ValueError("The reviewed card manifest has changed since activation.")

        def submit(**kwargs):
            if not isinstance(kwargs.get("image_png"), bytes):
                raise ValueError("The card request requires its pinned slide rendering.")
            return self.provider.call(**self.scope, **kwargs)

        card = annotate_phase_card(body, model=NANO, call=submit, directory=directory)
        usage = next((a for a in self.provider.audit()["attempts"] if a["call_id"] == card.get("call_id")), None)
        return {**card, "usage": usage}

    def audit(self):
        with self.lock:
            if not self.ledger.is_file():
                raise ValueError("No phase ledger is available on this boot.")
            with closing(sqlite3.connect(self.ledger.resolve().as_uri() + "?mode=ro", uri=True)) as db:
                release = db.execute("SELECT receipt_sha256 FROM acceptance_release").fetchone()[0]
                manifest = db.execute("SELECT digest FROM phase_manifest").fetchone()[0]
            audit = PhaseProvider.read_audit(self.ledger)
            return {**audit, "grant": RUN, "closed": self.closed or not self.provider,
                    "image_limit": PhaseProvider.image_limit, "image_calls": sum(
                        a["model"] == NANO for a in audit["attempts"]), "selection": self.selection,
                    "max_steps": STEPS.copy(), "releaseReceiptSha256": release, "cardManifestSha256": manifest}
