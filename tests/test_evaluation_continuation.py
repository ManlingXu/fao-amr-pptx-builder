import base64
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from test_agent_provider import FixtureTransport, TOOLS, PNG
from test_knowledge_cards import BUNDLE, reply
from presentation_search import knowledge_cards as cards
from presentation_search.native_evaluation import NativeEvaluation


ROOT = Path(__file__).resolve().parents[1]
RELEASE = ROOT / "examples/corpus_release/receipt.json"
BRIEFS = ROOT / "examples/corpus_release/integrated-holdouts.json"
PINNED = ROOT / "examples/corpus_release/staging-continuation.json"


def test_original_exact_paid_receipt():
    from presentation_search.evaluation_continuation import read_receipt
    r = read_receipt(PINNED, RELEASE, BRIEFS)
    assert r["costNanousd"] == 13_571_550 and len(r["attempts"]) == 15
    assert len({a["response_id"] for a in r["attempts"]}) == 15


@pytest.fixture
def trial(tmp_path, monkeypatch):
    from presentation_search import evaluation_continuation as spec
    monkeypatch.setenv("OPENAI_API_KEY","fixture-key")
    monkeypatch.setenv("PPT_AGENT_CARDS",str(tmp_path / "restored"))
    monkeypatch.setenv("PPT_AGENT_PILOT_BUNDLE",str(BUNDLE))
    cached=cards.KnowledgeCardStore(tmp_path/"observation_fixture")
    cards.annotate_pilot(BUNDLE,cached,cards.PILOT_MODEL,reply,max_calls=6)
    obs=cached.export_observations()
    key=Ed25519PrivateKey.generate()
    r=json.loads(PINNED.read_bytes())
    r["signingPublicKey"]=base64.b64encode(key.public_key().public_bytes(
        serialization.Encoding.Raw,serialization.PublicFormat.Raw)).decode()
    r["observationsSha256"]=spec.checksum(obs)
    path=tmp_path/"carry.json"
    path.write_text(json.dumps(r))
    monkeypatch.setattr(spec,"RECEIPT_SHA256",spec.checksum(r))
    def create(name):
        return NativeEvaluation(tmp_path/name, RELEASE, BRIEFS, continuation_path=path)
    return create,SimpleNamespace(session_id="operator"),key,obs


def grant(eval, session, key, obs):
    from presentation_search.evaluation_continuation import message_bytes
    challenge=eval.challenge(session)
    return {"receiptSha256":challenge["receiptSha256"],"knowledgeCards":obs,
            "signature":base64.b64encode(key.sign(message_bytes(challenge))).decode()}


def test_boot_grant_and_immutable_spend(tmp_path, trial, monkeypatch):
    create,owner,key,obs=trial
    first,other=create("ledger"),create("restarted")
    proof=grant(first,owner,key,obs)
    for engine,session,payload in [(first,owner,{}),(other,owner,proof),(first,SimpleNamespace(session_id="other"),proof),
                                    (first,owner,{**proof,"knowledgeCards":obs[:-1]})]:
        with pytest.raises(ValueError):
            engine.activate(session,proof=payload)
        assert not engine.provider
    first.activate(owner,proof=proof)
    audit=first.provider.audit()
    assert audit["calls"]==audit["carryIn"]["calls"]==15 and audit["carryIn"]["imageCalls"]==12
    assert audit["cost_usd"]==audit["committed_usd"]==0.01357155
    assert cards.KnowledgeCardStore(tmp_path/"restored").export_observations()==obs
    network=FixtureTransport()
    first.provider._post=network
    args=dict(instructions="Choose.",tools=TOOLS,data="fixture",max_output_tokens=90)
    with pytest.raises(ValueError):
        first.next_card(owner)
    with pytest.raises(ValueError):
        first.provider.call(**first.scope,**args,image_png=PNG)
    for i in range(21):
        first.provider.call(**first.scope,**{**args,"data":i})
    with pytest.raises(ValueError):
        first.provider.call(**first.scope,**args)
    after=first.provider.audit()
    assert len(network.payloads)==21 and after["calls"]==36 and after["attempts"][:15]==audit["attempts"]
    assert after["attempts"][-1]["function_name"]=="choose" and after["attempts"][-1]["error_class"] is None
    assert not first.close(allow_personal=True)["available"]
    monkeypatch.setenv("PPT_AGENT_ACTIVATION_DISABLED","1")
    with pytest.raises(ValueError):
        other.challenge(owner)


def test_sign_once_consumes_only_private_fixture(trial,tmp_path):
    from scripts.continuation_grant import sign_once
    create,owner,key,obs=trial
    e=create("database")
    challenge=e.challenge(owner)
    signer=tmp_path/"one-off.key"
    signer.write_bytes(key.private_bytes(serialization.Encoding.Raw,serialization.PrivateFormat.Raw,
                                         serialization.NoEncryption()))
    signature=sign_once(challenge,signer,receipt=e.continuation_path)
    e.activate(owner,proof={"receiptSha256":challenge["receiptSha256"],"signature":signature,"knowledgeCards":obs})
    assert not signer.exists()
    with pytest.raises((ValueError,OSError)):
        sign_once(challenge,signer,receipt=e.continuation_path)


def test_six_bounded_comparison_turns_and_one_personal_handoff(trial):
    create,owner,key,obs=trial
    engine=create("bound.sqlite")
    engine.activate(owner,proof=grant(engine,owner,key,obs))
    network=FixtureTransport()
    engine.provider._post=network
    args=dict(instructions="Choose.",tools=TOOLS,max_output_tokens=90)
    for msg in sorted(engine.allowed):
        turn=engine.for_turn(owner,msg)
        assert turn.max_reasoning_steps==2
        turn(**args,data=[msg,1])
        turn(**args,data=[msg,2])
        with pytest.raises(ValueError):
            turn(**args,data=[msg,3])
    assert engine.provider.audit()["calls"] == 27 and len(network.payloads)==12
    assert engine.close(allow_personal=True)["available"]
    personal=SimpleNamespace(session_id="personal")
    engine.claim(personal)
    turn=engine.for_turn(personal,"new owner brief")
    assert turn.max_reasoning_steps==3
    for i in range(3):
        turn(**args,data=i)
    assert engine.provider.audit()["calls"]==30
    with pytest.raises(ValueError):
        turn(**args,data=4)
    engine.end_personal(personal)
    assert not engine.claimable()


def test_host_requires_explicit_grant_and_can_decline_handoff(trial,tmp_path,monkeypatch):
    from fastapi.testclient import TestClient
    from scripts.serve_studio import StudioHost, create_app
    from test_studio_evidence import library
    create,_,key,obs=trial
    cfg,_,_=library(tmp_path)
    monkeypatch.setenv("PPT_AGENT_EVALUATION_TOKEN","operator-fixture-has-thirty-two-characters")
    monkeypatch.setenv("PPT_STUDIO_USE_CONTEXT","fao-internal-noncommercial-demo")
    monkeypatch.setenv("PPT_STUDIO_USER_PASSWORD","fixture-participant-password")
    monkeypatch.setenv("PPT_AGENT_CONTINUATION_REQUIRED","1")
    h=StudioHost(tmp_path,tmp_path/"sessions",tmp_path/"ledger",**cfg)
    assert h.evaluation.continuation_path==PINNED
    h.evaluation=create("protected-test-ledger")
    monkeypatch.setattr(h.evaluation,"verify_inputs",lambda evidence:None)
    with TestClient(create_app(h,render_teams=True),base_url="http://localhost") as client:
        client.post("/api/login",json={"password":"fixture-participant-password"}).raise_for_status()
        def control(op,body=None):
            return client.post("/api/evaluation/"+op,json=body or {},
                               headers={"X-AMR-Evaluation":"operator-fixture-has-thirty-two-characters"})
        assert control("activate").status_code==409
        challenge=control("challenge").json()
        from presentation_search.evaluation_continuation import message_bytes
        sig=base64.b64encode(key.sign(message_bytes(challenge))).decode()
        control("activate",{"signature":sig,"receiptSha256":challenge["receiptSha256"],"knowledgeCards":obs}).raise_for_status()
        assert control("audit").json()["calls"]==15
        assert control("card").status_code==409
        assert not control("close",{"allowPersonal":False}).json()["personalTrial"]["available"]
