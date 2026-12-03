import base64
import hashlib
import json
import re
import threading
import time
from contextlib import ExitStack
from urllib.parse import urlencode

import httpx
import pytest
from fastapi.testclient import TestClient
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from scripts import owner_browser
from scripts import operate_leadership_phase as signing_client
from scripts.phase_grant import init_key, sign_once
from presentation_search.phase_evaluation import challenge_bytes
from scripts.serve_studio import StudioHost, create_app
from test_studio_evidence import library


def test_staging_transfers_only_once_and_only_for_existing_session(tmp_path, monkeypatch):
    cfg, _, _ = library(tmp_path)
    password = "ordinary-participant-fixture"
    operator = "operator-token-for-browser-fixture-1234567"
    for name, value in {"RENDER": "true", "PUBLIC_ORIGIN": owner_browser.ORIGIN,
                        "PPT_STUDIO_USE_CONTEXT": "fao-internal-noncommercial-demo",
                        "PPT_STUDIO_USER_PASSWORD": password, "PPT_AGENT_EVALUATION_TOKEN": operator,
                        "PPT_AGENT_PERSONAL_PASSWORD": "private-trial-password-fixture"}.items():
        monkeypatch.setenv(name, value)
    host = StudioHost(tmp_path, tmp_path / "sessions", tmp_path / "ledger", **cfg)
    app = create_app(host, render_teams=True)
    prepare = "/api/owner-handoff/prepare"
    claim = "/api/owner-handoff/claim"
    op = {"x-amr-evaluation": operator}
    with TestClient(app, base_url="http://localhost") as issuer, TestClient(app, base_url="http://localhost") as browser:
        assert issuer.post(prepare, json={}, headers=op).status_code == 401
        assert issuer.post("/api/login", json={"password": password, "personalOnly": True}).status_code == 401
        state = issuer.post("/api/login", json={"password": password, "participantOnly": True}).json()
        assert state["ownerBrowserHandoff"] and not state["nativeAgent"] and not state["personalTrial"]
        assert issuer.post(prepare, json={}).status_code == 403
        old = issuer.post(prepare, json={}, headers=op).json()["code"]
        code = issuer.post(prepare, json={}, headers=op).json()["code"]
        assert browser.post(claim, data={"code": old}).status_code == 410
        assert browser.post(claim, json={"code": code}).status_code == 415
        expired_session = TestClient(create_app(host, render_teams=True), base_url="http://localhost")
        with expired_session:
            assert expired_session.post(claim, data={"code": code}).status_code == 410
        result = browser.post(claim, data={"code": code})
        assert result.status_code == 200 and result.json()["sessionId"] == state["sessionId"]
        assert "HttpOnly" in result.headers["set-cookie"]
        assert browser.post(claim, data={"code": code}).status_code == 410
        assert browser.get("/api/session").json() == state
        next_code = issuer.post(prepare, json={}, headers=op).json()["code"]
        issuer.post("/api/logout", json={}).raise_for_status()
        assert browser.post(claim, data={"code": next_code}).status_code == 410
        assert not host.phase.ledger.exists() and not host.evaluation.ledger.exists()


def test_local_owner_choices_require_private_form_and_leave_no_remote_token_in_url(tmp_path):
    token = "local-entry-fixture"
    code = "z" * 43
    opened = []
    def open_mode(mode):
        opened.append(mode)
        return code
    entry = tmp_path / "Open Teams.html"
    owner_browser.write_entry(entry, token, "2.18")
    assert token in entry.read_text(encoding="utf-8") and f"?access={token}" not in entry.read_text(encoding="utf-8")
    with owner_browser.OwnerServer(("127.0.0.1", 0), owner_browser.handler_for(token, open_mode)) as server, ExitStack() as cleanup:
        listener = threading.Thread(target=server.serve_forever)
        listener.start()
        cleanup.callback(listener.join)
        cleanup.callback(server.shutdown)
        with httpx.Client(base_url=f"http://127.0.0.1:{server.server_port}", trust_env=False,
                          headers={"Host": owner_browser.LOCAL_HOST, "Origin": "null"}) as client:
            form = {"access": token, "mode": "offline"}
            assert token not in client.get("/").text
            assert client.post("/open", data=form, headers={"Origin": owner_browser.ORIGIN}).status_code == 403
            encoded = urlencode(form).encode("ascii")
            def deferred_form():
                time.sleep(0.02)
                yield encoded
            assert client.post("/open", content=deferred_form(), headers={"Host": "invalid.example",
                               "Content-Type": "application/x-www-form-urlencoded", "Content-Length": str(len(encoded))}).status_code == 403
            assert client.post("/open", data={**form, "access": "wrong"}).status_code == 403
            assert client.post("/open?mode=sol", data=form).status_code == 403
            assert not opened
            for mode in ("offline", "sol"):
                page = client.post("/open", data={**form, "mode": mode})
                assert page.is_success and page.headers["cache-control"] == "private, no-store"
                assert re.search(r'action="https://[^"?]+/api/owner-handoff/claim"', page.text)
                assert code in page.text and token not in page.text
            assert opened == ["offline", "sol"]
    entry.write_text("someone else's file", encoding="utf-8")
    with pytest.raises(ValueError):
        owner_browser.write_entry(entry, token, "2.18")


def test_offline_then_explicit_sol_then_reboot_uses_one_external_signature(tmp_path, monkeypatch):
    key = tmp_path / "leadership-phase.key"
    public = tmp_path / "fixture.pub"
    public.write_text(init_key(key), encoding="ascii")
    receipt, manifest = tmp_path / "receipt.json", tmp_path / "manifest.json"
    receipt.write_text('{"release":"browser fixture"}')
    manifest.write_text('{"cards":"browser fixture"}')
    raw_pub = base64.b64decode(public.read_bytes())
    access = tmp_path / "access.json"
    access.write_text(json.dumps({"PPT_STUDIO_USER_PASSWORD": "participant-password-fixture",
                                  "PPT_AGENT_EVALUATION_TOKEN": "fixture-browser-operator-token-1234567"}))
    challenge = {**owner_browser.grant_terms(receipt, raw_pub, manifest), "boot": "a" * 64,
                 "session": hashlib.sha256(b"owner").hexdigest()}
    monkeypatch.setattr(signing_client, "sign_once", lambda challenge, key: sign_once(
        challenge, key, receipt=receipt, public_key=public, manifest=manifest))
    state = {"restarted": False, "selection": {}, "activated": False}
    calls = []

    def endpoint(request):
        assert request.url.host == httpx.URL(owner_browser.ORIGIN).host
        path = request.url.path
        calls.append(path)
        if path == "/api/login":
            assert json.loads(request.content)["participantOnly"] is True
            return httpx.Response(200, json={"role": "user", "authenticated": True, "ownerBrowserHandoff": True},
                                  headers={"set-cookie": "ppt_studio_session=synthetic-cookie; Path=/"})
        if path == "/api/session":
            authenticated = bool(request.headers.get("cookie")) and not state["restarted"]
            return httpx.Response(200, json={"role": "user" if authenticated else None, "authenticated": authenticated,
                                  "sessionId": "owner", "ownerBrowserHandoff": authenticated, "nativeAgent": bool(state["selection"])})
        if path == "/api/phase/challenge":
            return httpx.Response(200, json=challenge)
        if path == "/api/phase/activate":
            Ed25519PublicKey.from_public_bytes(raw_pub).verify(base64.b64decode(json.loads(request.content)["signature"]),
                challenge_bytes(challenge, receipt, raw_pub, manifest))
            state["activated"] = True
        elif path == "/api/phase/audit":
            assert state["activated"]
            return httpx.Response(200, json={"usd_limit": 5, "committed_usd": 2.8, "closed": False, "selection": state["selection"]})
        elif path == "/api/phase/select":
            assert json.loads(request.content) == {"profile": "leadership-review"}
            state["selection"] = {"model": owner_browser.SOL, "stepLimit": 2}
            return httpx.Response(200, json=state["selection"])
        elif path == "/api/phase/estimate":
            return httpx.Response(200, json={"fits": True})
        elif path == "/api/owner-handoff/prepare":
            return httpx.Response(200, json={"code": "z" * 43})
        else:
            assert path == "/api/phase/models"
        return httpx.Response(200, json={})

    client_class = httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda **kwargs: client_class(transport=httpx.MockTransport(endpoint), **kwargs))
    assert owner_browser.open_session("offline", tmp_path, access) == "z" * 43
    assert calls == ["/api/login", "/api/owner-handoff/prepare"] and not key.with_suffix(".key.issued").exists()
    monkeypatch.setattr(owner_browser, "opening_allowance", lambda: (0, False))
    with pytest.raises(owner_browser.AccessUnavailable, match="cannot cover"):
        owner_browser.open_session("sol", tmp_path, access)
    assert not key.with_suffix(".key.issued").exists()
    monkeypatch.setattr(owner_browser, "opening_allowance", lambda: (2_000_000_000, True))
    for _ in range(2):
        assert owner_browser.open_session("sol", tmp_path, access) == "z" * 43
    state["restarted"] = True
    with pytest.raises(owner_browser.AccessUnavailable, match="reconciled"):
        owner_browser.open_session("sol", tmp_path, access)
    assert calls.count("/api/phase/activate") == calls.count("/api/phase/challenge") == 1
    assert calls.count("/api/phase/models") == 1 and "/api/chat" not in calls
