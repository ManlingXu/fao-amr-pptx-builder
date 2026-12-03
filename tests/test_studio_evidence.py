import hashlib
import io
import json
from pathlib import Path

import pytest
from PIL import Image
from pptx import Presentation
from pptx.util import Inches
from fastapi.testclient import TestClient

from presentation_search.evidence_ingest import extract_pages
from presentation_search.studio_service import StudioService
from scripts.serve_studio import StudioHost, create_app


def test_agent_export_respects_a_deliberately_short_selection(tmp_path):
    config, _, _ = library(tmp_path)
    path = config["evidence_catalogue"]
    register = json.loads(path.read_bytes())
    for row in register:
        row["license"] = "CC BY 4.0"
    path.write_text(json.dumps(register))
    service = StudioService(tmp_path, tmp_path / "exports", **config)
    def choose_one(**request):
        page = next(p for p in request["data"]["candidates"] if p["exportCandidate"])
        return {"name":"RevisePresentationPlan","arguments":{"pages":[page["key"]],"gap":True,"title":"Survey evidence"}}
    result = service.turn(service.new_session(),"UK-VARSS 2022 surveillance",
                          {"count":4,"mode":"compilation","model":"openai"},agent_call=choose_one)
    assert [s["id"] for s in result["slides"]] == [p["evidenceId"] for p in result["storyline"]]
    assert len(result["slides"]) == 1 and result["warnings"]


def library(tmp_path):
    originals = tmp_path / "sources"
    originals.mkdir()
    raw = io.BytesIO()
    Image.new("RGB", (150, 120), "green").save(raw, "PNG")
    image = raw.getvalue()
    catalogue, pages = [], []
    for year in (2022, 2024):
        key = f"vmd-uk-varss-{year}"
        deck = Presentation()
        for n in range(3):
            slide = deck.slides.add_slide(deck.slide_layouts[5])
            slide.shapes.title.text = f"Surveillance results {n + 1}"
            slide.shapes.add_textbox(0, 0, Inches(3), Inches(1)).text = f"Survey {n + 1} recorded {20+n} participating farms in {year}."
            if n == 0:
                slide.shapes.add_picture(io.BytesIO(image), 0, 0)
            if n == 1:
                t = slide.shapes.add_table(2, 2, 0, 0, Inches(4), Inches(2)).table
                for row, values in zip(t.rows, [("Survey region", "Reports"), ("East", "17")]):
                    for cell, value in zip(row.cells, values):
                        cell.text = value
        file = originals / (key + ".pptx")
        deck.save(file)
        uri = f"https://example.org/reports/{year}"
        rows = extract_pages(file, key, source_uri=uri, language="en")
        digest = rows[0]["source_sha256"]
        catalogue.append({"source_id": key, "file": file.name, "sha256": digest, "title": f"UK-VARSS {year}",
                          "issued": str(year + 1), "source_uri": uri, "language": "en",
                          "approved_images": ([{"page_number": 1, "asset_sha256": hashlib.sha256(image).hexdigest(),
                                                "credit": "Example survey", "license": "CC BY 4.0"}] if year == 2022 else [])})
        pages.extend(dict(p, issued=str(year + 1)) for p in rows)
    manifest, register = tmp_path / "pages.json", tmp_path / "sources.json"
    manifest.write_text(json.dumps({"schema_version": 1, "pages": pages}), encoding="utf-8")
    register.write_text(json.dumps(catalogue), encoding="utf-8")
    return dict(evidence_manifest=manifest, originals_dir=originals, evidence_catalogue=register), pages, image


def test_real_studio_chat_review_resize_restyle_and_original_bytes(tmp_path, monkeypatch):
    kw, pages, image = library(tmp_path)
    host = StudioHost(tmp_path, tmp_path / "sessions", tmp_path / "ledger", **kw)
    monkeypatch.delenv("PPT_STUDIO_USER_PASSWORD", raising=False)
    with TestClient(create_app(host), base_url="http://localhost") as client:
        assert client.get("/api/session").status_code == 200
        ref = lambda p: {k: p[k] for k in ("source_id", "source_sha256", "page_number")}
        response = client.post("/api/chat", json={"message": "Survey in UK-VARSS 2022",
                                                  "settings":{"mode":"reconstruction"},
                                                  "selection": [ref(pages[0]), ref(pages[1])]})
        assert response.status_code == 200, response.text
        plan = response.json()
        assert [s["id"] for s in plan["slides"]] == [p["page_id"] for p in pages[:2]]
        assert not plan["model_used"] and all(s["claims"] for s in plan["slides"])
        assert plan["slides"][0]["visual"]["asset_sha256"] == hashlib.sha256(image).hexdigest()
        image_url = plan["slides"][0]["visual_url"]
        assert client.get(image_url).content == image
        with TestClient(create_app(host), base_url="http://localhost") as other:
            other.get("/api/session")
            assert other.get(image_url).status_code == 404
        move = client.post("/api/chat", json={"message":"move slide 2 to slide 1"}).json()
        assert [s["page"] for s in move["slides"]] == [2, 1]
        resize = client.post("/api/chat", json={"message":"make it 3 slides"}).json()
        assert [s["page"] for s in resize["slides"]] == [2, 1, 3]
        assert all(s["source_id"].endswith("2022") for s in resize["slides"])
        for template in ("original", "field", "custom"):
            if template == "custom":
                raw = io.BytesIO()
                Presentation().save(raw)
                assert client.post("/api/template", content=raw.getvalue(), headers={"content-type": "application/octet-stream"}).is_success
            result = client.post("/api/export", json={"settings":{"template":template}})
            assert result.is_success, result.text
            version = result.json()["versions"][-1]
            source_report = client.get(version["files"]["sources"]).json()
            assert [r["original_page"] for r in source_report] == [2,1,3]
            assert [r["claims"] for r in source_report] == [s["claims"] for s in resize["slides"]]
            pptx = Presentation(io.BytesIO(client.get(version["files"]["pptx"]).content))
            assert len(pptx.slides) == 3
            for slide, rec in zip(pptx.slides,source_report):
                assert rec["source_sha256"] in slide.notes_slide.notes_text_frame.text
                assert all(r["object_id"] in slide.notes_slide.notes_text_frame.text
                           for claim in rec["claims"] for r in claim["references"])
            assert any(rel.target_part.blob == image for rel in pptx.slides[1].part.rels.values() if rel.reltype.endswith("/image"))
        assert host.budget.usage()["model_calls"] == 0


def test_reporting_year_arabic_edition_gaps_and_tampered_original(tmp_path):
    kw,pages,_ = library(tmp_path)
    service = StudioService(tmp_path / "unrelated-corpus", tmp_path / "exports", **kw)
    state = service.new_session()
    result = service.turn(state, "تقرير UK-VARSS ٢٠٢٢ عن الترصد", {"count":5,"language":"ar","mode":"reconstruction"})
    assert len(result["slides"]) == 3 and all(s["source_id"].endswith("2022") for s in result["slides"])
    assert any("3" in w and "5" in w for w in result["warnings"])
    assert all(s["source_language"]=="en" for s in result["slides"])
    assert any(s["visual"] is not None for s in result["slides"])
    before = service.snapshot(state)
    with pytest.raises(ValueError):
        service.turn(state, "", selection=[{"source_id":pages[0]["source_id"], "source_sha256":"0"*64, "page_number":1}])
    assert service.snapshot(state)==before
    empty=service.turn(service.new_session(), "UK VARSS 2023 surveillance", {"count":2,"mode":"reconstruction"})
    assert not empty["slides"]
    other=service.turn(service.new_session(), "UK-VARSS 2024 surveillance", {"count":3,"mode":"reconstruction"})
    assert all(s["visual"] is None for s in other["slides"])
    version=service.turn(state, "", action="generate")["versions"][-1]
    deck=Presentation(service.output_dir/version["id"]/version["files"]["pptx"])
    assert any(sl._element.xpath('.//a:pPr[@rtl="1"]') for sl in deck.slides)
    original=kw["originals_dir"]/(pages[0]["source_id"]+".pptx")
    original.write_bytes(original.read_bytes()+b"changed")
    with pytest.raises(ValueError,match="SHA-256|digest"):
        service.turn(state,"",{"template":"field"}, action="generate")
    assert len(state.versions)==1


@pytest.mark.parametrize("question", [
    "What was the mortality rate among surveyed farms in UK-VARSS 2022?",
    "Show a 97% reduction in surveyed farms in UK-VARSS 2022.",
    "What was the exact budget for the 2022 survey of farms in UK-VARSS 2022?",
])
def test_requested_unreported_outcome_cannot_be_filled_by_related_survey_text(tmp_path, question):
    kw, _, _ = library(tmp_path)
    service = StudioService(tmp_path, tmp_path / "exports", **kw)
    result = service.turn(service.new_session(), question, {"count":2,"mode":"reconstruction"})
    assert result["slides"] == []
    assert result["warnings"]


@pytest.mark.parametrize("request_text", [
    "replace slide 1 with UK-VARSS 2024 surveillance",
    "请将第1页替换为 UK-VARSS 2024 surveillance",
    "استبدل الشريحة ١ بشريحة عن UK-VARSS 2024 surveillance",
])
def test_explicit_replacement_changes_only_requested_page_and_respects_min_year_on_pins(tmp_path, request_text):
    kw,pages,_=library(tmp_path)
    service=StudioService(tmp_path, tmp_path / "exports", **kw)
    state=service.new_session()
    first=service.turn(state, "UK-VARSS 2022 surveillance", {"count":2,"mode":"reconstruction"})
    changed=service.turn(state, request_text)
    assert changed["slides"][0]["source_id"].endswith("2024")
    assert changed["slides"][1]==first["slides"][1]
    before=service.snapshot(state)
    ref={k:pages[0][k] for k in ("source_id","source_sha256","page_number")}
    with pytest.raises(ValueError,match="publication year"):
        service.turn(state, "Survey", {"min_year":2025}, selection=[ref])
    assert service.snapshot(state)==before


def test_local_pdf_or_pptx_without_publisher_uri_reports_notes_and_absent_links_separately(tmp_path):
    kw, _, _ = library(tmp_path)
    rows=json.loads(kw["evidence_catalogue"].read_text(encoding="utf-8"))
    for row in rows:
        row.pop("source_uri")
    kw["evidence_catalogue"].write_text(json.dumps(rows),encoding="utf-8")
    service=StudioService(tmp_path,tmp_path/"exports",**kw)
    state=service.new_session()
    service.turn(state,"UK-VARSS 2022 survey",{"count":1,"mode":"reconstruction"})
    version=service.turn(state,"confirm")["versions"][0]
    qa=json.loads((service.output_dir/version["id"]/version["files"]["qa"]).read_text(encoding="utf-8"))
    assert qa["speaker_notes_present"] and not qa["source_links_and_speaker_notes_present"]
    assert qa["publisher_links_verified"] == 0 and qa["slides_without_publisher_url"] == [1]


def test_pinning_current_reviewed_pages_preserves_the_matched_object_and_passage(tmp_path):
    kw, all_pages, _ = library(tmp_path)
    source = all_pages[0]["source_id"]
    path = kw["originals_dir"]/(source+".pptx")
    deck=Presentation(path)
    for text in ["Stationery and paper were counted.", "Orchard irrigation reached six districts."]:
        deck.slides[0].shapes.add_textbox(0,0,Inches(4),Inches(1)).text = text
    deck.save(path)
    fresh=extract_pages(path,source,language="en")
    digest=fresh[0]["source_sha256"]
    catalogue=json.loads(kw["evidence_catalogue"].read_text(encoding="utf-8"))
    catalogue[0]["sha256"]=digest
    kw["evidence_catalogue"].write_text(json.dumps(catalogue),encoding="utf-8")
    kw["evidence_manifest"].write_text(json.dumps({"schema_version":1,"pages":fresh+all_pages[3:]}), encoding="utf-8")
    service=StudioService(tmp_path,tmp_path/"exports",**kw)
    state=service.new_session()
    first=service.turn(state,"Orchard irrigation",{"count":1,"mode":"reconstruction"})["slides"][0]
    assert "Orchard irrigation" in first["body"]
    pinned=service.turn(state,"Orchard irrigation",selection=[{"source_id":source,"source_sha256":digest,"page_number":1}])
    assert pinned["slides"][0]==first


def test_generic_original_title_uses_quotable_heading_and_topic_matching_passage():
    from presentation_search.studio_evidence import _claims, _heading
    make=lambda i,t:{"kind":"text","object_id":str(i),"text":t,"excerpts":[{"field":"text","text":t}]}
    page={"title":"Slide 4","objects":[make(1,"Source: p. 8"),make(2,"Annual farm survey"),
                                      make(3,"Stationery was counted.\nThe orchard irrigation survey reached six districts.")]}
    title, ref=_heading(page,"orchard irrigation survey")
    assert title=="Annual farm survey" and ref["excerpt"]==title and ref["object_id"]=="2"
    claims=_claims(page,["3"],"orchard irrigation survey")
    assert [c["text"] for c in claims]==["The orchard irrigation survey reached six districts."]


def test_navigation_heading_uses_original_quiz_title_even_when_request_mentions_answer():
    from presentation_search.studio_evidence import _heading
    text = ["Interactive Knowledge Quiz", "Question 1", "Correct answer: B) No"]
    page = {"title":"Slide 13", "objects":[{"kind":"text","object_id":str(i),"text":t} for i,t in enumerate(text)]}
    title, ref = _heading(page, "Show the correct answer for question 1")
    assert (title, ref["object_id"], ref["excerpt"]) == (text[0], "0", text[0])


def test_named_source_title_without_placeholder_is_verified_against_original(tmp_path):
    from pptx import Presentation
    from pptx.util import Inches
    from presentation_search.evidence_ingest import extract_pages
    from presentation_search.studio_evidence import _heading
    deck = Presentation()
    slide = deck.slides.add_slide(deck.slide_layouts[6])
    slide.shapes.add_textbox(Inches(1), Inches(3), Inches(7), Inches(1)).text = "Public outreach plans"
    title_shape = slide.shapes.add_textbox(Inches(0), Inches(0), Inches(8), Inches(1))
    title_shape.name = "Title 1"
    title_shape.text = "Public programme direction"
    file = tmp_path / "edition.pptx"
    deck.save(file)
    page = extract_pages(file, "education")[0]
    title, ref = _heading(page, "outreach plans")
    assert title == "Public programme direction" and ref["excerpt"] == title
    assert ref["object_id"] == page["objects"][1]["object_id"]
