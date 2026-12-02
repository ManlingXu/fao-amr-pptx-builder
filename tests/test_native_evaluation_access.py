from fastapi.testclient import TestClient
import pytest
from types import SimpleNamespace
from scripts.serve_studio import StudioHost, create_app
from test_studio_evidence import library


def test_one_owner_password_handoff_and_remaining_turns(tmp_path, monkeypatch):
    import json
    from test_agent_provider import FixtureTransport, TOOLS
    cfg,_,_=library(tmp_path)
    catalogue = json.loads(cfg["evidence_catalogue"].read_bytes())
    for row in catalogue:
        row["license"] = "CC BY 4.0"
    cfg["evidence_catalogue"].write_text(json.dumps(catalogue))
    operator = "operator-token-for-handoff-fixture-1234567"
    password = "only-the-owner-knows-this-fixture"
    participant = "ordinary-participant-password"
    for key, value in {"PPT_AGENT_EVALUATION_TOKEN":operator,"PPT_AGENT_PERSONAL_PASSWORD":password,
                       "PPT_STUDIO_USE_CONTEXT":"fao-internal-noncommercial-demo",
                       "PPT_STUDIO_USER_PASSWORD":participant,"OPENAI_API_KEY":"fixture-key"}.items():
        monkeypatch.setenv(key,value)
    host=StudioHost(tmp_path,tmp_path/"sessions",tmp_path/"ledger",**cfg)
    monkeypatch.setattr(host.evaluation,"verify_inputs",lambda evidence:None)
    app=create_app(host,render_teams=True)
    headers={"X-AMR-Evaluation":operator}
    def login(c,p):
        return c.post("/api/login",json={"password":p})
    def control(c,op):
        return c.post("/api/evaluation/"+op,json={},headers=headers)
    with TestClient(app) as admin, TestClient(app) as owner, TestClient(app) as other:
        for c in (admin,owner,other):
            c.base_url="http://localhost"
        assert login(owner,password).status_code in (401,403,409)
        login(admin,participant).raise_for_status()
        login(other,participant).raise_for_status()
        control(admin,"activate").raise_for_status()
        assert not other.get("/api/session").json()["nativeAgent"]
        provider=host.evaluation.provider
        provider._post=FixtureTransport()
        args=dict(data="first",instructions="Select.",tools=TOOLS,max_output_tokens=90)
        provider.call(**host.evaluation.scope,**args)
        closed=control(admin,"close").json()
        assert closed["calls"]==1 and closed["personalTrial"]["available"]
        # A returning operator can reconcile spending after personal handoff.
        assert other.post("/api/evaluation/audit",json={}).status_code==403
        assert control(other,"audit").json()["calls"]==1
        assert not admin.get("/api/session").json()["nativeAgent"]
        assert control(admin,"activate").status_code==409
        assert login(owner,password).json()["personalTrial"]["remainingTurns"]==4
        assert login(other,password).status_code in (401,403,409)
        assert not other.get("/api/session").json()["nativeAgent"]
        assert control(owner,"card").status_code==403
        personal_transport = FixtureTransport()
        def select(result):
            payload = personal_transport.payloads[-1]
            context = json.loads(payload["input"][0]["content"][0]["text"])
            history = context["toolResults"]
            if not history:
                name = "ResearchBrief"
                arguments = {"edition":"any", "questions":[{"position":"any","question":"Which farms reported?",
                                                            "query":"participating farms"}]}
            elif len(history) == 1:
                name = "InspectCandidates"
                question = history[0]["result"]["questions"][0]
                arguments = {"questions":[question["id"]], "pages":[question["matched"][0]]}
            else:
                name = "SelectSlides"
                page = history[-1]["result"]["inspections"][0]
                proof = page["passages"][0]
                arguments = {"pages":[page["page"]], "gap":False, "title":"UK-VARSS surveillance",
                             "coverage":[{"question":proof["question"], "page":page["page"], "evidence":proof["key"]}]}
            assert name in {tool["name"] for tool in payload["tools"]}
            result["output"][0].update(name=name, arguments=json.dumps(arguments))
        personal_transport.modify = select
        provider._post = personal_transport
        planned=owner.post("/api/chat",json={"message":"Personal survey briefing on UK-VARSS 2022",
                            "settings":{"model":"openai","count":2}}).json()
        assert planned["model_used"] and planned["slides"][0]["source_id"].endswith("2022")
        assert [e["tool"] for e in planned["agentTrace"]] == ["ResearchBrief", "InspectCandidates", "SelectSlides"]
        assert planned["nativeAgent"] and planned["personalTrial"]["remainingTurns"] == 3
        preview=owner.head("/api/preview/deck.pptx")
        preview.raise_for_status()
        assert preview.content == b""
        assert owner.get("/api/preview/deck.pptx").is_success
        assert owner.get("/api/session").json()["personalTrial"]["remainingTurns"] == 3
        provider._post = FixtureTransport()
        session=next(s for s in host.sessions.values() if s.session_id==owner.get("/api/session").json()["sessionId"])
        for i in range(3):
            call=host.evaluation.for_turn(session,"Personal public AMR brief "+str(i))
            call(**{**args,"data":i})
        assert provider is host.evaluation.provider and provider.audit()["calls"]==7
        assert not owner.get("/api/session").json()["nativeAgent"]
        delivered=owner.post("/api/export",json={"settings":{"model":"openai","template":"original"}})
        assert delivered.is_success and delivered.json()["versions"]
        assert not delivered.json()["nativeAgent"] and delivered.json()["personalTrial"]["remainingTurns"] == 0
        with pytest.raises(ValueError):
            host.evaluation.for_turn(session,"fifth turn")(**args)
        assert provider.audit()["calls"]==7
        assert not login(other,password).is_success


@pytest.mark.parametrize("event", ["claim window expired", "session expired", "logout", "process restart", "ledger lost"])
def test_personal_handoff_ends_on_expiry_logout_or_state_loss(tmp_path, monkeypatch, event):
    from presentation_search.native_evaluation import NativeEvaluation
    config = (tmp_path/"trial.sqlite", tmp_path/"receipt.json", tmp_path/"cases.json")
    config[1].write_text("{}")
    config[2].write_text('{"cases":[]}')
    monkeypatch.setenv("OPENAI_API_KEY","unused-fixture")
    operator = SimpleNamespace(session_id="operator-fixture")
    owner = SimpleNamespace(session_id="personal-fixture")
    trial = NativeEvaluation(*config)
    trial.activate(operator)
    assert trial.close(allow_personal=True)["available"]
    if event == "claim window expired":
        trial.claim_deadline = 0
    elif event == "process restart":
        trial = NativeEvaluation(*config)
        with pytest.raises(ValueError):
            trial.activate(operator)
    else:
        trial.claim(owner)
        assert trial.active(owner)
        if event == "session expired":
            trial.personal_deadline = 0
        elif event == "logout":
            trial.end_personal(owner)
        else:
            config[0].unlink()
            assert trial.personal_status(owner)["remainingTurns"] == 0
    assert not trial.claimable() and not trial.active(owner)
    with pytest.raises(ValueError):
        trial.claim(owner)
    with pytest.raises(ValueError):
        trial.for_turn(owner, "another personal request").check_request()


def test_native_evaluation_requires_both_session_and_operator_authorization(tmp_path, monkeypatch):
    cfg,_,_=library(tmp_path)
    monkeypatch.setenv("PPT_AGENT_EVALUATION_TOKEN","fixture-operator-authorization-token-123")
    monkeypatch.setenv("PPT_STUDIO_USE_CONTEXT","fao-internal-noncommercial-demo")
    monkeypatch.setenv("PPT_STUDIO_USER_PASSWORD","fixture-participant-password")
    monkeypatch.setenv("OPENAI_API_KEY","synthetic-unused-key")
    host=StudioHost(tmp_path,tmp_path/"sessions",tmp_path/"ledger",**cfg)
    monkeypatch.setattr(host.evaluation,"verify_inputs",lambda evidence:None)
    with TestClient(create_app(host,render_teams=True),base_url="http://localhost") as client:
        assert client.post("/api/evaluation/activate",json={}).status_code==401
        client.post("/api/login",json={"password":"fixture-participant-password"}).raise_for_status()
        assert client.post("/api/evaluation/activate",json={}).status_code==403
        assert not client.get("/api/session").json()["modelAvailable"]
        headers={"X-AMR-Evaluation":"fixture-operator-authorization-token-123"}
        assert client.post("/api/evaluation/activate",json={},headers=headers).is_success
        assert client.get("/api/session").json()["modelAvailable"]
        bad=client.post("/api/chat",json={"message":"Outside the approved evaluation","settings":{"model":"openai"}})
        assert bad.status_code==400 and "approved" in bad.json()["detail"]
        assert client.post("/api/evaluation/audit",json={},headers=headers).json()["calls"]==0
        client.post("/api/reset",json={}).raise_for_status()
        assert client.get("/api/session").json()["modelAvailable"]
        client.post("/api/evaluation/close",json={},headers=headers).raise_for_status()
        assert not client.get("/api/session").json()["modelAvailable"]
        assert client.post("/api/evaluation/activate",json={},headers=headers).status_code==409
