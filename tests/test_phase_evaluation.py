import json
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

from presentation_search.acceptance_evaluation import ORIGIN
from presentation_search.phase_evaluation import FULL, MINI, MINI_41, MODELS_ENDPOINT, NANO, PhaseEvaluation
from presentation_search.phase_evaluation import ASTRA, SOL, FULL_55
from scripts.phase_grant import init_key, sign_once
from scripts.serve_studio import StudioHost, create_app
from test_agent_provider import FixtureTransport, PNG, TOOLS
from test_studio_evidence import library


@pytest.fixture
def operator(tmp_path, monkeypatch):
    for name, value in {
        "RENDER":"true", "PUBLIC_ORIGIN":ORIGIN, "PPT_STUDIO_USE_CONTEXT":"fao-internal-noncommercial-demo",
        "PPT_AGENT_ACTIVATION_DISABLED":"1", "PPT_STUDIO_USER_PASSWORD":"phase-participant",
        "PPT_AGENT_EVALUATION_TOKEN":"fixture-phase-operator-token-1234", "OPENAI_API_KEY":"fixture-key",
    }.items():
        monkeypatch.setenv(name, value)
    key, public = tmp_path / "operator.raw", tmp_path / "public"
    public.write_text(init_key(key), encoding="ascii")
    receipt, manifest = tmp_path / "receipt.json", tmp_path / "cards.json"
    receipt.write_text('{"release":"fixture"}')
    manifest.write_text('{"edition":"reviewed"}')
    grant = PhaseEvaluation(tmp_path/"phase.sqlite", receipt, public, manifest)
    return grant, SimpleNamespace(role="user", session_id="operator", retired=False), key


def sign(grant, key, challenge):
    return sign_once(challenge, key, receipt=grant.receipt, public_key=grant.public_key, manifest=grant.manifest)


def check_models(provider):
    gets = []
    def fake_get(url, *, headers, **options):
        assert headers == {"Authorization":"Bearer fixture-key"} and not options["follow_redirects"]
        model = url.removeprefix(MODELS_ENDPOINT)
        assert model in provider.rates
        gets.append(model)
        status = 403 if model == MINI_41 else 200
        return httpx.Response(status, json={"object":"model", "id":model}, request=httpx.Request("GET", url))
    provider._get = fake_get
    result = provider.check_models()
    assert set(gets) == set(provider.rates)
    assert next(m for m in result["models"] if m["model"] == FULL)["pricingUrl"].endswith("/gpt-5.4")
    assert not next(m for m in result["models"] if m["model"] == MINI_41)["available"]
    return result


def select(grant, model=MINI):
    return grant.select({"model":model, "planningVariant":"agentic", "useVisualCards":True})


def test_current_family_cache_writes_and_model_visibility(operator):
    grant, session, key = operator
    terms = grant.challenge(session)
    grant.activate(session, sign(grant, key, terms))
    models = {row["model"]:row for row in check_models(grant.provider)["models"]}
    assert models[SOL]["pricingUrl"].endswith("/gpt-6.2-sol")
    assert models[ASTRA]["available"] and not models[ASTRA]["dispatchAllowed"]
    assert models[FULL_55]["pricingUrl"].endswith("/gpt-5.5")
    with pytest.raises(ValueError):
        select(grant, ASTRA)
    assert terms["cacheWriteRatesNanousd"][SOL] == [2500, 5000]
    assert terms["discoveryOnlyModels"] == [ASTRA]
    select(grant, SOL)
    estimate = grant.provider.estimate({"model":SOL, "kind":"text", "calls":1})
    assert estimate["maximumUsd"] == pytest.approx((160_000 * 5000 + 1800 * 10000) / 1e9)
    transport = FixtureTransport()
    def reply(result):
        result["usage"]["input_tokens_details"].update(cache_write_tokens=50,
                cache_write_tokens_details={"ttl_30m_tokens":30,"ttl_12h_tokens":20})
    transport.modify = reply
    grant.provider._post = transport
    args = dict(instructions="Find a source.", data={"page":1}, tools=TOOLS, max_output_tokens=90)
    assert not grant.for_turn(session)(**args)["cached"]
    assert grant.for_turn(session)(**args)["cached"]
    rec = grant.audit()["attempts"][0]
    assert (rec["cache_write_30m_tokens"], rec["cache_write_12h_tokens"]) == (30, 20)
    assert rec["cost_usd"] == pytest.approx((30*2 + 20*.1 + 30*2.5 + 20*5 + 10*10)/1e6)
    assert rec["reserved_usd"] == pytest.approx((160_000*5000 + 90*10000)/1e9)
    assert grant.audit()["committed_usd"] == rec["cost_usd"]
    select(grant, FULL_55)
    transport.modify = lambda result: None
    grant.for_turn(session)(**args)
    fallback = grant.audit()["attempts"][-1]
    assert fallback["model"] == FULL_55 and "cache_write_30m_tokens" not in fallback
    assert fallback["cost_usd"] == pytest.approx((80*5 + 20*.50 + 10*30)/1e6)


@pytest.mark.parametrize("defect", ["missing", "sum", "overlap", "boolean", "unexpected-model"])
def test_unverifiable_current_family_usage_retains_full_reserve(operator, defect):
    grant, session, key = operator
    grant.activate(session, sign(grant, key, grant.challenge(session)))
    check_models(grant.provider)
    select(grant, SOL)
    transport = FixtureTransport()
    def reply(result):
        detail = result["usage"]["input_tokens_details"]
        if defect == "missing":
            return
        detail.update(cache_write_tokens=90 if defect == "overlap" else 10,
                      cache_write_tokens_details={"ttl_30m_tokens":0,"ttl_12h_tokens":10})
        if defect == "sum":
            detail["cache_write_tokens"] = 20
        elif defect == "overlap":
            detail["cache_write_tokens_details"]["ttl_12h_tokens"] = 90
        elif defect == "boolean":
            detail["cache_write_tokens_details"]["ttl_30m_tokens"] = False
        else:
            result["model"] = "gpt-6.2-sol-unreviewed-snapshot"
    transport.modify = reply
    grant.provider._post = transport
    for _ in range(2):
        with pytest.raises(ValueError):
            grant.for_turn(session)(instructions="Find a source.", data={}, tools=TOOLS, max_output_tokens=90)
    audit = grant.audit()
    assert audit["calls"] == len(transport.payloads) == 1
    assert audit["cost_usd"] == 0 and audit["committed_usd"] == pytest.approx(.8009)


def test_signature_availability_and_shared_unknown_cost(operator, monkeypatch):
    grant, session, key = operator
    with monkeypatch.context() as override:
        override.setenv("PUBLIC_ORIGIN", "https://production.example")
        with pytest.raises(ValueError):
            grant.challenge(session)
    challenge = grant.challenge(session)
    for field in ("cardManifestSha256", "releaseReceiptSha256", "nanousdLimit", "ratesNanousd",
                  "cacheWriteRatesNanousd", "discoveryOnlyModels"):
        with pytest.raises(ValueError):
            sign(grant, key, {**challenge, field:"altered"})
    proof = sign(grant, key, challenge)
    with pytest.raises(ValueError):
        grant.activate(SimpleNamespace(role="user", session_id="other", retired=False), proof)
    grant.activate(session, proof)
    with pytest.raises(ValueError):
        select(grant)
    check_models(grant.provider)
    for bad in (NANO, MINI_41, "arbitrary", {}, None):
        with pytest.raises(ValueError):
            select(grant, bad)
    select(grant, FULL)
    call = grant.for_turn(session)
    assert call.planning_variant == "agentic" and call.use_visual_cards and call.max_reasoning_steps == 6
    transport = FixtureTransport()
    grant.provider._post = transport
    req = dict(instructions="Inspect the page.", data={"page":1}, tools=TOOLS, max_output_tokens=90)
    text = call(**req)
    assert call(**req)["cached"]
    image = grant.provider.call(**grant.scope, **req, image_png=PNG, request_id="card1")
    assert grant.provider.call(**grant.scope, **req, image_png=PNG, request_id="card1")["cached"]
    with pytest.raises(ValueError):
        call(**req, image_png=PNG)
    assert [r["model"] for r in transport.payloads] == [FULL, NANO]
    audit = grant.audit()
    assert audit["calls"] == 2 and audit["cache_hits"] == 2 and audit["image_calls"] == 1
    assert [a["call_id"] for a in audit["attempts"]] == [text["call_id"], image["call_id"]]
    assert audit["cost_usd"] == pytest.approx((80*2.50+20*.25+10*15 + 80*.20+20*.02+10*1.25)/1e6)
    assert grant.provider.estimate({"model":NANO, "kind":"image", "calls":49})["fits"]
    assert not grant.provider.estimate({"model":NANO, "kind":"image", "calls":50})["fits"]
    # Unsettled calls keep their full uncached reservation. Mixed concurrent calls cannot overdraw.
    grant.provider.nanousd_limit = 450_000_000
    transport.timeout = True
    def attempt(i):
        try:
            grant.provider.call(**grant.scope, **{**req, "data":i}, image_png=PNG if i%2 else None,
                                request_id=f"new-{i}")
        except ValueError:
            pass
    with ThreadPoolExecutor(6) as pool:
        list(pool.map(attempt, range(32)))
    before = len(transport.payloads)
    for i in range(32):
        attempt(i)
    assert len(transport.payloads) == before < 34
    assert grant.audit()["committed_usd"] <= .45
    assert all(a["cost_usd"] is None for a in grant.audit()["attempts"][2:])
    grant.close(session)
    restarted = PhaseEvaluation(grant.ledger, grant.receipt, grant.public_key, grant.manifest)
    assert restarted.audit()["closed"] and not restarted.active(session)
    with pytest.raises(ValueError):
        restarted.activate(session, proof)
    grant.ledger.unlink()
    with pytest.raises(ValueError):
        restarted.activate(session, proof)
    with pytest.raises(FileExistsError):
        sign(restarted, key, restarted.challenge(session))


def test_staging_controls_drive_same_teams_session(operator, tmp_path, monkeypatch):
    grant, _, key = operator
    cfg, _, _ = library(tmp_path)
    rows = json.loads(cfg["evidence_catalogue"].read_bytes())
    for row in rows:
        row["license"] = "CC BY 4.0"
    cfg["evidence_catalogue"].write_text(json.dumps(rows))
    host = StudioHost(tmp_path, tmp_path/"sessions", tmp_path/"ledger", **cfg)
    host.phase = grant
    monkeypatch.setattr(host.evaluation, "verify_inputs", lambda evidence: None)
    headers = {"X-AMR-Evaluation":"fixture-phase-operator-token-1234"}
    app = create_app(host, render_teams=True)
    with TestClient(app,base_url="http://localhost") as admin, TestClient(app,base_url="http://localhost") as other:
        def control(client, op, body=None, auth=headers):
            return client.post("/api/phase/"+op, json=body or {}, headers=auth)
        assert control(other, "challenge").status_code == 401
        for client in (admin, other):
            client.post("/api/login", json={"password":"phase-participant"}).raise_for_status()
        assert control(admin, "challenge", auth={}).status_code == 403
        proof = sign(grant, key, control(admin, "challenge").json())
        assert control(other, "activate", proof).status_code == 409
        control(admin, "activate", proof).raise_for_status()
        assert control(other, "models").status_code == 409
        check_models(grant.provider)
        selection = {"model":FULL, "planningVariant":"seeded", "useVisualCards":False}
        assert control(admin, "select", selection).json() == selection
        assert control(admin, "estimate", {"model":FULL, "kind":"text", "calls":3}).json()["fits"]
        assert not other.get("/api/session").json()["nativeAgent"]
        before = admin.get("/api/session").json()
        reset = admin.post("/api/reset", json={}).json()
        assert reset["nativeAgent"] and reset["sessionId"] == before["sessionId"]
        transport = FixtureTransport()
        def reply(result):
            context = json.loads(transport.payloads[-1]["input"][0]["content"][0]["text"])
            result["output"][0].update(name="SelectSlides", arguments=json.dumps({
                "pages":[context["candidates"][0]["key"]], "gap":False, "title":"UK-VARSS surveillance"}))
        transport.modify = reply
        grant.provider._post = transport
        chat = {"message":"Prepare a UK-VARSS 2022 surveillance briefing.",
                "settings":{"model":"openai","count":2}, "requestId":"holdout-en-seeded"}
        acquired = 0
        while host.native_capacity.acquire(blocking=False):
            acquired += 1
        try:
            busy = admin.post("/api/chat", json=chat)
            assert busy.status_code == 503 and busy.json()["detail"] == "Another presentation is processing. Retry shortly."
            assert not transport.payloads
        finally:
            for _ in range(acquired):
                host.native_capacity.release()
        turn = admin.post("/api/chat",json=chat)
        assert turn.is_success and turn.json()["model_used"]
        assert admin.post("/api/chat",json=chat).json() == turn.json()
        assert admin.post("/api/chat",json={**chat,"message":"Different brief"}).status_code == 409
        assert len(transport.payloads) == 1
        assert transport.payloads[0]["model"] == FULL
        assert control(other, "close").status_code == 409
        assert admin.post("/api/acceptance/challenge",json={},headers=headers).status_code == 403
        assert control(admin, "close").json()["closed"]
        assert not admin.get("/api/session").json()["nativeAgent"]
        assert control(other, "audit", auth={}).status_code == 403
        assert control(admin, "audit").json()["calls"] == 1
        assert not host.evaluation.ledger.exists() and not host.acceptance.ledger.exists()
