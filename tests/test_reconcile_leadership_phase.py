from types import SimpleNamespace
import httpx
import pytest
from scripts.grade_leadership_phase import FROZEN, HOLDOUT, ORIGIN, digest, read_json
from scripts.evaluate_native_agent import save
from scripts.reconcile_leadership_phase import recover_chat


def scenario(tmp_path, *, paid=False, charged=False, timeout=False):
    key = "lead-" + FROZEN[:10] + "-zh-education-" + ("D" if paid else "A") + "-brief"
    arm = "D" if paid else "A"
    selected = {"model":"fixture","planningVariant":"agentic" if paid else "seeded","useVisualCards":False}
    b = {"session":digest(b"session"), "origin":ORIGIN,"holdout":FROZEN,"model":"fixture",
         "previousModel":"fixture","release":"edition","cards":"cards"}
    save(tmp_path / "checkpoint.json", {"binding":b, "pending":{"id":key}, "active":["zh-education",arm]})
    dest = tmp_path / "zh-education" / arm / "brief"
    before = {"calls":0,"attempts":[],"selection":selected,"releaseReceiptSha256":"edition",
              "cardManifestSha256":"cards","closed":False,"committed_usd":0, "cost_usd":0}
    save(dest / "before.json", before)
    posted = []
    def handler(req):
        if req.url.path == "/api/session":
            body = {"authenticated":True,"role":"user","sessionId":"session"}
        elif req.url.path == "/api/phase/audit":
            body = {**before, **({"calls":1,"attempts":[{"call_id":"c","model":"fixture"}]} if charged else {})}
        elif req.url.path == "/api/history":
            body = {"topic":"","slides":[],"agentTrace":[]}
        elif req.url.path == "/api/chat":
            import json
            posted.append(json.loads(req.content))
            if timeout:
                raise httpx.ReadTimeout("Lost reply")
            if len(posted) == 1:
                return httpx.Response(409,json={"detail":"Phase turn already attempted. Reconcile history and audit before continuing."})
            body = {"topic":"new","slides":[],"evidence_mode":True,"native_reuse":True}
        else:
            raise AssertionError(req.url.path)
        return httpx.Response(200,json=body)
    return httpx.Client(base_url=ORIGIN,transport=httpx.MockTransport(handler)), posted, dest


def test_recover_offline_old_busy_and_confirmed_null_marker(tmp_path):
    c, posted, dest = scenario(tmp_path)
    with c:
        result = recover_chat(c, output=tmp_path, observed_offline_503=True, allow_offline_replacement=True)
    assert result["outcome"] == "offline-replacement-after-confirmed-409"
    assert len(posted) == 2 and posted[0]["settings"]["model"] == "offline"
    assert posted[1] == {**posted[0],"requestId":posted[0]["requestId"]+".offline-recovery-1"}
    assert read_json(dest/"returned.json")["recoveredBy"] == result["outcome"]
    assert read_json(tmp_path/"checkpoint.json")["pending"] is None


@pytest.mark.parametrize("paid,charged",[(True,False),(False,True),(True,True)])
def test_legacy_503_and_unbound_changed_ledger_never_replay_paid(tmp_path,paid,charged):
    c, posted, _ = scenario(tmp_path,paid=paid,charged=charged)
    with c,pytest.raises(ValueError):
        recover_chat(c,output=tmp_path,observed_offline_503=True,allow_offline_replacement=True)
    assert not posted


def test_uncertain_recovery_cannot_be_submitted_again(tmp_path):
    c,posted,_ = scenario(tmp_path,timeout=True)
    with c:
        with pytest.raises(httpx.ReadTimeout):
            recover_chat(c, output=tmp_path, observed_offline_503=True,allow_offline_replacement=True)
        with pytest.raises(ValueError,match="already attempted"):
            recover_chat(c, output=tmp_path, observed_offline_503=True,allow_offline_replacement=True)
    assert len(posted)==1
