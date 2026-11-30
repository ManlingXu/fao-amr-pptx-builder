import pytest
import httpx


def test_evidence_groups_count_only_approved_editable_pages():
    from scripts.evaluate_native_agent import assess
    case = {"count":3, "labels":{"a":["x:2"], "b":["y:3"]}}
    plan = {"cover":{"title":"Fixture"}, "slides":[{"source_id":"x","page":2}],
            "storyline":[{"sourceId":"y","page":3}]}
    result = assess(case, plan)
    assert result["groupsHit"] == ["a"] and result["groupsMissing"] == ["b"]
    assert result["requestedCountMet"] is False


@pytest.mark.parametrize("value", ["http://example.test", "https://x.example/a", "https://a@b.example",
                                   "https://x.example?to=y", "file:///tmp/x"])
def test_origin_excludes_unexpected_paths_and_credentials(value):
    from scripts.evaluate_native_agent import checked_origin
    with pytest.raises(ValueError):
        checked_origin(value)


def test_journal_never_replays_an_uncertain_dispatch(tmp_path):
    from scripts.evaluate_native_agent import Journal
    j = Journal(tmp_path, "http://localhost:8765")
    def failed():
        raise TimeoutError("fixture")
    with pytest.raises(TimeoutError):
        j.once("card-1", failed)
    loaded = Journal(tmp_path, "http://localhost:8765")
    with pytest.raises(ValueError, match="uncertain"):
        loaded.once("card-1", lambda: pytest.fail("replayed"))


def test_staging_uses_only_frozen_messages_and_one_shared_cap(tmp_path, monkeypatch):
    from scripts import evaluate_native_agent as runner
    chargeable, posts = [], []
    def fake(req):
        import json
        route = req.url.path
        assert req.url.host == "localhost"
        assert ("x-amr-evaluation" in req.headers) == route.startswith("/api/evaluation/")
        body = json.loads(req.content) if req.content else {}
        posts.append((route, body))
        if route in {"/api/evaluation/audit","/api/evaluation/close"}:
            answer = {"call_limit":36,"usd_limit":3,"calls":len(chargeable),"cost_usd":0.02,
                      "committed_usd":0.02,"attempts":chargeable[:],"releaseReceiptSha256":"release"}
        elif route == "/api/evaluation/card":
            answer = {"total":12,"calls":1,"cached":len(chargeable),"pending":0}
            chargeable.append({"model":"fixture-vision"})
        elif route == "/api/reset":
            answer = {"sessionId":"fixture","authenticated":True,"role":"user","nativeAgent":True}
        elif route == "/api/chat":
            chargeable.append({"model":"fixture-planner"})
            case = next(c for c in runner.cases() if body["message"] in (c["brief"],c["revision"]))
            assert "labels" not in body
            answer = {"slides":[],"settings":runner.settings(case,"openai"),"model_used":True,"agentTrace":["SelectSlides"]}
        else:
            pytest.fail(route)
        return httpx.Response(200,json=answer)
    baseline = {"releaseReceiptSha256":"release","cases":{c["id"]:{p:{"groupsHit":[]} for p in ("brief","revision")}
                for c in runner.cases()}}
    with httpx.Client(base_url="http://localhost",transport=httpx.MockTransport(fake)) as client:
        remote=runner.Remote(client,"fixture-operator-token","release")
        report=runner.run_evaluation(remote,runner.Journal(tmp_path,"http://localhost"),baseline,tmp_path,tmp_path)
        with pytest.raises(ValueError,match="route"):
            remote.request("https://elsewhere.invalid/api/evaluation/card",body={})
    assert len(chargeable)==18 and report["audit"]["calls"]==18
    assert report["acceptance"]["twelveVisualCards"] and not report["passed"]
    assert [b["message"] for r,b in posts if r=="/api/chat"] == [
        c[p] for c in runner.cases() for p in ("brief","revision")]
    assert [r for r,_ in posts].count("/api/evaluation/close")==1


def test_mismatched_release_stops_before_charging(tmp_path):
    from scripts.evaluate_native_agent import Remote, Journal, paid_request
    methods = []
    def mismatched(req):
        methods.append(req.url.path)
        return httpx.Response(200,json={"releaseReceiptSha256":"another-release"})
    with httpx.Client(base_url="http://localhost",transport=httpx.MockTransport(mismatched)) as client:
        with pytest.raises(ValueError,match="release receipt"):
            paid_request(Remote(client,"fixture","expected"), Journal(tmp_path,"http://localhost"),"card-1",
                         "/api/evaluation/card",{})
    assert methods == ["/api/evaluation/audit"]


def test_unavailable_dpapi_selects_memory_before_login(tmp_path, monkeypatch):
    from scripts import evaluate_native_agent as runner
    order = []
    def unavailable(data, **options):
        order.append("preflight")
        raise ValueError("unavailable fixture profile")
    monkeypatch.setattr(runner, "dpapi", unavailable)
    persist, recover = runner.cookie_cache(tmp_path/"cookie", enabled=True)
    assert order == ["preflight"] and persist is None and recover() is None
    persist, recover = runner.cookie_cache(tmp_path/"cookie", enabled=False)
    assert order == ["preflight"] and persist is None and recover() is None
    assert not list(tmp_path.iterdir())


def test_real_local_session_artifacts_pass_original_and_nsa_preview_checks(tmp_path, monkeypatch):
    import json
    from fastapi.testclient import TestClient
    from scripts.serve_studio import StudioHost, create_app
    from scripts.evaluate_native_agent import Remote, artifacts
    from test_studio_evidence import library
    config, pages, _ = library(tmp_path)
    path = config["evidence_catalogue"]
    entries = json.loads(path.read_bytes())
    for entry in entries:
        entry.update(license="CC BY 4.0",author="Fixture author")
    path.write_text(json.dumps(entries),encoding="utf-8")
    monkeypatch.setenv("PPT_STUDIO_USER_PASSWORD","fixture-password")
    host = StudioHost(tmp_path,tmp_path/"sessions",tmp_path/"ledger",**config)
    class LocalAudit(Remote):
        def audit(self):
            return {"calls":0,"cost_usd":0}
    with TestClient(create_app(host,render_teams=True),base_url="http://localhost") as client:
        remote=LocalAudit(client,"unused","fixture-release")
        remote.request("/api/login",body={"password":"fixture-password"})
        plan = remote.request("/api/chat",body={"message":"Annual survey",
            "selection":[{k:p[k] for k in ("source_id","source_sha256","page_number")} for p in pages[:2]]})
        results = artifacts(remote,plan,tmp_path/"evaluation",config["originals_dir"],styled=True)
    assert results["original"]["nativePages"]==results["nsa"]["previewVerifiedSourcePages"]==2
    assert results["nsa"]["designs"][0]["status"]=="adapted"
