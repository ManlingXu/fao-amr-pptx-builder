import json

import pytest

from presentation_search.studio_service import StudioService
from test_studio_evidence import library


def test_native_tool_loop_can_search_inspect_select_and_restyle_without_model(tmp_path):
    cfg, pages, _ = library(tmp_path)
    catalogue = json.loads(cfg["evidence_catalogue"].read_bytes())
    for edition in catalogue:
        edition["license"] = "CC BY 4.0"
    cfg["evidence_catalogue"].write_text(json.dumps(catalogue))
    service = StudioService(tmp_path, tmp_path/"drafts", **cfg)
    state = service.new_session()
    calls = []

    def respond(**request):
        context = request["data"]
        names = {tool["name"] for tool in request["tools"]}
        calls.append(names)
        candidates = context["candidates"]
        if len(calls) == 1:
            return {"name":"SearchSlides","arguments":{"query":"Surveillance results"},"call_id":"r1"}
        if len(calls) == 2:
            return {"name":"InspectSlide","arguments":{"page":candidates[0]["key"]},"call_id":"r2"}
        return {"name":"SelectSlides","arguments":{"pages":[candidates[0]["key"]],"gap":False},"call_id":"r3"}

    state.settings["model"] = "openai"
    planned = service.turn(state,"Survey results in UK-VARSS 2022", {"count":2}, agent_call=respond)
    assert planned["model_used"] and len(planned["slides"]) == 1
    assert planned["slides"][0]["source_id"].endswith("2022")
    assert [t["tool"] for t in planned["agentTrace"]] == ["SearchSlides","InspectSlide","SelectSlides"]
    assert service.turn(state,"apply settings",{"template":"field"},agent_call=respond)["slides"][0]["id"] == planned["slides"][0]["id"]
    finished = service.turn(state,"confirm",{"template":"original"},agent_call=respond)
    assert finished["versions"] and len(calls)==3


def test_invented_tool_locator_cannot_modify_existing_outline(tmp_path):
    cfg, _, _ = library(tmp_path)
    service = StudioService(tmp_path, tmp_path/"drafts", **cfg)
    state = service.new_session()
    before = service.snapshot(state)
    def invented(**kwargs):
        return {"name":"SelectSlides","arguments":{"pages":["made-up"],"gap":False},"call_id":"fixture"}
    with pytest.raises(ValueError,match="candidate"):
        service.turn(state,"UK-VARSS 2024 survey results",{"model":"openai"},agent_call=invented)
    assert service.snapshot(state) == before


def test_existing_json_index_and_explicit_compound_export(tmp_path):
    cfg, _, _ = library(tmp_path)
    catalogue = json.loads(cfg["evidence_catalogue"].read_bytes())
    for edition in catalogue:
        edition["license"] = "CC BY 4.0"
    cfg["evidence_catalogue"].write_text(json.dumps(catalogue))
    service = StudioService(tmp_path, tmp_path/"drafts", **cfg)
    state = service.new_session()
    steps = []
    def reason(**request):
        names = {t["name"] for t in request["tools"]}
        assert "GeneratePresentation" in names
        if not steps:
            steps.append("lookup")
            return {"name":"FindEditions","arguments":{"query":"UK-VARSS 2022"}}
        assert request["data"]["toolResults"][-1]["result"]["editions"][0]["id"].endswith("2022")
        key = request["data"]["candidates"][0]["key"]
        return {"name":"GeneratePresentation","arguments":{"pages":[key],"gap":False,"title":"UK-VARSS surveillance"}}
    result = service.turn(state,"Survey results in UK-VARSS 2022 and export the deck",
                          {"model":"openai","count":2},agent_call=reason)
    assert result["versions"] and result["agentTrace"][-1]["tool"] == "GeneratePresentation"
    from pptx import Presentation
    pptx = service.output_dir/result["versions"][-1]["id"]/"brief.pptx"
    assert result["cover"]["title"] == Presentation(pptx).slides[0].shapes.title.text == "UK-VARSS surveillance"
    assert "export the deck" in state.topic


def test_select_schema_lists_only_issued_pages_and_research_recovers(tmp_path):
    cfg, _, _ = library(tmp_path)
    svc = StudioService(tmp_path, tmp_path/"drafts", **cfg)
    state = svc.new_session()
    calls = []
    def reason(**request):
        tools = {t["name"]:t for t in request["tools"]}
        choices = tools["SelectSlides"]["parameters"]["properties"]["pages"]
        assert choices["maxItems"] == request["data"]["sourceSlots"]
        assert choices["items"]["enum"] == [r["key"] for r in request["data"]["candidates"]]
        calls.append(True)
        if len(calls) == 1:
            return {"name":"InspectSlide","arguments":{"page":"unknown"}}
        assert request["data"]["toolResults"][-1]["result"]["available"] is False
        return {"name":"SelectSlides","arguments":{"pages":[choices["items"]["enum"][0]],"gap":False,
                                                 "title":"Surveillance"}}
    plan=svc.turn(state,"Survey in UK-VARSS 2022",{"model":"openai","count":2},agent_call=reason)
    assert plan["model_used"] and len(calls)==2
    assert svc.evidence.edition_scope("Source ID: vmd-uk-varss-2022.") == {"vmd-uk-varss-2022"}
    assert svc.evidence.edition_scope("Source ID: missing-edition.") == {"missing-edition"}
