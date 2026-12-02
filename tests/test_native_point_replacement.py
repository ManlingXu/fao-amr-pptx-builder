from copy import deepcopy
import json

import pytest

from presentation_search.studio_service import StudioService
from test_studio_evidence import library


@pytest.fixture
def mixed_editions(tmp_path):
    cfg, originals, _ = library(tmp_path)
    catalogue = json.loads(cfg["evidence_catalogue"].read_bytes())
    for row in catalogue:
        row["license"] = "CC BY 4.0"
    cfg["evidence_catalogue"].write_text(json.dumps(catalogue))
    svc = StudioService(tmp_path, tmp_path / "output", **cfg)
    state = svc.new_session()
    picks = [{k:originals[i][k] for k in ("source_id","source_sha256","page_number")} for i in (3,0,5)]
    svc.turn(state, "Veterinary surveys in both editions", {"count":4}, selection=picks)
    state.cover_title = "Survey results"
    return svc, state, originals


@pytest.mark.parametrize("profile", ["seeded","agentic"])
@pytest.mark.parametrize(("language","message"), [
    ("en", "Replace slide three with another original slide on East from the same reporting edition. Keep the other source slides in order."),
    ("en", "Replace slide three with an original from the same initiative about East. Keep the opening and closing slides."),
    ("zh", "请只将第三页替换为同一版本中有关 East 的另一张原始幻灯片。其他页保持原顺序。"),
    ("ar", "من فضلك استبدل الشريحة الثالثة بشريحة أصلية أخرى عن East من الإصدار نفسه. أبق الشرائح الأخرى بالترتيب نفسه."),
])
def test_point_edit_commits_only_the_replacement(mixed_editions, language, message, profile):
    svc, state, originals = mixed_editions
    before_selected, before_story = deepcopy(state.selected), deepcopy(state.storyline)
    def forbidden(**_):
        pytest.fail("A single numbered replacement must not invoke whole-outline generation")
    forbidden.planning_variant = profile
    result = svc.turn(state, message, {"language":language,"model":"openai"}, agent_call=forbidden)
    assert [r["slide_id"] for r in state.selected] == [before_selected[0]["slide_id"], originals[1]["page_id"], before_selected[2]["slide_id"]]
    assert [r["evidenceId"] for r in state.storyline] == [before_story[0]["evidenceId"], originals[1]["page_id"], before_story[2]["evidenceId"]]
    assert state.selected[::2] == before_selected[::2] and state.storyline[::2] == before_story[::2]
    assert state.cover_title == "Survey results" and state.settings["count"] == 4
    assert result["agentTrace"][-1]["origin"] == "deterministic" and not result["model_used"]
    assert result["agentTrace"][-1]["result"]["outputPosition"] == 3


@pytest.mark.parametrize(("language","message"), [
    ("en", "Please replace only output slide three with an original about qzxunmatched. Keep all other slides."),
    ("zh", "请只替换第3页，改为关于 qzxunmatched 的原始页，其他页不变。"),
    ("ar", "استبدل الشريحة ٣ بشريحة عن qzxunmatched واترك الشرائح الأخرى كما هي."),
])
def test_no_matching_replacement_preserves_the_saved_draft(mixed_editions, language, message):
    svc, state, _ = mixed_editions
    before = deepcopy((state.selected,state.storyline,state.excluded,state.evidence_scope,state.cover_title,state.versions))
    def forbidden(**_):
        pytest.fail("A failed point edit must retain the existing plan")
    result = svc.turn(state, message, {"language":language,"model":"openai"}, agent_call=forbidden)
    assert (state.selected,state.storyline,state.excluded,state.evidence_scope,state.cover_title,state.versions) == before
    assert state.settings["count"] == 4 and result["agentTrace"][-1]["result"]["changed"] is False
    assert result["reply"] and {"en":"No ","zh":"未","ar":"لم"}[language] in result["reply"]


def test_unverifiable_candidate_cannot_be_committed_to_the_planned_or_editable_sequence(mixed_editions,monkeypatch):
    svc,state,_=mixed_editions
    before=deepcopy((state.selected,state.storyline,state.excluded))
    monkeypatch.setattr(svc.evidence,"search",lambda *a,**kw: [])
    updated=svc.turn(state,"replace planned page 2 with East")
    assert (state.selected,state.storyline,state.excluded)==before
    assert not updated["agentTrace"][-1]["result"]["changed"]


def test_context_only_candidate_cannot_displace_a_direct_topic_match(mixed_editions,monkeypatch):
    svc,state,originals=mixed_editions
    proposals=[{**svc.evidence.page_citation(row), "role":"context", "objectIds":[], "dependencies":[],
                "selectionReason":"Candidate original."} for row in (originals[2], originals[1])]
    monkeypatch.setattr(svc,"_plan",lambda *a,**kw:proposals)
    svc.turn(state,"Replace slide three with East from the same edition.")
    assert state.selected[1]["slide_id"] == originals[1]["page_id"]


def test_required_predecessor_cannot_be_removed_by_point_edit(mixed_editions):
    svc,state,_=mixed_editions
    state.storyline[2]["dependencies"]=[state.storyline[1]["evidenceId"]]
    before=deepcopy((state.selected,state.storyline,state.excluded))
    result=svc.turn(state,"Replace slide three with East from the same edition.")
    assert (state.selected,state.storyline,state.excluded) == before
    assert result["agentTrace"][-1]["result"]["issue"] == "required_by_existing_slide"


def test_same_initiative_is_bound_to_the_source_of_the_replaced_original():
    from presentation_search.native_replacement import parse_replacement

    edit = parse_replacement(
        "Replace slide three with an original from the same initiative about how to communicate "
        "clearly with a community audience. Keep the opening and closing slides."
    )
    assert edit.same_edition
    assert edit.query == "how to communicate clearly with a community audience"
