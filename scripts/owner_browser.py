"""Serve a private, click-to-open browser entry for the controlled Teams staging host."""
import argparse
import hmac
import json
import os
import re
import secrets
import socket
import tempfile
import threading
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs

import httpx

from presentation_search.acceptance_evaluation import ORIGIN, RELEASE, public_bytes
from presentation_search.phase_evaluation import CARD_MANIFEST, PUBLIC_KEY, SOL, grant_terms
from scripts.operate_leadership_phase import activate, checked, operator_client

ADDRESS = ("127.0.0.1", 8769)
LOCAL_HOST = "127.0.0.1:8769"
LOCAL_ORIGIN = "http://" + LOCAL_HOST
ENTRY_MARKER = "<!-- AMR Teams private browser entry -->"
ROOT = Path(__file__).resolve().parents[1]


class AccessUnavailable(ValueError):
    """A fixed explanation safe to display in the owner's browser."""


def opening_allowance():
    terms = grant_terms(RELEASE / "receipt.json", public_bytes(PUBLIC_KEY), CARD_MANIFEST)
    carry = terms["carryIn"]
    remaining = terms["nanousdLimit"] - carry["committedNanousd"]
    input_rate, _, output_rate = terms["ratesNanousd"][SOL]
    input_rate = max(input_rate, *terms["cacheWriteRatesNanousd"][SOL])
    reservation = terms["reservedInputTokens"] * input_rate + terms["textOutputLimit"] * output_rate
    return remaining, carry["calls"] + 2 <= terms["callLimit"] and remaining >= 2 * reservation


def participant(client, secret):
    state = checked(client, "/api/login", {"role": "user", "participantOnly": True,
                                            "password": secret["PPT_STUDIO_USER_PASSWORD"]})
    if state.get("role") != "user" or state.get("nativeAgent") or state.get("personalTrial"):
        raise ValueError("An ordinary participant session is required.")
    return state


def prepare(client):
    data = checked(client, "/api/owner-handoff/prepare", {})
    if not isinstance(data.get("code"), str) or not re.fullmatch(r"[a-zA-Z0-9_-]{43}", data["code"]):
        raise ValueError("Invalid browser handoff.")
    return data["code"]


def open_session(mode, private, access):
    secret = json.loads(access.read_text(encoding="utf-8-sig"))
    if mode == "offline":
        with httpx.Client(base_url=ORIGIN, headers={"Origin": ORIGIN,
                         "X-AMR-Evaluation": secret["PPT_AGENT_EVALUATION_TOKEN"]},
                         follow_redirects=False, trust_env=False, timeout=90) as client:
            participant(client, secret)
            return prepare(client)
    if mode != "sol":
        raise ValueError("Unknown session type.")
    with operator_client(private, access, trust_env=False) as client:
        state = client.get("/api/session").raise_for_status().json()
        issued = (private / "leadership-phase.key.issued").exists()
        proof = (private / "leadership-phase-proof.json").exists()
        if not state.get("authenticated"):
            if issued or proof:
                raise AccessUnavailable("The previous signed session ended. Its use must be reconciled before another Sol review.")
            state = participant(client, secret)
        if state.get("role") != "user" or state.get("personalTrial") or not state.get("ownerBrowserHandoff"):
            raise AccessUnavailable("The prepared owner handoff is unavailable on this session or staging release.")
        if not issued:
            if proof or state.get("nativeAgent"):
                raise AccessUnavailable("The local issuance record needs reconciliation before opening Sol.")
            if not opening_allowance()[1]:
                raise AccessUnavailable("The recorded allowance cannot cover the two-step Sol profile. Your grant was not activated.")
            activate(client, private, access)
        elif not state.get("nativeAgent"):
            # A network interruption can leave an activated grant awaiting selection,
            # or a saved proof awaiting activation. Only the same proof may be resent.
            response = client.post("/api/phase/audit", json={})
            if response.status_code == 409 and proof:
                activate(client, private, access)
            elif response.status_code != 200:
                raise AccessUnavailable("Reconcile the existing signed session before reopening Sol.")
        audit = checked(client, "/api/phase/audit", {})
        if audit.get("closed") is not False or audit.get("usd_limit") != 5 or not 0 <= audit["committed_usd"] < 5:
            raise AccessUnavailable("The review allowance is closed or exhausted.")
        selection = audit.get("selection") or {}
        if selection.get("model") != SOL or selection.get("stepLimit") != 2 or not state.get("nativeAgent"):
            checked(client, "/api/phase/models", {})
        selection = checked(client, "/api/phase/select", {"profile": "leadership-review"})
        if selection.get("model") != SOL or selection.get("stepLimit") != 2:
            raise AccessUnavailable("The two-step GPT-6.2 Sol profile is unavailable.")
        if not checked(client, "/api/phase/estimate", {"model": SOL, "kind": "text", "calls": 2})["fits"]:
            raise AccessUnavailable("The remaining allowance cannot cover the reservation for a two-step Sol turn.")
        return prepare(client)


def page(title, body):
    return f"""<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title><style>body{{margin:8vh auto;padding:0 24px;max-width:620px;font:18px/1.5 system-ui;color:#17233b}}
h1{{font-size:1.75em}}button{{background:#414990;color:white;border:0;border-radius:6px;padding:12px 18px;font:inherit;cursor:pointer}}
a{{color:#354389}}section{{border-top:1px solid #ccd1d9;padding:12px 0}}small{{display:block;margin-top:24px}}</style>
<main><h1>{title}</h1>{body}</main></html>"""


def write_entry(entry, token, allowance, sol_available=True):
    if entry.exists():
        with entry.open(encoding="utf-8") as existing:
            if existing.readline().strip() != ENTRY_MARKER:
                raise ValueError("Choose a new private HTML filename.")
    body = f"""<form method="post" action="{LOCAL_ORIGIN}/open"><input type="hidden" name="access" value="{token}">
<section><h2>Offline workspace</h2><p>Search source slides, preview decks and download PowerPoint files with zero model calls.</p>
<button name="mode" value="offline">Open offline workspace</button></section>
<section><h2>Owner review with GPT-6.2 Sol</h2><p>Opening this review activates or resumes your signed grant.
Sending a model-assisted brief can use up to two model calls. The phase has a USD 5 total cap, with at most USD {allowance} left at handover.</p>
<button name="mode" value="sol"{'' if sol_available else ' disabled'}>{'Activate or resume Sol review' if sol_available else 'Two-step review exceeds the remaining allowance'}</button>
<p>Sign out in Teams to end the grant. After a staging restart, a claimed grant requires reconciliation.
The separate four-turn personal trial has its own sign-in.</p></section></form>
<small>This private page works on the prepared computer while its access service is running.
On another device, <a href="{ORIGIN}/">open staging</a> and sign in with the participant password.</small>"""
    fd, filename = tempfile.mkstemp(dir=entry.parent, prefix=".teams-entry-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as output:
            output.write(ENTRY_MARKER + "\n" + page("Open Teams staging", body))
        os.replace(filename, entry)
    finally:
        Path(filename).unlink(missing_ok=True)


class OwnerServer(ThreadingHTTPServer):
    allow_reuse_address = False

    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def handler_for(token, opener):
    gate = threading.Lock()

    class Handler(BaseHTTPRequestHandler):
        timeout = 5

        def log_message(self, *_):
            pass

        def send_page(self, status, title, body, nonce=None):
            data = page(title, body).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "private, no-store")
            self.send_header("Referrer-Policy", "strict-origin")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'; base-uri 'none'; "
                f"style-src 'unsafe-inline'; form-action {ORIGIN}; " + (f"script-src 'nonce-{nonce}'" if nonce else "script-src 'none'"))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.headers.get("Host") != LOCAL_HOST or self.path != "/":
                return self.send_page(404, "Page unavailable", "")
            self.send_page(200, "Open Teams staging", f'<p>Open your private owner access HTML file on this computer, '
                           f'or <a href="{ORIGIN}/">sign in to staging</a> with your participant password.</p>')

        def do_POST(self):
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 256:
                    raise ValueError
                # Windows can reset a connection closed while its POST body is arriving.
                body = self.rfile.read(size)
                if (len(body) != size or self.path != "/open" or self.headers.get("Host") != LOCAL_HOST
                        or self.headers.get("Origin") != "null" or self.headers.get_content_type() != "application/x-www-form-urlencoded"):
                    raise ValueError
                fields = parse_qs(body.decode("ascii"), strict_parsing=True, max_num_fields=2)
                if (set(fields) != {"access", "mode"} or len(fields["access"]) != 1
                        or not hmac.compare_digest(token.encode(), fields["access"][0].encode())
                        or fields["mode"] not in (["offline"], ["sol"])):
                    raise ValueError
            except (UnicodeError, ValueError, TimeoutError):
                return self.send_page(403, "Reopen your private owner access page", "")
            if not gate.acquire(blocking=False):
                return self.send_page(409, "A session is opening", "<p>Wait for the first request to finish.</p>")
            try:
                code = opener(fields["mode"][0])
                nonce = secrets.token_urlsafe(18)
                self.send_page(200, "Opening Teams", f'<form method="post" action="{ORIGIN}/api/owner-handoff/claim">'
                    f'<input type="hidden" name="code" value="{escape(code, quote=True)}"><button>Continue to Teams</button></form>'
                    f'<script nonce="{nonce}">document.forms[0].submit()</script>', nonce)
            except Exception as exc:
                reason = str(exc) if isinstance(exc, AccessUnavailable) else "Retry from your private owner access page. An interrupted Sol grant may need reconciliation."
                self.send_page(503, "Session unavailable", f'<p>{escape(reason)}</p><p><a href="{ORIGIN}/">Open staging</a> for participant sign-in.</p>')
            finally:
                gate.release()
    return Handler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("private", "access", "entry"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    private, access, entry = (p.resolve() for p in (args.private, args.access, args.entry))
    if any(p.is_relative_to(ROOT) for p in (private, access, entry)) or entry.suffix.lower() not in {".htm", ".html"}:
        raise ValueError("Use protected paths outside the checkout and a private HTML entry.")
    remaining, sol_available = opening_allowance()
    allowance = f"{remaining / 1e9:.9f}".rstrip("0").rstrip(".")
    token = secrets.token_urlsafe(32)
    with OwnerServer(ADDRESS, handler_for(token, lambda mode: open_session(mode, private, access))) as server:
        write_entry(entry, token, allowance, sol_available)
        server.serve_forever()


if __name__ == "__main__":
    main()
