import json
from io import BytesIO

from fastapi.testclient import TestClient
from pptx import Presentation

from scripts.serve_studio import StudioHost, create_app
from test_studio_evidence import library


def test_search_can_find_rights_held_pages_without_changing_the_deck(tmp_path):
    kw, _, _ = library(tmp_path)
    host = StudioHost(tmp_path, tmp_path / "sessions", tmp_path / "ledger", **kw)
    with TestClient(create_app(host), base_url="http://localhost") as client:
        client.get("/api/session")
        result = client.post("/api/chat", json={"message": "Find original slides about participating farms"})
        assert result.status_code == 200
        data = result.json()
        assert data["citations"] and data["slides"] == [] and not data["topic"]
        assert all(c["sourceSha256"] and c["page"] and c["sourceUrl"] for c in data["citations"])
        assert all(c["reuseStatus"] == "rights review required" for c in data["citations"])


def test_review_only_plan_works_without_original_download_and_preserves_scoped_revisions(tmp_path, monkeypatch):
    kw, _, _ = library(tmp_path)
    host = StudioHost(tmp_path, tmp_path / "sessions", tmp_path / "ledger", **kw)
    def forbid_read(*args, **kwargs):
        raise AssertionError("A held locator must not open original bytes")
    monkeypatch.setattr(host.evidence(), "open_source", forbid_read)
    with TestClient(create_app(host, render_teams=True), base_url="http://localhost") as client:
        client.get("/api/session")
        def turn(message, **extra):
            res = client.post("/api/chat", json={"message":message, **extra})
            assert res.is_success, res.text
            return res.json()
        plan = turn("UK-VARSS 2022 participating farms", settings={"count":3})
        refs = plan["storyline"]
        assert len(refs) == 2 and plan["slides"] == [] and "preview_pptx_url" not in plan
        assert all(r["sourceId"] == "vmd-uk-varss-2022" and r["sourceSha256"] and r["selectionReason"]
                   and r["outputPosition"] is None and r["sourceUrl"] and r["reuseStatus"] == "rights review required"
                   for r in refs)
        assert all(not {"body","claims","visual","matched_objects","objectIds"} & r.keys() for r in refs)
        assert "rights review" in turn("explain planned page 1")["reply"]
        moved = turn("move planned page 2 to planned page 1")["storyline"]
        assert [r["evidenceId"] for r in moved] == [r["evidenceId"] for r in reversed(refs)]
        resized = turn("改为4页")["storyline"]
        assert [r["evidenceId"] for r in resized[:2]] == [r["evidenceId"] for r in moved]
        assert len(resized) == 3 and {r["sourceId"] for r in resized} == {"vmd-uk-varss-2022"}
        assert turn("remove planned page 2")["storyline"][0]["evidenceId"] == moved[0]["evidenceId"]
        assert not client.post("/api/export",json={}).json()["versions"]
        assert not client.get("/api/preview/deck.pptx").is_success
        missing = turn("topic: source_id:missing-survey-edition participating farms")
        assert not missing["storyline"] and not missing["slides"]


def test_ranked_plan_and_export_keep_separate_original_pages(tmp_path):
    kw, pages, _ = library(tmp_path)
    catalogue = kw["evidence_catalogue"]
    docs = json.loads(catalogue.read_text("utf-8"))
    # Tied original pages sort by source ID. Only the later edition permits copying.
    docs[1]["license"] = "CC BY 4.0"
    catalogue.write_text(json.dumps(docs),encoding="utf-8")
    host = StudioHost(tmp_path, tmp_path / "sessions", tmp_path / "ledger", **kw)
    with TestClient(create_app(host, render_teams=True),base_url="http://localhost") as client:
        client.get("/api/session")
        res = client.post("/api/chat",json={"message":"Participating farms", "settings":{"count":2}})
        assert res.is_success, res.text
        plan = res.json()
        assert len(plan["storyline"]) == len(plan["slides"]) == 1
        primary, alternative = plan["storyline"][0], plan["slides"][0]
        assert primary["sourceId"] == docs[0]["source_id"] and primary["outputPosition"] is None
        assert alternative["source_id"] == docs[1]["source_id"] and alternative["selection_type"] == "editable alternative"
        preview = client.get(plan["preview_pptx_url"])
        assert len(Presentation(BytesIO(preview.content)).slides) == 2
        version = client.post("/api/export",json={}).json()["versions"][-1]
        report = client.get(version["files"]["sources"]).json()
        assert [r["page_id"] for r in report if r["kind"] == "source_slide"] == [alternative["id"]]
        # An explicit pin must reject a held page and preserve the existing user's draft.
        held = {k:pages[0][k] for k in ("source_id","source_sha256","page_number")}
        assert client.post("/api/chat",json={"message":"Specific selection","selection":[held]}).status_code == 400
        assert client.get("/api/history").json()["slides"][0]["id"] == alternative["id"]
