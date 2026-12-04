import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from fastapi.testclient import TestClient

from presentation_search import leadership_budget
from presentation_search.acceptance_evaluation import ORIGIN
from presentation_search.phase_evaluation import MODELS_ENDPOINT, SOL
from scripts.serve_studio import COOKIE, StudioHost, create_app
from test_agent_provider import FixtureTransport
from test_studio_evidence import library


GATEWAY = "fixture-server-to-server-token-32-characters"
PASSWORD = "fixture-leadership-presenter"
LOGIN = {"role": "leadership", "password": PASSWORD}
HEADERS = {"X-AMR-Leadership-Gateway": GATEWAY}


@pytest.fixture
def leadership(tmp_path, monkeypatch):
    env = {"RENDER": "true", "PUBLIC_ORIGIN": ORIGIN, "PPT_STUDIO_USE_CONTEXT": "fao-internal-noncommercial-demo",
           "PPT_STUDIO_USER_PASSWORD": "participant-password", "PPT_LEADERSHIP_PASSWORD": PASSWORD,
           "PPT_LEADERSHIP_GATEWAY_TOKEN": GATEWAY, "PPT_AGENT_EVALUATION_TOKEN": "fixture-" * 5,
           "PPT_AGENT_PERSONAL_PASSWORD": "separate-personal-password", "OPENAI_API_KEY": "fixture-key",
           "PPT_LEADERSHIP_EXPIRES_AT": (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()}
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    config, _, _ = library(tmp_path)
    rows = json.loads(config["evidence_catalogue"].read_bytes())
    for row in rows:
        row["license"] = "CC BY 4.0"
    config["evidence_catalogue"].write_text(json.dumps(rows))
    host = StudioHost(tmp_path, tmp_path / "sessions", tmp_path / "ledger", **config)
    monkeypatch.setattr(host.evaluation, "verify_inputs", lambda evidence: None)
    transport = FixtureTransport()
    def reply(result):
        context = json.loads(transport.payloads[-1]["input"][0]["content"][0]["text"])
        result["usage"]["input_tokens_details"].update(cache_write_tokens=0,
            cache_write_tokens_details={"ttl_30m_tokens": 0, "ttl_12h_tokens": 0})
        result["output"][0].update(name="SelectSlides", arguments=json.dumps({
            "pages": [context["candidates"][0]["key"]], "gap": False, "title": "UK-VARSS surveillance"}))
    transport.modify = reply
    guarded = []
    production_protect = leadership_budget.protect
    def protect(provider, token):
        assert token == GATEWAY and provider._settlement["attempts"]
        def discovery(url, **kwargs):
            assert url == MODELS_ENDPOINT + SOL
            return httpx.Response(200, json={"object": "model", "id": SOL}, request=httpx.Request("GET", url))
        provider._get = discovery
        provider._post = transport
        reservations = {}
        def control(credential, operation, *, call, **usage):
            assert credential == GATEWAY
            if operation == "reserve":
                assert call not in reservations and len(reservations) == len(transport.payloads)
                reservations[call] = None
            else:
                assert operation == "settle" and call in reservations and reservations[call] is None
                assert usage == {"input": 100, "cached": 20, "output": 10, "write30": 0, "write12": 0}
                reservations[call] = usage
            return {"ok": True}
        production_protect(provider, token, control=control)
        guarded.append(provider)
    monkeypatch.setattr(leadership_budget, "protect", protect)
    return host, create_app(host, render_teams=True), guarded, transport


def test_leadership_signed_gateway_and_isolated_drafts_share_one_dispatcher(leadership):
    host, app, guarded, transport = leadership
    with (TestClient(app, base_url="http://localhost", headers=HEADERS) as first,
          TestClient(app, base_url="http://localhost", headers=HEADERS) as second,
          TestClient(app, base_url="http://localhost") as direct):
        status = first.get("/api/status")
        assert status.json()["leadershipGateway"] and not status.json()["authenticated"] and not status.cookies
        assert not direct.get("/api/status").json()["leadershipGateway"]
        assert first.post("/api/chat", json={"message": "brief"}).status_code == 401
        assert first.post("/api/login", json={"role": "user", "password": "separate-personal-password"}).status_code == 401
        assert direct.post("/api/login", json=LOGIN).status_code == 401
        assert first.post("/api/login", headers={"X-AMR-Leadership-Gateway": "invalid"}, json=LOGIN).status_code == 403
        assert first.post("/api/login", headers={"Origin": "https://other.invalid"}, json=LOGIN).status_code == 403
        assert not guarded
        sessions = [client.post("/api/login", json=LOGIN).raise_for_status().json() for client in (first, second)]
        assert all(s["nativeAgent"] and s["leadershipGateway"] and not s["personalTrial"] for s in sessions)
        assert sessions[0]["sessionId"] != sessions[1]["sessionId"]
        assert len(guarded) == 1 and not transport.payloads
        cli_auth = {"x-amr-evaluation": "fixture-" * 5}
        assert first.post("/api/phase/models", headers=cli_auth, json={}).status_code == 403
        direct.post("/api/login", json={"role": "user", "password": "participant-password"}).raise_for_status()
        assert direct.post("/api/phase/challenge", headers=cli_auth, json={}).status_code == 403
        direct.cookies.clear()
        direct.cookies.set(COOKIE, first.cookies.get(COOKIE))
        assert direct.get("/api/history").status_code == 401
        assert direct.post("/api/logout", json={}).is_success
        body = {"message": "Prepare a UK-VARSS 2022 surveillance briefing.", "settings": {"model": "openai", "count": 2}}
        assert first.post("/api/chat", json=body).status_code == 400
        body["requestId"] = "request1"
        result = first.post("/api/chat", json=body).raise_for_status().json()
        assert result["model_used"] and transport.payloads[0]["model"] == SOL
        assert first.post("/api/chat", json=body).json() == result and len(transport.payloads) == 1
        assert not second.get("/api/history").json()["slides"]
        assert second.post("/api/chat", json=body).raise_for_status().json()["sessionId"] == sessions[1]["sessionId"]
        assert len(transport.payloads) == 2
        assert first.post("/api/reset", json={}).json()["sessionId"] != sessions[0]["sessionId"]
        assert not first.get("/api/history").json()["slides"] and second.get("/api/history").json()["slides"]
        assert first.post("/api/logout", json={}).json()["leadershipGateway"]
        assert not first.get("/api/session").json()["authenticated"] and second.get("/api/session").json()["nativeAgent"]
        assert host.evaluation.provider is None and not host.phase.ledger.exists()


def test_leadership_rejects_expiry_and_unreconciled_operator_ledger(leadership):
    host, app, guarded, transport = leadership
    with TestClient(app, base_url="http://localhost", headers=HEADERS) as client:
        host.phase.ledger.touch()
        assert client.post("/api/login", json=LOGIN).status_code == 409
        host.phase.ledger.unlink()
        host.leadership.expires = datetime.now(timezone.utc) - timedelta(seconds=1)
        assert client.post("/api/login", json=LOGIN).status_code == 409
        assert not guarded and not transport.payloads


def test_leadership_expiry_revokes_an_existing_session_and_login_is_throttled(leadership):
    host, app, guarded, transport = leadership
    with TestClient(app, base_url="http://localhost", headers=HEADERS) as client:
        client.post("/api/login", json=LOGIN).raise_for_status()
        host.leadership.expires = datetime.now(timezone.utc) - timedelta(seconds=1)
        assert not client.get("/api/session").json()["nativeAgent"]
        response = client.post("/api/chat", json={"requestId": "late", "message": "An education briefing",
                                                   "settings": {"model": "openai"}})
        assert response.status_code == 409 and len(guarded) == 1 and not transport.payloads
        for _ in range(11):
            assert client.post("/api/login", json={**LOGIN, "password": "invalid"}).status_code == 401
        assert client.post("/api/login", json=LOGIN).status_code == 429
