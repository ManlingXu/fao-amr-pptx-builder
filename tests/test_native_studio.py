import hashlib
import io
import json
from zipfile import ZipFile

from fastapi.testclient import TestClient
import pytest
from pptx import Presentation
from pptx.util import Inches

from presentation_search.evidence_ingest import extract_pages
from scripts.serve_studio import StudioHost, create_app
from test_assembly import source_deck
from test_studio_evidence import library


def test_original_media_extension_case_across_publishers_is_unique():
    from presentation_search.assembly import _Draft
    with ZipFile(io.BytesIO(),"w") as archive:
        draft=_Draft(archive,native_reuse=True)
        parts=[draft.allocate("ppt/media/image1."+ext) for ext in ("PNG","png","Png")]
    assert len(set(p.casefold() for p in parts))==3


def test_default_plan_presents_complete_native_pages_from_different_canvases_before_template(tmp_path, monkeypatch):
    root=tmp_path/"originals"
    root.mkdir()
    pages, entries, picks = [], [], []
    for i, title in enumerate(("المسح السنوي", "年度调查")):
        key = f"survey-{i}"
        path = root/(key+".pptx")
        source_deck(path,title)
        deck=Presentation(path)
        if i:
            deck.slide_width=Inches(13.333)
        slide=deck.slides[1]
        group=slide.shapes.add_group_shape()
        group.shapes.add_textbox(Inches(1),Inches(4),Inches(2),Inches(1)).text="Study area"
        deck.save(path)
        source=extract_pages(path,key,page_numbers=[2])
        pages+=source
        entries.append({"source_id":key,"sha256":source[0]["source_sha256"],"file":path.name,"title":title,
                        "source_uri":f"https://example.org/{key}","author":"Synthetic fixture",
                        "license":"CC BY 4.0","reuse_approval":{"decision":"allow","scope":"whole-slide","pages":[2],
                            "source_id":key,"source_sha256":source[0]["source_sha256"],"reviewer":"Fixture author",
                            "reference":"Synthetic fixture authored for this test"}})
        picks.append({k:source[0][k] for k in ("source_id","source_sha256","page_number")})
    manifest=tmp_path/"pages.json"
    manifest.write_text(json.dumps({"schema_version":1,"pages":pages}),encoding="utf-8")
    catalog=tmp_path/"sources.json"
    catalog.write_text(json.dumps(entries),encoding="utf-8")
    monkeypatch.delenv("PPT_STUDIO_USER_PASSWORD",raising=False)
    host=StudioHost(tmp_path,tmp_path/"sessions",tmp_path/"ledger",evidence_manifest=manifest,
                    evidence_catalogue=catalog,originals_dir=root)
    with TestClient(create_app(host),base_url="http://localhost") as client:
        client.get("/api/session")
        draft=client.post("/api/chat",json={"message":"Annual survey review","selection":picks})
        assert draft.is_success, draft.text
        plan=draft.json()
        assert plan["settings"]["count"]==3 and plan["cover"]["title"]=="Annual survey review"
        assert [r["output_position"] for r in plan["slides"]]==[2,3]
        preview=client.get(plan["preview_pptx_url"])
        assert preview.is_success, preview.text[:200]
        deck=Presentation(io.BytesIO(preview.content))
        assert len(deck.slides)==3 and deck.slides[0].shapes.title.text=="Annual survey review"
        for i,pg in enumerate(list(deck.slides)[1:]):
            original=Presentation(root/entries[i]["file"]).slides[1]
            assert original.shapes.title.text in [s.text for s in pg.shapes if s.has_text_frame]
            assert original.notes_slide.notes_text_frame.text in pg.notes_slide.notes_text_frame.text
            assert any(sh.has_table for sh in pg.shapes)
            ch=next(sh.chart for sh in pg.shapes if sh.has_chart)
            source_ch=next(sh.chart for sh in original.shapes if sh.has_chart)
            assert ch.series[0].values==source_ch.series[0].values
            assert ch.part.chart_workbook.xlsx_part.blob==source_ch.part.chart_workbook.xlsx_part.blob
            assert any(getattr(sh,"shapes",None) for sh in pg.shapes)
        v=client.post("/api/export",json={})
        assert v.is_success,v.text
        report=client.get(v.json()["versions"][-1]["files"]["sources"]).json()
        assert [r["kind"] for r in report]==["cover","source_slide","source_slide"]
        assert [r["page_id"] for r in report[1:]]==[p["page_id"] for p in pages]
        assert all(r["native_integrity"]["verified"] for r in report[1:])
        assert all(r["reuse_eligibility"]["nativeReuse"] and r["reuse_eligibility"]["licenseUrl"] for r in report[1:])
        assert "creativecommons.org" in deck.slides[1].notes_slide.notes_text_frame.text
    entries[0].pop("reuse_approval")
    entries[0]["license"]="No reproduction"
    catalog.write_text(json.dumps(entries),encoding="utf-8")
    with TestClient(create_app(host),base_url="http://localhost") as user:
        user.get("/api/session")
        refusal=user.post("/api/chat",json={"message":"Review","selection":picks[:1]})
        assert refusal.status_code == 400 and "reuse" in refusal.json()["detail"]


def test_release_page_decisions_apply_to_discovery_pin_and_final_export(tmp_path,monkeypatch):
    from presentation_search.studio_service import StudioService
    config,pages,_=library(tmp_path)
    entries=json.loads(config["evidence_catalogue"].read_text(encoding="utf-8"))
    sid=entries[0]["source_id"]
    def decision(n,allowed,rights,basis,reasons):
        return {"page":n,"nativeReuse":allowed,"technicalStatus":"native-copy-supported","rightsStatus":rights,
                "rightsBasis":basis,"reasonCodes":reasons}
    approved=decision(1,True,"approved-whole-slide","documented-human-decision",[])
    approved["approvalReference"]="Fixture author decision A"
    held=decision(2,False,"cc-by-4.0","catalogue-terms",["page-rights-notice"])
    coverage=tmp_path/"coverage.json"
    coverage.write_text(json.dumps({"schemaVersion":1,"sources":{sid:{"sourceSha256":entries[0]["sha256"],
        "byteVerified":True,"pageCount":3,"pages":[approved,held],"sourceNotice":"Per-page permission",
        "attribution":{"title":"Survey reports"},"licenseUrl":"","rightsNotice":"Retain source credit"}}}),encoding="utf-8")
    monkeypatch.setenv("PPT_STUDIO_REUSE_COVERAGE",str(coverage))
    # A release is an exclusion ledger. The original, scoped, operator-owned
    # decision authorizes reuse; an "approved" bit and reference alone cannot.
    unsigned=StudioService(tmp_path,tmp_path/"unapproved",**config)
    assert pages[0]["page_id"] in unsigned.evidence.blocked_native
    entries[0]["reuse_approval"]={"source_id":sid,"source_sha256":entries[0]["sha256"],"scope":"whole-slide",
        "pages":[1],"reviewer":"Fixture creator","decision":"allow","reference":approved["approvalReference"]}
    config["evidence_catalogue"].write_text(json.dumps(entries),encoding="utf-8")
    svc=StudioService(tmp_path,tmp_path/"exports",**config)
    ref=lambda p:{k:p[k] for k in ("source_id","source_sha256","page_number")}
    assert pages[0]["page_id"] not in svc.evidence.blocked_native
    state=svc.new_session()
    result=svc.turn(state,"Annual survey",selection=[ref(pages[0])])
    assert result["slides"][0]["reuse_eligibility"]["approvalReference"]=="Fixture author decision A"
    assert svc.turn(state,"confirm")["versions"]
    for p in (pages[1],pages[2]):
        assert p["page_id"] in svc.evidence.blocked_native
        with pytest.raises(ValueError,match="reuse"):
            svc.turn(state,"Annual survey",selection=[ref(p)])
