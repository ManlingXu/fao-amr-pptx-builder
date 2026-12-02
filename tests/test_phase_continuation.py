import base64
import copy
import hashlib
import json
from types import SimpleNamespace

import pytest

from presentation_search import phase_continuation as spec, phase_evaluation as phase
from presentation_search.acceptance_evaluation import public_bytes, release_digest
from presentation_search.evaluation_continuation import canonical, checksum
from scripts.phase_grant import init_key, sign_once
from scripts.build_phase_settlement import publish_settlement
from test_phase_evaluation import operator


def historical_audit(grant):
    rows = []
    for i, model in enumerate([phase.SOL]*6 + [phase.NANO], 1):
        image = model == phase.NANO
        inputs, cached, outputs = (1000, 100, 100) if image else (160000, 2000, 350)
        writes = [] if image else [2000, 156000]
        pin, p_cache, pout = phase.PHASE_RATES[model]
        charge = (inputs - cached - sum(writes))*pin + cached*p_cache + outputs*pout
        charge += sum(n*r for n,r in zip(writes, phase.CACHE_WRITE_RATES.get(model, ())))
        reserve = phase.PhaseProvider.reservation_input_tokens * (pin if image else 5000) + 900*pout
        rows.append({"call_id":f"{i:024x}", "response_id":f"resp_fixture{i}", "http_status":200,
                     "model":model, "status":"completed" if i != 4 else "invalid_response",
                     "error_class":None if i != 4 else "response_incomplete", "function_name":"submit_card" if image else "SearchSlides",
                     "latency_ms":112, "cost_usd":charge/phase.BILLION, "reserved_usd":reserve/phase.BILLION,
                     "input_tokens":inputs,"cached_tokens":cached,"output_tokens":outputs, "hits":1,
                     **({} if image else {"cache_write_30m_tokens":writes[0],"cache_write_12h_tokens":writes[1]})})
    total = sum(round(r["cost_usd"]*phase.BILLION) for r in rows)/phase.BILLION
    return {"calls":len(rows), "call_limit":240, "usd_limit":5, "cache_hits":len(rows), "cost_usd":total,
            "committed_usd":total, "attempts":rows, "grant":phase.RUN, "closed":True, "image_limit":50,
            "image_calls":1, "selection":{"model":phase.FULL,"planningVariant":"agentic","useVisualCards":True},
            "max_steps":phase.STEPS.copy(), "releaseReceiptSha256":release_digest(grant.receipt),
            "cardManifestSha256":release_digest(grant.manifest)}


@pytest.fixture
def history(operator, tmp_path, monkeypatch):
    grant, session, old_key = operator
    release = tmp_path / "deployed"
    release.mkdir()
    before_public = public_bytes(grant.public_key)
    monkeypatch.setattr(spec, "RELEASE", release)
    monkeypatch.setattr(spec, "PREDECESSOR_PUBLIC", base64.b64encode(before_public).decode())
    monkeypatch.setattr(spec, "SETTLEMENT_PATH", release / "settlement.json")
    monkeypatch.setattr(spec, "SETTLEMENT_SHA256", None)
    monkeypatch.setattr(phase, "CARD_MANIFEST", grant.manifest)
    grant.receipt = release / "receipt.json"
    grant.receipt.write_text('{"release":"phase"}')
    old_challenge = grant.challenge(session)
    original = sign_once(old_challenge, old_key, receipt=grant.receipt, public_key=grant.public_key, manifest=grant.manifest)
    issued = json.loads(old_key.with_name(old_key.name+".issued").read_bytes())
    assert issued == old_challenge
    prior = {"challenge":hashlib.sha256(json.dumps(issued,sort_keys=True).encode()).hexdigest(),"proof":original}
    new_key, new_public = tmp_path / "next.key", release / "staging-phase.pub"
    new_public.write_text(init_key(new_key), encoding="ascii")
    audit = historical_audit(grant)
    return grant, session, audit, issued, prior, new_key, new_public


def test_closed_prior_required_and_every_charge_repriced(history):
    grant, _, audit, issued, prior, _, pub = history
    def build(candidate):
        return spec.build_settlement(candidate, issued, prior, public_bytes(pub), grant.receipt, grant.manifest)
    assert build(audit)["closedAuditSha256"] == checksum(audit)
    for name,value in (("cost_usd",0),("committed_usd",5),("closed",False),("calls",1),
                       ("releaseReceiptSha256","0"*64),("cardManifestSha256","0"*64)):
        with pytest.raises(ValueError):
            build({**audit,name:value})
    for field,value in (("cache_write_12h_tokens",0),("reserved_usd",.5),("cost_usd",.1),
                        ("status","pending"),("response_id",audit["attempts"][1]["response_id"]),
                        ("call_id",audit["attempts"][1]["call_id"]),("cached_tokens",90000)):
        damaged=copy.deepcopy(audit)
        damaged["attempts"][0][field]=value
        with pytest.raises(ValueError):
            build(damaged)
    with pytest.raises(ValueError):
        spec.build_settlement(audit,issued,{**prior,"challenge":"0"*64},public_bytes(pub),grant.receipt,grant.manifest)
    with pytest.raises(ValueError):
        spec.build_settlement(audit,issued,prior,public_bytes(grant.public_key),grant.receipt,grant.manifest)


def test_one_successor_carries_identical_attempt_prefix_and_limits(history, tmp_path, monkeypatch):
    grant, session, audit, issued, prior, key, pub = history
    nxt=phase.PhaseEvaluation(tmp_path/"next.sqlite",grant.receipt,pub,grant.manifest)
    with pytest.raises(ValueError):
        nxt.challenge(session)
    settlement=spec.build_settlement(audit,issued,prior,public_bytes(pub),grant.receipt,grant.manifest)
    marker = tmp_path / "operator.raw.issued"
    publish_settlement(marker, spec.SETTLEMENT_PATH, settlement)
    publish_settlement(marker, spec.SETTLEMENT_PATH, settlement)
    with pytest.raises(ValueError):
        publish_settlement(marker, tmp_path / "second-settlement.json", {**settlement, "successorPublicKeySha256":"0"*64})
    with pytest.raises(ValueError):
        nxt.challenge(session)
    monkeypatch.setattr(spec,"SETTLEMENT_SHA256",checksum(settlement))
    with pytest.raises(ValueError):
        grant.challenge(session)
    challenge=nxt.challenge(session)
    expected={"receiptSha256":checksum(settlement),"calls":7,"imageCalls":1,"costNanousd":round(audit["cost_usd"]*phase.BILLION)}
    assert challenge["carryIn"] == expected
    def sign(ch):
        return sign_once(ch,key,receipt=nxt.receipt,public_key=pub,manifest=nxt.manifest)
    with pytest.raises(ValueError):
        sign({**challenge,"carryIn":{**expected,"costNanousd":0}})
    proof=sign(challenge)
    with pytest.raises(ValueError):
        nxt.activate(SimpleNamespace(role="user",session_id="other",retired=False),proof)
    nxt.activate(session,proof)
    restored=nxt.audit()
    assert restored["carryIn"] == expected and restored["attempts"] == audit["attempts"]
    assert restored["usd_limit"]==5 and restored["calls"]==7 and restored["image_calls"]==1
    assert restored["cost_usd"]==restored["committed_usd"]==audit["cost_usd"]
    nxt.provider.checked={model:{"available":True} for model in (phase.FULL,phase.MINI,phase.NANO)}
    selection = {"model":phase.MINI, "useVisualCards":True, "planningVariant":"agentic"}
    assert nxt.select(selection) == selection and nxt.for_turn(session).max_reasoning_steps == 6
    for bad in (0,-1,7,True,"3"):
        with pytest.raises(ValueError):
            nxt.select({**selection,"stepLimit":bad})
    for variant in ("previous","seeded"):
        with pytest.raises(ValueError):
            nxt.select({**selection,"planningVariant":variant,"stepLimit":4})
    assert nxt.select({**selection,"stepLimit":3})["stepLimit"] == 3
    limited = nxt.for_turn(session)
    assert limited.max_reasoning_steps == 3
    monkeypatch.setattr(nxt.provider,"call",lambda **kwargs: {})
    assert [limited() for _ in range(3)] == [{},{},{}]
    with pytest.raises(ValueError):
        limited()
    assert not nxt.provider.estimate({"model":phase.FULL,"kind":"text","calls":1})["fits"]
    assert nxt.provider.estimate({"model":phase.MINI,"kind":"text","calls":1})["fits"]
    nxt.provider.text_model=phase.FULL
    assert not nxt.provider.can_plan(**nxt.scope)
    nxt.close(session)
    no_ledger=phase.PhaseEvaluation(tmp_path/"after-restart.sqlite",grant.receipt,pub,grant.manifest)
    with pytest.raises(ValueError):
        no_ledger.activate(session,proof)
    with pytest.raises(FileExistsError):
        sign(no_ledger.challenge(session))
    spec.SETTLEMENT_PATH.write_bytes(canonical({**settlement,"closedAuditSha256":"0"*64}))
    with pytest.raises(ValueError):
        no_ledger.challenge(session)


def test_initial_grant_has_no_step_limit_override(operator):
    grant, session, key = operator
    proof = sign_once(grant.challenge(session),key,receipt=grant.receipt,public_key=grant.public_key,manifest=grant.manifest)
    grant.activate(session,proof)
    with pytest.raises(ValueError):
        grant.select({"model":phase.MINI,"planningVariant":"agentic","useVisualCards":True,"stepLimit":3})


def test_installed_public_settlement_matches_full_ledger_without_dispatch(tmp_path):
    receipt = phase.RELEASE / "receipt.json"
    expected = json.loads(spec.SETTLEMENT_PATH.read_bytes())["audit"]
    grant = phase.grant_terms(receipt, public_bytes(phase.PUBLIC_KEY), phase.CARD_MANIFEST)
    assert grant["carryIn"] == {"receiptSha256":spec.SETTLEMENT_SHA256, "calls":85, "imageCalls":38,
                                "costNanousd":372767300}
    provider = phase.PhaseProvider("fixture", ledger_path=tmp_path/"rehearsal.sqlite")
    provider.activate(run_id=phase.RUN, operator_id="offline-roundtrip", release_id=grant["releaseReceiptSha256"])
    audit = provider.audit()
    assert audit["attempts"] == expected["attempts"] and audit["committed_usd"] == expected["cost_usd"]
    provider.checked = {phase.NANO:{"available":True}}
    remaining = provider.estimate({"model":phase.NANO,"calls":12,"kind":"image"})
    assert remaining["fits"] and remaining["remainingUsd"] == 4.6272327
    assert not provider.estimate({"model":phase.NANO,"calls":13,"kind":"image"})["fits"]
    provider.close()
