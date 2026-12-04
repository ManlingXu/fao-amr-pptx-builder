"""Run the PPT Builder dual-mode web app with isolated, temporary workspaces."""
from __future__ import annotations

import argparse
import hmac
import json
import os
import re
import secrets
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import closing, contextmanager
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote
from urllib.request import Request as URLRequest, urlopen

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from fastapi import FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

from presentation_search.templates import MAX_TEMPLATE_BYTES

COOKIE = "ppt_studio_session"
LOCAL = {"localhost", "127.0.0.1", "::1"}
TTL = 4 * 3600
MAX_PREVIEW_SNAPSHOTS = 4


def utc():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def positive_env(name, default, minimum=0):
    value = int(os.environ.get(name, default))
    if value < minimum:
        raise ValueError(f"{name} must be at least {minimum}.")
    return value


class Budget:
    """Reserve before network I/O. Failed/incomplete requests keep their reservation."""

    def __init__(self, path):
        self.path = path
        self.calls = positive_env("PPT_STUDIO_MAX_CALLS", 12)
        self.tokens = positive_env("PPT_STUDIO_TOKEN_BUDGET", 60000)
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS ledger (id INTEGER PRIMARY KEY, calls INTEGER, tokens INTEGER)")
            db.execute("INSERT OR IGNORE INTO ledger VALUES (1, 0, 0)")

    def reserve(self, prompt, max_output_tokens):
        if not isinstance(prompt, str) or not isinstance(max_output_tokens, int) or max_output_tokens <= 0:
            raise ValueError("Invalid model reservation.")
        # UTF-8 byte length conservatively bounds ordinary text token counts.
        amount = len(prompt.encode("utf-8")) + max_output_tokens + 256
        with closing(sqlite3.connect(self.path)) as db, db:
            changed = db.execute(
                "UPDATE ledger SET calls=calls+1, tokens=tokens+? WHERE id=1 AND calls<? AND tokens+?<=?",
                (amount, self.calls, amount, self.tokens),
            ).rowcount
        if not changed:
            raise ValueError("OpenAI request declined. The host's call or token allowance is exhausted.")
        return True

    def usage(self):
        with closing(sqlite3.connect(self.path)) as db:
            calls, tokens = db.execute("SELECT calls,tokens FROM ledger WHERE id=1").fetchone()
        return {"model_calls": calls, "tokens_reserved": tokens}


@dataclass
class Session:
    role: str
    folder: Path
    service: object
    state: object
    session_id: str = field(default_factory=lambda: secrets.token_hex(10))
    lock: object = field(default_factory=threading.RLock)
    touched: float = field(default_factory=time.monotonic)
    files: dict = field(default_factory=dict)
    retired: bool = False


class StudioHost:
    def __init__(self, corpus, workspace, ledger_dir, *, tunnel=False, service_factory=None,
                 evidence_manifest=None, originals_dir=None, evidence_catalogue=None):
        self.corpus = Path(corpus)
        self.workspace = Path(workspace)
        self.workspace.mkdir(mode=0o700, parents=True, exist_ok=True)
        ledger_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.budget = Budget(ledger_dir / "budget.sqlite3")
        if os.getenv("PPT_STUDIO_USE_CONTEXT","public") == "fao-internal-noncommercial-demo":
            if not os.getenv("PPT_STUDIO_USER_PASSWORD") or os.getenv("PPT_STUDIO_PUBLIC_GUESTS") == "1":
                raise ValueError("Controlled demonstration use requires a guest password and private sessions.")
        self.passwords = {}
        self.local_auto = not tunnel and not os.environ.get("PPT_STUDIO_USER_PASSWORD")
        for role, key in (("user", "PPT_STUDIO_USER_PASSWORD"), ("developer", "PPT_STUDIO_ADMIN_PASSWORD")):
            value = os.environ.get(key) or secrets.token_urlsafe(20)
            if len(value) < 12:
                raise ValueError(f"{key} needs at least 12 characters.")
            self.passwords[role] = value
        if self.passwords["user"] == self.passwords["developer"]:
            raise ValueError("Set different user and developer passwords.")
        self.personal_password = os.getenv("PPT_AGENT_PERSONAL_PASSWORD", "")
        if self.personal_password and (len(self.personal_password) < 16 or self.personal_password in
                {*self.passwords.values(), os.getenv("PPT_AGENT_EVALUATION_TOKEN"), os.getenv("PPT_STAGE_UPLOAD_TOKEN")}):
            raise ValueError("Set a distinct personal trial password of at least 16 characters.")
        self.tunnel = tunnel
        self.remote_host = None
        self.service_factory = service_factory
        self.evidence_views = {}
        self.evidence_config = ({"evidence_manifest": evidence_manifest, "originals_dir": originals_dir,
                                 "evidence_catalogue": evidence_catalogue} if evidence_manifest else {})
        self.lock = threading.RLock()
        self.native_worker = threading.BoundedSemaphore(1)
        self.native_capacity = threading.BoundedSemaphore(2)
        self.sessions = {}
        from presentation_search.native_evaluation import NativeEvaluation
        from presentation_search.acceptance_evaluation import AcceptanceEvaluation
        from presentation_search.phase_evaluation import PhaseEvaluation
        from presentation_search.leadership_access import LeadershipAccess
        from presentation_search.personal_restore import PersonalRestore
        self.evaluation = NativeEvaluation(ledger_dir/"agent-evaluation.sqlite",
                ROOT/"examples/corpus_release/receipt.json", ROOT/"examples/corpus_release/integrated-holdouts.json",
                continuation_path=(ROOT/"examples/corpus_release/staging-continuation.json" if
                    os.getenv("RENDER") == "true" or os.getenv("PPT_AGENT_CONTINUATION_REQUIRED") == "1" else None))
        self.acceptance = AcceptanceEvaluation(ledger_dir / "automated-acceptance.sqlite",
                self.evaluation.receipt, ROOT / "examples/corpus_release/staging-acceptance.pub")
        self.phase = PhaseEvaluation(ledger_dir / "staging-planning-cards.sqlite", self.evaluation.receipt)
        self.leadership = LeadershipAccess(ledger_dir, self.phase, {
            *self.passwords.values(), self.personal_password, os.getenv("PPT_AGENT_EVALUATION_TOKEN"),
            os.getenv("PPT_STAGE_UPLOAD_TOKEN"), os.getenv("OPENAI_API_KEY")})
        self.personal_restore = PersonalRestore(self.evaluation, ledger_dir / "restored-personal.sqlite",
            ROOT / "examples/corpus_release/personal-restore-receipt.json", ROOT / "examples/corpus_release/personal-restore.pub")
        self.events = deque(maxlen=80)
        self.timestamps = {}
        self.rpm = positive_env("PPT_STUDIO_RPM", 30, 1)
        self.started = time.monotonic()
        self.stats = {"decks": None, "slides": None}
        self.stop_token = secrets.token_urlsafe(36)
        self.shutdown = lambda: None

    def evidence(self, *, public=False):
        with self.lock:
            if not self.evidence_config:
                return None
            current = self.evidence_views.get(public)
            if current is not None and current.is_current():
                return current
            shared = self.evidence_views.get(not public)
            if shared is not None and shared.is_current():
                current = shared.policy_view(public_session=public)
            else:
                from presentation_search.studio_evidence import StudioEvidence
                current = StudioEvidence(
                    self.evidence_config["evidence_manifest"],
                    self.evidence_config["originals_dir"] or self.corpus / "presentations",
                    self.evidence_config["evidence_catalogue"] or self.corpus / "verified.csv",
                    public_session=public)
            self.evidence_views[public] = current
            return current

    @contextmanager
    def native_slot(self, needed):
        if not needed:
            yield
            return
        busy = HTTPException(503, "Another presentation is processing. Retry shortly.", headers={"Retry-After": "5"})
        if not self.native_capacity.acquire(blocking=False):
            raise busy
        try:
            if not self.native_worker.acquire(timeout=45):
                raise busy
            try:
                yield
            finally:
                self.native_worker.release()
        finally:
            self.native_capacity.release()

    def enabled(self, role):
        return bool(not self.evidence_config and os.getenv("PPT_STUDIO_ENABLE_OPENAI") == "1" and os.getenv("OPENAI_API_KEY")
                    and (role == "developer" or role == "user" and os.getenv("PPT_STUDIO_GUEST_OPENAI") == "1"))

    def release(self, s, *, preserve_grant=False):
        # A file or turn already in progress may finish before its directory is reclaimed.
        with s.lock:
            if not preserve_grant:
                for grant in (self.acceptance, self.phase):
                    if grant.holder(s):
                        grant.close(s)
            s.retired = True
            shutil.rmtree(s.folder, ignore_errors=True)

    def new(self, role, *, replace_token=None):
        gateway_evidence = None
        if role in {"anonymous", "leadership"}:
            gateway_evidence = self.evidence(public=role == "anonymous")
            if gateway_evidence is None:
                raise ValueError("The reviewed presentation evidence is unavailable.")
            self.leadership.open(role, gateway_evidence, self.evaluation.verify_inputs)
        now = time.monotonic()
        with self.lock:
            for key, prev in list(self.sessions.items()):
                if prev.touched + TTL < now and prev.lock.acquire(blocking=False):
                    try:
                        self.sessions.pop(key)
                        self.release(prev)
                    finally:
                        prev.lock.release()
            previous = self.sessions.get(replace_token)
            if replace_token is not None and (previous is None or previous.role != role):
                raise HTTPException(401, "This session has ended.")
            if previous is None and len(self.sessions) >= 64:
                raise HTTPException(429, "The host has reached its active-session limit.")
            folder = Path(tempfile.mkdtemp(dir=self.workspace, prefix="brief-"))
            try:
                factory = self.service_factory
                if factory is None or gateway_evidence is not None:
                    from presentation_search.studio_service import StudioService
                    evidence = gateway_evidence if gateway_evidence is not None else self.evidence()
                    service = StudioService(self.corpus, folder, evidence=evidence)
                else:
                    service = factory(self.corpus, folder, **self.evidence_config)
                s = Session(role, folder, service, service.new_session())
            except Exception:
                shutil.rmtree(folder, ignore_errors=True)
                raise
            token = secrets.token_urlsafe(32)
            self.sessions[token] = s
            if previous is not None:
                del self.sessions[replace_token]
        if previous is not None:
            self.release(previous)
        return token, s

    def lookup(self, request, required=True):
        with self.lock:
            s = self.sessions.get(request.cookies.get(COOKIE))
            gateway_role = "anonymous" if getattr(request.state, "anonymous_session", False) else (
                "leadership" if getattr(request.state, "leadership_gateway", False) else None)
            session_scope = s.role if s and s.role in {"anonymous", "leadership"} else None
            if (s and session_scope == gateway_role and not s.retired and s.touched + TTL >= time.monotonic()
                    and (s.role != "anonymous" or s.service.evidence.is_current())):
                s.touched = time.monotonic()
                return s
        if required:
            raise HTTPException(401, "Sign in to this local host.")
        return None

    def sign_in(self, request, role):
        # Changing mode should keep the conversation and its downloads. Rotate the
        # authentication cookie after successful password verification.
        previous = request.cookies.get(COOKIE)
        s = self.lookup(request, False)
        if s is not None:
            with s.lock, self.lock:
                if self.sessions.get(previous) is s and s.touched + TTL >= time.monotonic():
                    del self.sessions[previous]
                    token = secrets.token_urlsafe(32)
                    s.role = role
                    s.touched = time.monotonic()
                    self.sessions[token] = s
                    return token, s
        return self.new(role)

    def remove(self, request, *, preserve_grant=False):
        with self.lock:
            old = self.lookup(request, False)
            if old:
                self.sessions.pop(request.cookies[COOKIE])
        if old:
            self.release(old, preserve_grant=preserve_grant)

    def limit(self, request, bucket, ceiling):
        ip = request.client.host if request.client else "local"
        if self.remote_host and request.url.hostname == self.remote_host:
            ip = request.headers.get("cf-connecting-ip", ip)
        key = (bucket, ip)
        now = time.monotonic()
        with self.lock:
            # Discard expired windows even when a visitor never comes back.
            for stale in [k for k, q in self.timestamps.items() if q[-1] <= now - 60]:
                del self.timestamps[stale]
            q = self.timestamps.setdefault(key, deque())
            while q and q[0] <= now - 60:
                q.popleft()
            if len(q) >= ceiling:
                raise HTTPException(429, "Too many requests. Try again in one minute.")
            q.append(now)

    def record(self, action, outcome):
        with self.lock:
            self.events.appendleft({"time": utc(), "action": action, "outcome": outcome})

    def status(self, s):
        role = s.role if s else None
        native_agent = (self.evaluation.active(s) or self.acceptance.active(s) or self.phase.active(s)
                        or self.leadership.active(s))
        return {"authenticated": bool(s), "role": role, "sessionId": s.session_id if s else None,
                "requiresLogin": not bool(s), "modelAvailable": self.enabled(role) or native_agent,
                "nativeAgent":native_agent,
                "ownerBrowserHandoff":bool(s and s.role == "user" and self.phase.configured()),
                "personalTrial":self.evaluation.personal_status(s),
                "runtime": "local", "tunnelEnabled": self.tunnel}

    def present(self, s, result):
        if self.evidence_config:
            status = self.status(s)
            result.update(nativeAgent=status["nativeAgent"], personalTrial=status["personalTrial"])
        if result.get("native_reuse") and result.get("slides"):
            result["preview_pptx_url"]="/api/preview/deck.pptx"
        for slide in result.get("slides", []):
            if slide.get("visual") and self.evidence_config:
                page_id = quote(slide["id"], safe="")
                object_id = quote(slide["visual"]["object_id"], safe="")
                slide["visual_url"] = f"/api/preview/{page_id}/{object_id}"
        versions = []
        for version in result.get("versions", []):
            vid = str(version["id"])
            links = {}
            for kind, name in version["files"].items():
                # Only files explicitly returned by the exporter are ever served.
                name = str(name)
                if vid != Path(vid).name or name != Path(name).name:
                    raise ValueError("The exporter returned an unexpected filename.")
                path = (s.folder / vid / name).resolve()
                if not path.is_relative_to(s.folder.resolve()) or not path.is_file():
                    raise ValueError("The exporter returned an unavailable file.")
                s.files[(vid, name)] = path
                links[kind] = f"/api/files/{quote(vid, safe='')}/{quote(name, safe='')}"
            versions.append({**version, "files": links})
        stats = result.get("stats", {})
        with self.lock:
            self.stats.update({k: stats[k] for k in ("decks", "slides") if k in stats})
        return {**result, "versions": versions, "sessionId": s.session_id}


async def bounded_body(request, limit):
    data = bytearray()
    async for part in request.stream():
        if len(data) + len(part) > limit:
            raise HTTPException(413, "File or message exceeds the size limit.")
        data.extend(part)
    return bytes(data)


async def payload(request, limit=65536):
    if request.headers.get("content-type", "").split(";")[0] != "application/json":
        raise HTTPException(415, "Send a JSON object.")
    try:
        value = json.loads(await bounded_body(request, limit))
    except (ValueError, UnicodeDecodeError):
        raise HTTPException(400, "Invalid JSON.")
    if not isinstance(value, dict):
        raise HTTPException(400, "Expected a JSON object.")
    return value


def create_app(host: StudioHost, *, render_teams=False):
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    assets = ROOT / "studio"
    if render_teams:
        if not host.evidence_config or host.tunnel:
            raise ValueError("Render Teams staging requires a local evidence manifest and loopback host.")
        assets = ROOT / "deploy/render/vendor/studio/dist"
        from presentation_search.native_preview import renderer, rendered_page
        preview_command = renderer()

        @app.get("/internal/ready", include_in_schema=False)
        def ready():
            try:
                evidence = host.evidence()
                if not evidence.pages:
                    raise ValueError("Empty release")
            except (OSError, ValueError, KeyError, sqlite3.Error):
                raise HTTPException(503, "Evidence release unavailable.")
            return Response(status_code=204)

        @app.get("/edition.js")
        def native_edition():
            return Response("window.BROWSER_EDITION=false;window.NATIVE_TEAMS=true;"
                            + "window.NATIVE_RENDERED_PAGES=" + json.dumps(bool(preview_command)) + ";"
                            + "window.NATIVE_WORKSTATION_RENDERER=" + json.dumps(bool(os.getenv("PPT_STUDIO_PREVIEW_ARTIFACT_MODULE"))) + ";",
                            media_type="text/javascript", headers={"Cache-Control": "no-store"})

        @app.get("/public-origins.js")
        def local_origins():
            return Response("window.PPT_PUBLIC_ORIGINS={};", media_type="text/javascript")

        @app.get("/api/rendered/{version}/{page}.png")
        def preview_image(req: Request, version: str, page: int):
            session = host.lookup(req)
            with session.lock, host.native_slot(True):
                source = session.files.get((version, "brief.pptx"))
                if session.retired or source is None or not source.is_file():
                    raise HTTPException(404, "Presentation unavailable in this session.")
                try:
                    session.service.evidence.check_current()
                    image = rendered_page(source, source.parent / "rendered", page, preview_command)
                    return Response(image.read_bytes(), media_type="image/png")
                except (ValueError, OSError, subprocess.SubprocessError):
                    raise HTTPException(409, "Page rendering unavailable. Download the editable PowerPoint for inspection.")

    @app.middleware("http")
    async def boundary(req, next_handler):
        hostname = req.url.hostname
        if hostname not in LOCAL and (not host.remote_host or hostname != host.remote_host):
            return JSONResponse({"detail": "Unrecognized host."}, 403)
        token = req.headers.get("x-amr-leadership-gateway")
        req.state.leadership_gateway = bool(render_teams and host.leadership.gateway(token))
        if token is not None and not req.state.leadership_gateway:
            return JSONResponse({"detail": "Leadership gateway unavailable."}, 403)
        protocol = req.headers.get("x-amr-public-session")
        req.state.anonymous_session = req.state.leadership_gateway and protocol == "anonymous-v1"
        if protocol is not None and not req.state.anonymous_session:
            return JSONResponse({"detail": "Public gateway unavailable."}, 403)
        if req.method == "POST":
            origin = req.headers.get("origin")
            expected = ("https" if hostname not in LOCAL else "http") + "://" + req.headers.get("host", "")
            if ((req.state.anonymous_session or origin) and origin != expected
                    or req.headers.get("sec-fetch-site") == "cross-site"):
                return JSONResponse({"detail": "Same-origin requests are required."}, 403)
        response = await next_handler(req)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Frame-Options"] = "DENY"
        if req.url.path.startswith("/api/") or req.url.path.endswith("studio-config.json"):
            response.headers["Cache-Control"] = "private, no-store"
        return response

    def session_status(req, s):
        return {**host.status(s), "leadershipGateway": req.state.leadership_gateway,
                "anonymousSession": req.state.anonymous_session, "requiresLogin": not s and not req.state.anonymous_session}

    def signed(req, token, s):
        response = JSONResponse(session_status(req, s))
        response.set_cookie(COOKIE, token, max_age=TTL, httponly=True, samesite="strict",
                            secure=req.url.hostname not in LOCAL, path="/")
        return response

    if render_teams:
        # A transfer only attaches a browser to an existing session on this boot.
        # Losing this table cannot restore a session, a grant or its spend ledger.
        transfers = {}

        @app.post("/api/owner-handoff/prepare")
        async def prepare_browser(req: Request):
            session = host.lookup(req)
            if (session.role != "user" or host.local_auto or not host.phase.configured()
                    or not host.evaluation.authenticate(req.headers.get("x-amr-evaluation"))
                    or host.evaluation.personal_holder(session) or host.evaluation.operator_active(session)
                    or host.acceptance.holder(session)):
                raise HTTPException(403, "Owner browser handoff is unavailable.")
            if await payload(req) != {}:
                raise HTTPException(400, "Expected an empty handoff request.")
            token = req.cookies[COOKIE]
            with host.lock:
                now = time.monotonic()
                for code in [c for c, (t, expiry) in transfers.items() if expiry <= now or t == token]:
                    del transfers[code]
                code = secrets.token_urlsafe(32)
                transfers[code] = (token, now + 60)
            return {"code": code}

        @app.post("/api/owner-handoff/claim")
        async def claim_browser(req: Request):
            if req.headers.get("content-type", "").split(";")[0] != "application/x-www-form-urlencoded":
                raise HTTPException(415, "Open the session from your owner access page.")
            match = re.fullmatch(rb"code=([A-Za-z0-9_-]{43})", await bounded_body(req, 128))
            with host.lock:
                transfer = transfers.pop(match[1].decode("ascii"), None) if match else None
                now = time.monotonic()
                token = transfer[0] if transfer and transfer[1] > now else None
                session = host.sessions.get(token)
                if not session or session.retired or session.touched + TTL <= now:
                    raise HTTPException(410, "This browser handoff has expired. Open your owner access page again.")
            return signed(req, token, session)

    @app.get("/api/status")
    @app.get("/api/session")
    def status(req: Request):
        s = host.lookup(req, False)
        if s is None and host.local_auto and not req.state.leadership_gateway:
            host.limit(req, "sessions", 20)
            token, s = host.new("user")
            return signed(req, token, s)
        return session_status(req, s)

    def open_gateway_session(role, replace_token=None):
        try:
            return host.new(role, replace_token=replace_token)
        except (ValueError, RuntimeError) as exc:
            raise HTTPException(409, str(exc)) from None
        except (sqlite3.Error, OSError):
            raise HTTPException(503, "Presentation planning is temporarily unavailable.") from None

    @app.post("/api/session")
    async def open_anonymous(req: Request):
        if not req.state.anonymous_session or host.local_auto or not host.evidence_config:
            raise HTTPException(404, "Unknown Studio API route.")
        if await payload(req, 32) != {}:
            raise HTTPException(400, "Expected an empty session request.")
        session = host.lookup(req, False)
        if session:
            return session_status(req, session)
        host.limit(req, "sessions", 20)
        token, session = await run_in_threadpool(open_gateway_session, "anonymous")
        return signed(req, token, session)

    @app.post("/api/login")
    async def login(req: Request):
        if req.state.anonymous_session:
            raise HTTPException(404, "Unknown Studio API route.")
        host.limit(req, "login", 12)
        body = await payload(req)
        role, password = body.get("role", "user"), body.get("password")
        previous = host.lookup(req, False)
        if req.state.leadership_gateway or role == "leadership":
            access = host.leadership
            if (not req.state.leadership_gateway or role != "leadership" or host.local_auto
                    or not host.evidence_config or set(body) != {"role", "password"}
                    or not access.authenticate(password)):
                raise HTTPException(401, "Check the leadership password.")
            token, session = await run_in_threadpool(open_gateway_session, "leadership", req.cookies[COOKIE] if previous else None)
            return signed(req, token, session)
        if (role == "user" and body.get("participantOnly") is not True and render_teams and host.evidence_config and not host.local_auto
                and os.getenv("PPT_STUDIO_USE_CONTEXT") == "fao-internal-noncommercial-demo"
                and host.personal_password and isinstance(password, str)
                and hmac.compare_digest(host.personal_password.encode(), password.encode())):
            def claim():
                if not host.evaluation.claimable():
                    raise ValueError("The personal session is unavailable.")
                host.evaluation.verify_inputs(host.evidence())
                token, session = host.new("user")
                try:
                    host.evaluation.claim(session)
                except Exception:
                    with host.lock:
                        host.sessions.pop(token, None)
                    host.release(session)
                    raise
                host.remove(req)
                return token, session
            try:
                token, session = await run_in_threadpool(claim)
            except ValueError as exc:
                raise HTTPException(409, str(exc)) from None
            return signed(req, token, session)
        if body.get("personalOnly") is True:
            raise HTTPException(401, "Check the personal trial password and that your offer is active.")
        if role not in ("developer", "user") or not isinstance(password, str) or not hmac.compare_digest(
                host.passwords[role].encode(), password.encode()):
            host.record("Sign in", "Declined")
            raise HTTPException(401, "Check the role and password.")
        host.evaluation.end_personal(previous)
        if host.acceptance.holder(previous):
            host.acceptance.close(previous)
        if host.phase.holder(previous):
            host.phase.close(previous)
        token, s = await run_in_threadpool(host.sign_in, req, role)
        host.record("Sign in", "Accepted")
        return signed(req, token, s)

    @app.post("/api/logout")
    async def logout(req: Request):
        await payload(req)
        previous = host.lookup(req, False)
        host.evaluation.end_personal(previous)
        if host.acceptance.holder(previous):
            host.acceptance.close(previous)
        if previous:
            await run_in_threadpool(host.remove, req)
        response = JSONResponse(session_status(req, None))
        response.delete_cookie(COOKIE, path="/", httponly=True, samesite="strict")
        return response

    @app.post("/api/reset")
    async def reset(req: Request):
        s = host.lookup(req)
        host.limit(req, "sessions", 20)
        await payload(req)
        if host.leadership.holder(s):
            token, fresh = await run_in_threadpool(open_gateway_session, s.role, req.cookies[COOKIE])
            return signed(req, token, fresh)
        with s.lock, host.evaluation.lock:
            if s.retired:
                raise HTTPException(401, "Session ended.")
            operator = host.evaluation.operator_active(s)
            personal = host.evaluation.personal_session(s)
            signed_id = s.session_id if host.acceptance.holder(s) or host.phase.holder(s) else None
            host.remove(req, preserve_grant=bool(signed_id))
            token, s = host.new(s.role)
            if operator:
                host.evaluation.owner=s.session_id
            if personal:
                host.evaluation.personal_owner=s.session_id
            if signed_id:
                # The signed operator starts a fresh chat and rotates the HTTP cookie.
                # Its grant remains bound to the same operator session and ledger.
                s.session_id = signed_id
        return signed(req, token, s)

    @app.post("/api/evaluation/{operation}")
    async def evaluate(req: Request, operation: str):
        session=host.lookup(req)
        if (not render_teams or not host.evidence_config or session.role!="user" or host.local_auto
                or os.getenv("PPT_STUDIO_USE_CONTEXT")!="fao-internal-noncommercial-demo"
                or not host.evaluation.authenticate(req.headers.get("x-amr-evaluation"))):
            raise HTTPException(403,"Operator authorization is required.")
        body = await payload(req)
        def run():
            with session.lock:
                if session.retired:
                    raise HTTPException(401,"Session ended.")
                if operation=="challenge":
                    return host.evaluation.challenge(session)
                if operation=="activate":
                    if host.acceptance.holder(session) or host.phase.holder(session):
                        raise HTTPException(403,"Use a separate session for the historical evaluation.")
                    if not host.evaluation.operator_active(session) and not host.evaluation.closed:
                        host.evaluation.verify_inputs(host.evidence())
                    host.evaluation.activate(session,proof=body)
                    return {"active":True}
                # The operator token remains necessary to read this boot's ledger
                # after handoff. Reading it never claims or reactivates a grant.
                active = host.evaluation.operator_active(session)
                if operation=="audit" and (active or host.evaluation.closed and host.evaluation.provider):
                    return {**host.evaluation.provider.audit(),"releaseReceiptSha256":host.evaluation.scope["release_id"]}
                if not active:
                    raise HTTPException(403,"This session has no active evaluation.")
                if operation=="card":
                    return host.evaluation.next_card(session)
                if operation=="close":
                    from presentation_search.knowledge_cards import KnowledgeCardStore
                    directory = os.getenv("PPT_AGENT_CARDS")
                    cards = KnowledgeCardStore(directory).export_observations() if directory else []
                    allow_personal=body.get("allowPersonal",True)
                    if type(allow_personal) is not bool:
                        raise HTTPException(400,"Invalid personal handoff option.")
                    offer=host.evaluation.close(allow_personal=bool(host.personal_password) and allow_personal)
                    return {**host.evaluation.provider.audit(),"releaseReceiptSha256":host.evaluation.scope["release_id"],
                            "personalTrial":offer, "knowledgeCards":cards}
                raise HTTPException(404,"Unknown evaluation operation.")
        try:
            return await run_in_threadpool(run)
        except (ValueError,RuntimeError) as exc:
            raise HTTPException(409,str(exc)) from exc

    @app.post("/api/acceptance/{operation}")
    async def accept(req: Request, operation: str):
        session = host.lookup(req)
        grant = host.acceptance
        if (not render_teams or not host.evidence_config or host.local_auto or session.role != "user"
                or not grant.configured() or not host.evaluation.authenticate(req.headers.get("x-amr-evaluation"))):
            raise HTTPException(403, "Staging operator authorization is required.")
        body = await payload(req)

        def run():
            with session.lock:
                if session.retired or session.role != "user":
                    raise HTTPException(401, "Session ended.")
                if operation == "audit" and not body:
                    return grant.audit()
                if operation == "close" and not body:
                    grant.close(session)
                    return grant.audit()
                if (host.evaluation.personal_holder(session) or host.evaluation.owner == session.session_id
                        or host.phase.holder(session)):
                    raise HTTPException(403, "Use a separate operator session for this grant.")
                if operation == "challenge" and not body:
                    host.evaluation.verify_inputs(host.evidence())
                    return grant.challenge(session)
                if operation == "activate":
                    host.evaluation.verify_inputs(host.evidence())
                    grant.activate(session, body)
                    return {"active": True}
                raise HTTPException(400, "Invalid acceptance operation or parameters.")
        try:
            return await run_in_threadpool(run)
        except (ValueError, RuntimeError) as exc:
            raise HTTPException(409, str(exc)) from None
        except (OSError, sqlite3.Error):
            raise HTTPException(503, "Staging acceptance records are unavailable.") from None

    @app.post("/api/phase/{operation}")
    async def phase_control(req: Request, operation: str):
        session = host.lookup(req)
        grant = host.phase
        if (not render_teams or not host.evidence_config or host.local_auto or session.role != "user"
                or host.leadership.enabled and operation not in {"audit", "close"}
                or not grant.configured() or not host.evaluation.authenticate(req.headers.get("x-amr-evaluation"))):
            raise HTTPException(403, "Staging operator authorization is required.")
        if operation not in {"challenge", "activate", "models", "select", "estimate", "card", "audit", "close"}:
            raise HTTPException(404, "Unknown phase operation.")
        body = await payload(req, 4 * 1024 * 1024 if operation == "card" else 65536)

        def run():
            with session.lock, grant.lock:
                if (session.retired or session.role != "user" or host.acceptance.holder(session)
                        or host.evaluation.personal_holder(session) or host.evaluation.owner == session.session_id):
                    raise HTTPException(403, "Use a separate signing session for this phase.")
                if operation in {"challenge", "models", "audit", "close"} and body:
                    raise HTTPException(400, "The operation requires an empty JSON object.")
                if operation in {"challenge", "activate"}:
                    host.evaluation.verify_inputs(host.evidence())
                    if operation == "challenge":
                        return grant.challenge(session)
                    grant.activate(session, body)
                    return {"active": True}
                if operation == "audit":
                    return grant.audit()
                if operation == "close":
                    grant.close(session)
                    return grant.audit()
                grant.require_owner(session)
                if operation == "models":
                    return grant.provider.check_models()
                if operation == "select":
                    return grant.select(body)
                if operation == "estimate":
                    return grant.provider.estimate(body)
                return grant.card(body)
        try:
            return await run_in_threadpool(run)
        except (ValueError, RuntimeError) as exc:
            raise HTTPException(409, str(exc)) from None
        except (OSError, sqlite3.Error):
            raise HTTPException(503, "Staging phase records are unavailable.") from None

    @app.post("/api/personal-restore/{operation}")
    async def restore_personal(req: Request, operation: str):
        session = host.lookup(req)
        if (not render_teams or host.local_auto or not host.evidence_config or not host.personal_password
                or not host.acceptance.configured() or session.role != "user" or host.acceptance.holder(session)
                or host.phase.holder(session)
                or not host.evaluation.authenticate(req.headers.get("x-amr-evaluation"))):
            raise HTTPException(403, "Staging operator authorization is required.")
        body = await payload(req)

        def run():
            with session.lock:
                if (session.retired or session.role != "user" or host.acceptance.holder(session)
                        or host.phase.holder(session)):
                    raise HTTPException(403, "A separate operator session is required.")
                host.evaluation.verify_inputs(host.evidence())
                if operation == "challenge" and not body:
                    return host.personal_restore.challenge(session)
                if operation == "activate":
                    return host.personal_restore.activate(session, body)
                raise HTTPException(400, "Invalid personal restore operation.")
        try:
            return await run_in_threadpool(run)
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from None
        except (OSError, sqlite3.Error):
            raise HTTPException(503, "Personal restore records are unavailable.") from None

    def present_turn(s, action, message, settings, selection=None, *, admitted=False):
        with s.lock, host.native_slot(render_teams and action != "history" and not admitted):
            if s.retired:
                raise HTTPException(401, "This session has ended.")
            # The personal owner can finish a deterministic export even after the last
            # planning turn. The callback below checks the entitlement before any reasoning.
            acceptance_session = host.acceptance.holder(s)
            phase_planner = host.leadership if host.leadership.holder(s) else host.phase
            phase_session = phase_planner.holder(s)
            native_session = (host.evaluation.operator_active(s) or host.evaluation.personal_holder(s)
                              or acceptance_session or phase_session)
            if settings.get("model") == "openai" and not (host.enabled(s.role) or native_session):
                raise HTTPException(403, "OpenAI is disabled for this role.")
            custom = s.folder / "template.pptx"
            def authorize_model(prompt, max_output_tokens):
                if not host.enabled(s.role):
                    raise ValueError("OpenAI is disabled for this role.")
                return host.budget.reserve(prompt, max_output_tokens)
            try:
                if action == "history":
                    data = s.service.snapshot(s.state)
                else:
                    extras = {"selection": selection} if selection is not None else {}
                    if phase_session:
                        extras["agent_call"] = phase_planner.for_turn(s)
                    elif acceptance_session:
                        extras["agent_call"] = host.acceptance.for_turn(s)
                    elif native_session:
                        extras["agent_call"] = host.evaluation.for_turn(s,message)
                    data = s.service.turn(s.state, message, settings, action=action, reserve_model=authorize_model,
                                          template_path=custom if custom.is_file() else None, **extras)
                response = host.present(s, data)
            except ValueError as exc:
                host.record(action, "Declined")
                raise HTTPException(400, str(exc))
            except (OSError, RuntimeError) as exc:
                host.record(action, "Failed")
                raise HTTPException(503, "The local engine could not finish this operation. Check the source files or model configuration.") from exc
            if action != "history":
                host.record(action, "Completed")
            return response

    @app.get("/api/history")
    def history(req: Request):
        return present_turn(host.lookup(req), "history", "", {})

    @app.get("/api/preview/cards/{version}/{page}")
    def preview_card(req: Request, version: str, page: int):
        from presentation_search.phase_cards import PhaseCardStore
        s = host.lookup(req)
        with s.lock:
            if s.retired or not host.evidence_config or not 1 <= page <= 20:
                raise HTTPException(404, "Presentation page unavailable in this session.")
            if version == "preview":
                index = page - 1 - s.service._cover_count(s.state)
                if not s.service._native(s.state) or not 0 <= index < len(s.state.selected):
                    return Response(status_code=204)
                row = s.state.selected[index]
                locator = row["deck_id"], row["source_hash"], row["slide_number"]
            else:
                ledger = s.files.get((version, "source-report.json"))
                if ledger is None or not ledger.is_file():
                    raise HTTPException(404, "Presentation version unavailable in this session.")
                rows = json.loads(ledger.read_bytes())
                if page > len(rows) or rows[page-1].get("outputSlide") != page:
                    raise HTTPException(404, "Presentation page unavailable in this version.")
                row = rows[page-1]
                if row.get("kind") != "source_slide":
                    return Response(status_code=204)
                locator = row["source_id"], row["source_sha256"], row["original_page"]
            if not row.get("reuse_eligibility", {}).get("nativeReuse"):
                return Response(status_code=204)
            store = PhaseCardStore(os.getenv("PPT_AGENT_CARDS"), read_only=True)
            card = store.preview_card(*locator)
            if card is None:
                return Response(status_code=204)
            return JSONResponse(card, headers={"Cache-Control": "private, no-store"})

    @app.get("/api/preview/{page_id}/{object_id}")
    def picture(req: Request, page_id: str, object_id: str):
        from fastapi.responses import Response
        s = host.lookup(req)
        with s.lock:
            if s.retired or not host.evidence_config:
                raise HTTPException(404, "Picture unavailable in this session.")
            row = next((r for r in s.state.selected if r["slide_id"] == page_id and
                        (r.get("visual") or {}).get("object_id") == object_id), None)
            if row is None:
                raise HTTPException(404, "Picture unavailable in this session.")
            try:
                content = s.service.evidence.preview_picture(row)
            except (ValueError, OSError) as exc:
                raise HTTPException(409, "The approved original picture could not be verified.") from exc
            return Response(content, media_type=row["visual"]["asset_mime_type"], headers={"Cache-Control":"private, no-store"})

    @app.api_route("/api/preview/deck.pptx", methods=["GET","HEAD"])
    def preview_deck(req: Request):
        s=host.lookup(req)
        with s.lock, host.native_slot(render_teams):
            if s.retired or not host.evidence_config:
                raise HTTPException(404,"No native preview in this session.")
            try:
                from presentation_search.presentation_tools import execute_presentation_tool, presentation_signature
                upload = s.folder / "template.pptx"
                template = upload if upload.is_file() else None
                signature = presentation_signature(s.state, s.service._slides(s.state), template)
                version = "draft-" + signature
                key = (version, "brief.pptx")
                if key not in s.files:
                    preview = execute_presentation_tool(s.service,s.state,"PreviewPresentation",{},
                              authorized_action="PreviewPresentation",template_path=template)
                    source = s.folder / preview["artifact"]
                    snapshots = [item for item in s.files if item[0].startswith("draft-") and item[1]=="brief.pptx"]
                    if len(snapshots) >= MAX_PREVIEW_SNAPSHOTS:
                        expired = snapshots[0]
                        directory = s.files[expired].parent.resolve()
                        if directory.parent != (s.folder/"preview").resolve() or directory.name != expired[0]:
                            raise ValueError("Invalid draft snapshot directory.")
                        shutil.rmtree(directory)
                        del s.files[expired]
                    folder = source.parent / version
                    folder.mkdir(exist_ok=True)
                    snapshot = folder / "brief.pptx"
                    source.replace(snapshot)
                    s.files[key] = snapshot
                # Refresh this handle's position in the bounded session cache.
                snapshot = s.files.pop(key)
                s.files[key] = snapshot
                s.files[("preview","brief.pptx")] = snapshot
            except (ValueError,OSError) as exc:
                raise HTTPException(409,str(exc)) from exc
            response = download(req,version,"brief.pptx")
            response.headers["Content-Location"] = f"/api/files/{version}/brief.pptx"
            return response

    @app.get("/api/preview-assets/{name}")
    def preview_asset(req: Request,name: str):
        host.lookup(req)
        assets={"jszip.min.js":ROOT/"deploy/render/vendor/library/web/vendor/jszip.min.js",
                "deck-reader.js":ROOT/"deploy/render/vendor/studio/dist/deck-reader.js"}
        if name not in assets:
            raise HTTPException(404,"Unknown preview component.")
        return FileResponse(assets[name],media_type="application/javascript")

    @app.post("/api/export")
    @app.post("/api/chat")
    async def chat(req: Request):
        s = host.lookup(req)
        host.limit(req, "agent", host.rpm)
        body = await payload(req)
        action = "generate" if req.url.path == "/api/export" else body.get("action", "chat")
        msg, settings = body.get("message", ""), body.get("settings", {})
        if action not in ("generate", "chat") or not isinstance(msg, str) or len(msg) > 5000 or not isinstance(settings, dict):
            raise HTTPException(400, "Check the message, settings and action.")
        if "template" in body:
            settings["template"] = body["template"]
        args = (s, action, msg.strip(), settings, body.get("selection"))
        planner = host.leadership if host.leadership.holder(s) else host.phase
        if planner is host.leadership and "requestId" not in body:
            raise HTTPException(400, "A request ID is required for a leadership turn.")
        if "requestId" in body and planner.holder(s):
            def identified():
                # Reject busy admission before creating the durable request ID.
                with s.lock, host.native_slot(render_teams):
                    return planner.run_identified_turn(s, body["requestId"], args[1:],
                                                          lambda: present_turn(*args, admitted=True))
            try:
                return await run_in_threadpool(identified)
            except ValueError as exc:
                raise HTTPException(409, str(exc)) from None
        return await run_in_threadpool(present_turn, *args)

    @app.get("/api/files/{version}/{name}")
    def download(req: Request, version: str, name: str):
        s = host.lookup(req)
        with s.lock:
            path = s.files.get((version, name))
            if s.retired or path is None or not path.is_file():
                raise HTTPException(404, "File unavailable in this session.")
            if host.evidence_config:
                try:
                    s.service.evidence.check_current()
                except ValueError as exc:
                    raise HTTPException(409, "The release or its permissions changed. Create a new draft.") from exc
            stream = path.open("rb")
            length = path.stat().st_size
        def chunks():
            with stream:
                while block := stream.read(131072):
                    yield block
        media = "application/vnd.openxmlformats-officedocument.presentationml.presentation" if name.endswith(".pptx") else "application/json" if name.endswith(".json") else "application/octet-stream"
        headers = {"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name, safe='')}", "Content-Length": str(length)}
        if req.method == "HEAD":
            stream.close()
            return Response(media_type=media, headers=headers)
        return StreamingResponse(chunks(), media_type=media, headers=headers)

    @app.post("/api/template")
    async def upload(req: Request):
        s = host.lookup(req)
        host.limit(req, "agent", host.rpm)
        if req.headers.get("content-type", "").split(";")[0] not in (
                "application/octet-stream", "application/vnd.openxmlformats-officedocument.presentationml.presentation",
                "application/vnd.openxmlformats-officedocument.presentationml.template"):
            raise HTTPException(415, "Upload the PowerPoint file body.")
        data = await bounded_body(req, MAX_TEMPLATE_BYTES)
        def save_template():
            from presentation_search.templating import inspect_template
            with s.lock:
                if s.retired:
                    raise HTTPException(401, "This session has ended.")
                tmp = s.folder / "upload.pptx"
                try:
                    tmp.write_bytes(data)
                    details = inspect_template(tmp)
                    tmp.replace(s.folder / "template.pptx")
                    return {"uploaded": True, "layoutNames": details["layoutNames"]}
                except (OSError, ValueError) as exc:
                    raise HTTPException(400, "The template must be a supported PowerPoint file.") from exc
                finally:
                    tmp.unlink(missing_ok=True)
        return await run_in_threadpool(save_template)

    def developer(req):
        s = host.lookup(req)
        if s.role != "developer":
            raise HTTPException(403, "Sign in with the developer password.")
        return s

    @app.get("/api/developer")
    def monitor(req: Request):
        s = developer(req)
        present_turn(s, "history", "", {})
        with host.lock:
            runtime = {"mode": "tunnel" if host.tunnel else "local", "provider": "openai-available" if host.enabled(s.role) else "offline",
                       "model": os.getenv("PPT_STUDIO_OPENAI_MODEL", "gpt-4.1-mini") if host.enabled(s.role) else None,
                       "corpus": host.corpus.name, **host.stats, "uptime_seconds": int(time.monotonic()-host.started),
                       "sessions": len(host.sessions)}
            events = list(host.events)
        return {"role": s.role, "runtime": runtime, "limits": {"requests_per_minute": host.rpm,
                "model_calls": host.budget.calls, "token_budget": host.budget.tokens}, "usage": host.budget.usage(),
                "events": events, "deployment": {"teams": "not_connected", "tunnel_enabled": host.tunnel}}

    @app.get("/studio-config.json")
    def developer_config(req: Request):
        developer(req)
        return FileResponse(ROOT / "studio" / "studio-config.json")

    @app.post("/api/shutdown")
    async def shutdown(req: Request):
        if req.url.hostname not in LOCAL or req.client is None or req.client.host not in LOCAL:
            raise HTTPException(403, "Local host only.")
        body = await payload(req)
        if not hmac.compare_digest(str(body.get("token", "")).encode(), host.stop_token.encode()):
            raise HTTPException(403, "This launch token is required.")
        host.shutdown()
        return {"stopping": True}

    @app.api_route("/api/{unknown:path}", methods=["GET", "POST"])
    def missing(unknown: str):
        raise HTTPException(404, "Unknown Studio API route.")

    class PublicAssets(StaticFiles):
        async def get_response(self, path, scope):
            if Path(path).name.casefold() == "studio-config.json":
                raise HTTPException(403, "Sign in with the developer password.")
            return await super().get_response(path, scope)
    app.mount("/", PublicAssets(directory=assets, html=True), name="studio")
    return app


def select_corpus(explicit):
    if explicit:
        directory = Path(explicit).expanduser().resolve()
        if not (directory / "verified.csv").is_file():
            raise ValueError("--corpus needs a directory containing verified.csv and presentations/.")
        return directory
    from scripts.prepare_amr_corpus import default_directory
    approved = default_directory()
    if (approved / "verified.csv").is_file():
        return approved
    from scripts.prepare_studio_sample import prepare_sample
    return prepare_sample(ROOT / ".local" / "studio-sample")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", default=os.getenv("PPT_STUDIO_CORPUS"))
    parser.add_argument("--evidence-manifest", default=os.getenv("PPT_STUDIO_EVIDENCE_MANIFEST"),
                        help="Use a versioned original-page index for offline Studio drafts")
    parser.add_argument("--originals-dir", default=os.getenv("PPT_STUDIO_ORIGINALS_DIR"))
    parser.add_argument("--evidence-catalogue", default=os.getenv("PPT_STUDIO_EVIDENCE_CATALOGUE"),
                        help="Trusted verified.csv or local source catalogue JSON with pinned SHA-256 values")
    parser.add_argument("--port", type=int, default=8768)
    parser.add_argument("--render-teams", action="store_true", help="Serve the Render Teams web assets with the local evidence backend")
    parser.add_argument("--tunnel", action="store_true", help="Start a password-protected Cloudflare Quick Tunnel")
    parser.add_argument("--stop", action="store_true", help="Stop this project's server and its tunnel")
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("Choose a port from 1 to 65535.")
    base = ROOT / ".local" / "studio"
    run_file = base / f"run-{args.port}.json"
    local_url = f"http://127.0.0.1:{args.port}"
    if args.stop:
        try:
            data = run_file.read_bytes()
            req = URLRequest(local_url + "/api/shutdown", data=data, headers={"Content-Type": "application/json"})
            with urlopen(req, timeout=5) as reply:
                print("Stopping PPT Builder." if reply.status == 200 else "Check the running host.")
        except (OSError, ValueError) as exc:
            parser.exit(1, f"Unable to stop Studio on port {args.port}: {exc}\n")
        return
    if args.tunnel and not shutil.which("cloudflared"):
        parser.exit(1, "Install Cloudflare's cloudflared on PATH first, then rerun with --tunnel.\n")
    import uvicorn
    try:
        if args.evidence_manifest and args.evidence_catalogue:
            corpus = Path(args.corpus or args.evidence_catalogue).resolve()
            if corpus.is_file():
                corpus = corpus.parent
        else:
            corpus = select_corpus(args.corpus)
    except (OSError, ValueError) as exc:
        parser.exit(1, str(exc) + "\n")
    base.mkdir(mode=0o700, parents=True, exist_ok=True)
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener, tempfile.TemporaryDirectory(dir=base) as workspace:
        # Binding before creating the shutdown record protects an existing launch, including on Windows.
        try:
            listener.bind(("127.0.0.1", args.port))
        except OSError:
            parser.exit(1, f"Port {args.port} is occupied. Use the running host or choose --port.\n")
        listener.listen(128)
        listener.setblocking(False)
        host = StudioHost(corpus, Path(workspace), base, tunnel=args.tunnel, evidence_manifest=args.evidence_manifest,
                          originals_dir=args.originals_dir, evidence_catalogue=args.evidence_catalogue)
        app = create_app(host, render_teams=args.render_teams)
        server = uvicorn.Server(uvicorn.Config(app, access_log=False, proxy_headers=False, log_level="warning"))
        def stop():
            server.should_exit = True
        host.shutdown = stop
        print(f"Teams Mode: {local_url}/\nDeveloper Mode: {local_url}/studio.html\nCorpus: {corpus}", flush=True)
        for role, env_name in (("developer", "PPT_STUDIO_ADMIN_PASSWORD"), ("user", "PPT_STUDIO_USER_PASSWORD")):
            if (role == "developer" or not host.local_auto) and not os.getenv(env_name):
                print(f"{role.title()} password for this launch: {host.passwords[role]}", flush=True)
        print("Press Ctrl+C to stop Studio and its tunnel.", flush=True)
        tmp_record = run_file.with_suffix(".tmp")
        tmp_record.unlink(missing_ok=True)
        fd = os.open(tmp_record, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump({"token": host.stop_token}, f)
        os.replace(tmp_record, run_file)
        tunnel = None
        try:
            if args.tunnel:
                tunnel = subprocess.Popen(["cloudflared", "tunnel", "--url", local_url], stdout=subprocess.PIPE,
                                          stderr=subprocess.STDOUT, text=True, errors="replace")
                def watch_tunnel():
                    assigned = None
                    for line in tunnel.stdout:
                        # The success banner contains only the allocated URL. An error may
                        # also print an API URL, which must never become a guest link.
                        match = re.search(r"\|\s*https://([a-z0-9-]+\.trycloudflare\.com)\s*\|", line)
                        if match and match[1] != "api.trycloudflare.com":
                            assigned = match[1]
                        if assigned and not host.remote_host and "Registered tunnel connection" in line:
                            host.remote_host = assigned
                            print(f"Guest Teams link: https://{assigned}/", flush=True)
                        if "failed to request quick Tunnel" in line:
                            print("Cloudflare could not allocate a Quick Tunnel. Check your network and DNS.", flush=True)
                    host.remote_host = None
                    if not server.should_exit:
                        print("The tunnel closed. Studio remains available on localhost.", flush=True)
                threading.Thread(target=watch_tunnel, daemon=True).start()
            server.run(sockets=[listener])
        finally:
            server.should_exit = True
            if tunnel and tunnel.poll() is None:
                tunnel.terminate()
                try:
                    tunnel.wait(timeout=4)
                except subprocess.TimeoutExpired:
                    tunnel.kill()
                    tunnel.wait()
            run_file.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
