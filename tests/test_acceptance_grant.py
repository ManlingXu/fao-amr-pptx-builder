import json
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from presentation_search.acceptance_evaluation import AcceptanceEvaluation, ORIGIN
from scripts.acceptance_grant import init_key, sign_once
from scripts.serve_studio import StudioHost, create_app
from test_agent_provider import FixtureTransport, PNG, TOOLS
from test_studio_evidence import library


@pytest.fixture
def operator(tmp_path, monkeypatch):
    for key, value in {
        "RENDER": "true", "PUBLIC_ORIGIN": ORIGIN, "PPT_STUDIO_USE_CONTEXT": "fao-internal-noncommercial-demo",
        "PPT_AGENT_ACTIVATION_DISABLED": "1", "PPT_STUDIO_USER_PASSWORD": "acceptance-participant",
        "PPT_AGENT_EVALUATION_TOKEN": "fixture-acceptance-operator-token-1234", "OPENAI_API_KEY": "fixture-key"
    }.items():
        monkeypatch.setenv(key, value)
    key, public = tmp_path / "operator.raw", tmp_path / "public"
    public.write_text(init_key(key), encoding="ascii")
    receipt = tmp_path / "release.json"
    receipt.write_text('{"release":"fixture"}')
    grant = AcceptanceEvaluation(tmp_path / "acceptance.sqlite", receipt, public)
    session = SimpleNamespace(role="user", session_id="operator-session", retired=False)
    return grant, session, key


def signed(grant, session, key):
    return sign_once(grant.challenge(session), key, receipt=grant.receipt, public_key=grant.public_key)


def send(call, i, **kwargs):
    return call(data={"step": i}, instructions="Review metadata.", tools=TOOLS, max_output_tokens=90, **kwargs)


def test_closed_boot_and_one_time_marker_survive_ledger_loss(operator, monkeypatch):
    grant, session, key = operator
    with monkeypatch.context() as override:
        override.setenv("PUBLIC_ORIGIN", "https://production.example")
        with pytest.raises(ValueError):
            grant.challenge(session)
    with pytest.raises(ValueError):
        sign_once({**grant.challenge(session), "nanousdLimit": 600_000_000}, key,
                  receipt=grant.receipt, public_key=grant.public_key)
    with pytest.raises(ValueError):
        sign_once({**grant.challenge(session), "publicKeySha256": "0"*64}, key,
                  receipt=grant.receipt, public_key=grant.public_key)
    def attempt(_):
        try:
            return signed(grant, session, key)
        except FileExistsError:
            return None
    with ThreadPoolExecutor(4) as pool:
        proofs = [p for p in pool.map(attempt, range(4)) if p]
    assert len(proofs) == 1
    stranger = SimpleNamespace(role="user", session_id="other", retired=False)
    with pytest.raises(ValueError):
        grant.activate(stranger, proofs[0])
    grant.activate(session, proofs[0])
    with pytest.raises(ValueError):
        grant.activate(session, proofs[0])
    grant.close(session)
    restarted = AcceptanceEvaluation(grant.ledger, grant.receipt, grant.public_key)
    assert restarted.audit()["closed"] and not restarted.active(session)
    grant.ledger.unlink()
    with pytest.raises(ValueError):
        restarted.activate(session, proofs[0])
    with pytest.raises(FileExistsError):
        signed(restarted, session, key)
    assert not grant.ledger.exists()


def test_text_quotas_unknown_usage_and_no_handoff(operator):
    grant, session, key = operator
    grant.activate(session, signed(grant, session, key))
    transport = FixtureTransport()
    grant.provider._post = transport
    with pytest.raises(ValueError):
        grant.provider.handoff(**grant.scope, new_operator_id="other")
    with pytest.raises(ValueError):
        send(grant.for_turn(session), 1, image_png=PNG)
    with pytest.raises(ValueError):
        send(lambda **kw: grant.provider.call(**grant.scope, **kw), 1, image_png=PNG)
    call = grant.for_turn(session)
    for i in range(3):
        send(call, i)
    with pytest.raises(ValueError):
        send(call, 4)
    transport.timeout = True
    with pytest.raises(ValueError):
        send(grant.for_turn(session), 4)
    assert not grant.active(session)
    with pytest.raises(ValueError):
        send(grant.for_turn(session), 5)
    audit = grant.audit()
    assert audit["calls"] == len(transport.payloads) == 4
    assert .30 < audit["committed_usd"] < audit["usd_limit"] == .50
    assert 0 < audit["cost_usd"] < .001


def test_call_limit_with_many_simultaneous_turns(operator):
    grant, session, key = operator
    grant.activate(session, signed(grant, session, key))
    transport = FixtureTransport()
    grant.provider._post = transport
    def try_send(i):
        try:
            send(grant.for_turn(session), i)
        except ValueError:
            return False
        return True
    with ThreadPoolExecutor(8) as pool:
        assert sum(pool.map(try_send, range(22))) == 16
    assert len(transport.payloads) == grant.audit()["calls"] == grant.audit()["call_limit"] == 16
    assert grant.audit()["image_limit"] == 0


def test_operator_http_reset_close_then_free_export(operator, tmp_path, monkeypatch):
    local, _, key = operator
    cfg, _, _ = library(tmp_path)
    rows = json.loads(cfg["evidence_catalogue"].read_bytes())
    for row in rows:
        row["license"] = "CC BY 4.0"
    cfg["evidence_catalogue"].write_text(json.dumps(rows))
    host = StudioHost(tmp_path, tmp_path/"sessions", tmp_path/"ledger", **cfg)
    host.acceptance = local
    monkeypatch.setattr(host.evaluation, "verify_inputs", lambda evidence: None)
    headers = {"X-AMR-Evaluation": "fixture-acceptance-operator-token-1234"}
    app = create_app(host, render_teams=True)
    with TestClient(app,base_url="http://localhost") as admin, TestClient(app,base_url="http://localhost") as other:
        def control(client, op, body=None, auth=headers):
            return client.post("/api/acceptance/" + op, json=body or {}, headers=auth)
        assert control(other, "challenge").status_code == 401
        for client in (admin, other):
            client.post("/api/login", json={"password": "acceptance-participant"}).raise_for_status()
        assert control(other,"challenge",auth={}).status_code == 403
        proof = sign_once(control(admin, "challenge").json(), key, receipt=local.receipt, public_key=local.public_key)
        assert control(other, "activate", proof).status_code == 409
        control(admin, "activate", proof).raise_for_status()
        assert not other.get("/api/session").json()["nativeAgent"]
        before = admin.get("/api/session").json()
        reset = admin.post("/api/reset", json={}).json()
        assert reset["nativeAgent"] and reset["sessionId"] == before["sessionId"]
        transport = FixtureTransport()
        def select(result):
            context = json.loads(transport.payloads[-1]["input"][0]["content"][0]["text"])
            result["output"][0].update(name="SelectSlides", arguments=json.dumps({
                "pages":[context["candidates"][0]["key"]], "gap":False, "title":"UK-VARSS surveillance"}))
        transport.modify = select
        local.provider._post = transport
        turn = admin.post("/api/chat",json={"message":"Prepare a UK-VARSS 2022 surveillance briefing.",
                                           "settings":{"model":"openai","count":2}})
        assert turn.is_success and turn.json()["model_used"]
        assert control(other,"close").status_code == 409
        assert control(admin,"close", {"allowPersonal":True}).status_code == 400
        closed = control(admin, "close").json()
        assert closed["closed"] and closed["calls"] == 1 and not host.evaluation.claimable()
        assert not admin.get("/api/session").json()["nativeAgent"]
        assert control(other,"audit",auth={}).status_code == 403
        assert control(other,"audit").json() == closed
        assert admin.get("/api/preview/deck.pptx").is_success
        version = admin.post("/api/export",json={"settings":{"model":"openai"}}).json()["versions"][-1]
        assert admin.get(version["files"]["pptx"]).content[:2] == b"PK"
        assert len(transport.payloads) == 1
        assert not host.evaluation.provider and not host.evaluation.ledger.exists()
