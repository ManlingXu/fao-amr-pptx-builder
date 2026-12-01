import copy
import json

import httpx
import pytest

from scripts import evaluate_native_agent as runner


def previous():
    attempts = [{"call_id":str(i), "model":runner.VISION if i < 12 else runner.PLANNER,
                 "status":"completed", "http_status":200, "cost_usd":0.01357155 if i==0 else 0,
                 "reserved_usd":.3} for i in range(15)]
    cards = [{"locator":{"sourceId":"s","originalSlide":i,"sha256":"a"*64},
              "status":"model-observed-unreviewed","visualAnnotation":{"topic":"example"}}
             for i in range(1,7)]
    return {"receiptSha256":"pinned", "audit":{"calls":15,"cost_usd":0.01357155,"committed_usd":0.01357155,
            "attempts":attempts,"knowledgeCards":cards}, "firstRun":{"requestedCards":12,"completedCards":6,
            "phases":{c["id"]:{p:{"status":"failed" if p=="brief" else "notAttempted"} for p in ("brief","revision")}
                      for c in runner.cases()}}}


def cumulative(prior):
    a = copy.deepcopy(prior["audit"])
    a.update(call_limit=36,usd_limit=3,releaseReceiptSha256="release",
             carryIn={"receiptSha256":"pinned","calls":15,"imageCalls":12,"costNanousd":13571550})
    for row in a["attempts"]:
        row.update(function_name=None,error_class=None)
    return a


@pytest.mark.parametrize("detail,expected", [
    ("A model selection must use distinct issued candidate keys within the requested count.", "distinct issued"),
    ("unknown opaque string sk-fixture-secret", None),
    ({"arbitrary":"sk-fixture-secret"}, None)])
def test_scoped_http_diagnostics_do_not_log_arbitrary_details(detail, expected):
    with httpx.Client(base_url="http://localhost",transport=httpx.MockTransport(
            lambda req:httpx.Response(400,json={"detail":detail}))) as client:
        with pytest.raises(runner.EvaluationHTTPError) as caught:
            runner.Remote(client,"fixture","release").request("/api/chat",body={})
    assert "sk-fixture" not in str(caught.value)
    if expected:
        assert expected in str(caught.value)


def test_carry_in_refuses_card_route_and_changed_receipts():
    prior = previous()
    a = cumulative(prior)
    routes = []
    def handle(req):
        routes.append(req.url.path)
        return httpx.Response(200,json=a)
    with httpx.Client(base_url="http://localhost",transport=httpx.MockTransport(handle)) as client:
        remote=runner.Remote(client,"fixture","release",continuation=prior)
        assert remote.audit()["calls"]==15
        with pytest.raises(ValueError):
            remote.request("/api/evaluation/card",body={})
        a["attempts"][0]["call_id"]="changed"
        with pytest.raises(ValueError,match="carry-in"):
            remote.audit()
        a=cumulative(prior)
        a["calls"]+=1
        a["attempts"].append({"call_id":"16","model":runner.VISION})
        with pytest.raises(ValueError,match="planning"):
            remote.audit()
    assert routes==["/api/evaluation/audit"]*3


@pytest.mark.parametrize("wrong_owner",[True,False])
def test_activation_binds_owner_receipt_and_six_cards_without_persisting_signature(tmp_path,monkeypatch,wrong_owner):
    from scripts import continuation_grant
    prior=previous()
    routes=[]
    challenge={"version":1,"boot":"b"*64,"receiptSha256":"pinned","session":"f"*64 if wrong_owner else "c"*64}
    def handle(req):
        routes.append(req.url.path)
        if req.url.path.endswith("/challenge"):
            return httpx.Response(200,json=challenge)
        assert req.headers["x-amr-evaluation"]=="token"
        body=json.loads(req.content)
        assert body=={"receiptSha256":"pinned","signature":"fixture-signature","knowledgeCards":prior["audit"]["knowledgeCards"]}
        return httpx.Response(200,json={"active":True})
    def sign(value, key):
        assert not wrong_owner and value==challenge
        return "fixture-signature"
    monkeypatch.setattr(continuation_grant,"sign_once",sign)
    with httpx.Client(base_url="http://localhost",transport=httpx.MockTransport(handle)) as client:
        remote=runner.Remote(client,"token","release",continuation=prior)
        journal=runner.Journal(tmp_path,"http://localhost")
        def activate():
            return runner.activate_evaluation(remote,prior,tmp_path/"key","c"*64)
        if wrong_owner:
            with pytest.raises(ValueError,match="owner"):
                journal.once("activate",activate)
            with pytest.raises(ValueError,match="uncertain"):
                journal.once("activate",activate)
        else:
            assert journal.once("activate",activate)==journal.once("activate",activate)=={"active":True}
    assert routes==(["/api/evaluation/challenge"] if wrong_owner else ["/api/evaluation/challenge","/api/evaluation/activate"])
    assert "fixture-signature" not in journal.path.read_text()


def test_unknown_paid_delivery_records_safe_checkpoint_and_refuses_replay(tmp_path):
    prior = previous()
    audit = cumulative(prior)
    calls = []
    def handle(req):
        if req.url.path.endswith("/audit"):
            return httpx.Response(200,json=audit)
        calls.append(req.url.path)
        return httpx.Response(503,json={"detail":"The local engine could not finish this operation. Check the source files or model configuration."})
    with httpx.Client(base_url="http://localhost",transport=httpx.MockTransport(handle)) as client:
        remote=runner.Remote(client,"fixture","release",continuation=prior)
        journal=runner.Journal(tmp_path,"http://localhost")
        with pytest.raises(runner.EvaluationHTTPError):
            runner.paid_request(remote,journal,"first","/api/chat",{})
        step=journal.data["steps"]["first"]
        assert step["status"]=="dispatching" and "local engine" in step["error"] and step["auditBefore"]["calls"]==15
        with pytest.raises(ValueError,match="uncertain"):
            runner.paid_request(remote,runner.Journal(tmp_path,"http://localhost"),"first","/api/chat",{})
    assert calls==["/api/chat"]


def test_audit_cannot_silently_spend_before_or_between_journaled_turns(tmp_path):
    journal=runner.Journal(tmp_path,"http://localhost")
    audit = cumulative(previous())
    with pytest.raises(ValueError,match="fresh continuation"):
        runner.check_checkpoint(journal,{**audit,"calls":16})
    journal.once("first",lambda:{"auditAfter":audit})
    with pytest.raises(ValueError,match="authenticated checkpoint"):
        runner.check_checkpoint(journal,{**audit,"committed_usd":.4})


@pytest.mark.parametrize("failure",[True,False])
def test_continuation_runs_only_authorized_turns_and_stops_at_first_failure(tmp_path,monkeypatch,failure):
    prior=previous()
    a=cumulative(prior)
    posts=[]
    def handle(req):
        import json
        route=req.url.path
        body=json.loads(req.content) if req.content else {}
        posts.append((route,body))
        if route=="/api/reset":
            result={"sessionId":"fixture","authenticated":True,"role":"user","nativeAgent":True}
        elif route=="/api/chat":
            a["calls"]+=1
            a["attempts"].append({"call_id":str(a["calls"]),"model":runner.PLANNER,"status":"completed",
                                  "http_status":200,"cost_usd":.001,"reserved_usd":.3})
            a["cost_usd"]=a["committed_usd"]=round(a["cost_usd"]+.001,8)
            if failure:
                return httpx.Response(400,json={"detail":"Unexpected action from the planning model."})
            case=next(c for c in runner.cases() if body["message"] in (c["brief"],c["revision"]))
            labels=list(case["labels"].values())
            source,page=labels[-1][0].rsplit(":",1)
            result={"slides":[{"source_id":source,"page":int(page),"id":"p"}],
                    "model_used":True,"agentTrace":[{"tool":"SelectSlides","call":str(a["calls"])}]}
        elif route in {"/api/evaluation/audit","/api/evaluation/close"}:
            result=a.copy()
            if route.endswith("/close"):
                result["personalTrial"]={"available":body["allowPersonal"]}
        else:
            pytest.fail(route)
        return httpx.Response(200,json=result)
    monkeypatch.setattr(runner,"artifacts",lambda *args,**kwargs:{"original":{}})
    baseline={"releaseReceiptSha256":"release","cases":{c["id"]:{p:{"groupsHit":[group]}
        for p,group in zip(("brief","revision"),c["labels"])} for c in runner.cases()}}
    with httpx.Client(base_url="http://localhost",transport=httpx.MockTransport(handle)) as client:
        remote=runner.Remote(client,"token","release",continuation=prior)
        run=runner.run_evaluation(remote,runner.Journal(tmp_path,"http://localhost"),baseline,tmp_path,tmp_path,
                                  continuation=prior)
    messages=[body["message"] for route,body in posts if route=="/api/chat"]
    approved=[case[p] for case in runner.cases() for p in ("brief","revision")]
    assert messages==(approved[:1] if failure else approved)
    assert all("/card" not in route for route,_ in posts)
    assert run["cardsSummary"]["completed"]==6 and not run["acceptance"]["twelveVisualCards"]
    assert run["continuationUsage"]["calls"]==len(messages) and run["audit"]["calls"]==15+len(messages)
    assert run["personalEligibility"]["available"] is (not failure)
    for c in runner.cases():
        for p in ("brief","revision"):
            phase=run["cases"][c["id"]][p]
            assert phase["baselineGroupsHit"]==baseline["cases"][c["id"]][p]["groupsHit"]
            if failure:
                assert "groupDelta" not in phase
            else:
                assert len(phase["providerAttempts"])==1
    if failure:
        assert "Unexpected action" in run["cases"]["ethics-en"]["brief"]["error"]
        assert run["cases"]["ethics-en"]["revision"]["status"]=="notAttempted"
    assert (tmp_path/"results.json").is_file()
