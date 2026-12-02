import json

import pytest

from scripts.grade_leadership_phase import Checkpoint, FROZEN, HOLDOUT, score, turn_key


def test_publisher_page_order_and_verified_artifact_are_independent():
    fixture = json.loads(HOLDOUT.read_bytes())
    case = next(row for row in fixture["cases"] if row["id"] == "en-governance")
    edition = fixture["editions"][case["edition"]]
    slides = [{"source_id": edition["id"], "source_sha256": edition["sha256"], "page": n, "id": str(n)}
              for n in [9, 5]]
    plan = {"cover": {"title": "BUILD"}, "slides": slides, "model_used": False}
    initial = score(case, edition, plan, "brief", {"verified": True})
    assert len(initial["verifiedEndpointHits"]) == 2 and initial["verifiedPositions"] == []
    revised = score(case, edition, plan, "revision", {"verified": False}, previous=["5", "9"])
    assert revised["exactOrder"] and revised["samePagesAsPrior"] and revised["verifiedEndpointHits"] == []
    slides[1]["source_sha256"] = "other edition"
    result = score(case, edition, plan, "revision", {"verified": True})
    assert result["wrongEditionCount"] == 1 and len(result["verifiedEndpointHits"]) == 1


def test_gap_requires_an_empty_plan_and_a_relevant_user_facing_notice():
    fixture = json.loads(HOLDOUT.read_bytes())
    case = next(row for row in fixture["cases"] if row.get("gap"))
    edition = fixture["editions"][case["edition"]]
    plan = {"slides": [], "reply": "Planned 0 source pages."}
    assert not score(case, edition, plan, "brief", None)["gapCorrect"]
    plan["warnings"] = ["No evidence for the requested budget amount in the selected excerpts."]
    assert score(case, edition, plan, "brief", None)["gapCorrect"]
    plan["slides"] = [{"source_id": edition["id"], "source_sha256": edition["sha256"], "page": 9, "id": "p9"}]
    assert not score(case, edition, plan, "brief", {"verified": True})["gapCorrect"]


def test_uncertain_post_prevents_resume(tmp_path):
    path = tmp_path / "checkpoint.json"
    journal = Checkpoint(path, {"origin": "http://localhost"})
    def lost():
        raise TimeoutError("lost reply")
    with pytest.raises(TimeoutError):
        journal.dispatch("one-chat", lost, lambda reply: None)
    with pytest.raises(ValueError, match="unresolved POST"):
        Checkpoint(path, {"origin": "http://localhost"})


def test_trace_backed_endpoint_must_bind_the_selected_page_and_native_file():
    fixture = json.loads(HOLDOUT.read_bytes())
    case = fixture["cases"][0]
    edition = fixture["editions"][case["edition"]]
    plan = {"slides":[{"source_id":edition["id"], "source_sha256":edition["sha256"],
                       "page":case["endpoints"][0]["page"], "id":"p5"}],
            "agentTrace":[{"tool":"SelectSlides","origin":"model","result":{"finalized":True,"selectedIds":["p5"],
                          "coverage":[{"status":"supported","pageIds":["p5"],"evidenceIds":["p9:o1"]}]}}]}
    assert score(case, edition, plan, "brief", {"verified":True})["traceVerifiedEndpointHits"] == []
    plan["agentTrace"][0]["result"]["coverage"][0]["evidenceIds"] = ["p5:o2"]
    assert score(case, edition, plan, "brief", {"verified":True})["traceVerifiedEndpointHits"] == [case["endpoints"][0]["id"]]
    assert score(case, edition, plan, "brief", None)["traceVerifiedEndpointHits"] == []


def test_turn_keys_distinguish_campaign_and_actual_treatment_and_resume(tmp_path):
    p = tmp_path / "run.json"
    first = Checkpoint(p, {"model":"x"}).data["campaign"]
    assert Checkpoint(p, {"model":"x"}).data["campaign"] == first
    second = Checkpoint(tmp_path / "other.json", {"model":"x"}).data["campaign"]
    params = (FROZEN,"en-governance","C","brief")
    model = {"model":"x","planningVariant":"seeded","useVisualCards":False}
    ids = {turn_key(*params, model, first), turn_key(*params, model, second),
           turn_key(*params, {**model,"model":"y"},first), turn_key(*params, {**model,"useVisualCards":True},first)}
    assert len(ids) == 4 and max(len(i) for i in ids) <= 128
    assert turn_key(*params, model, None) == "lead-" + FROZEN[:10] + "-en-governance-C-brief"
