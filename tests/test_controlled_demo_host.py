import io
import json
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from pptx import Presentation
from presentation_search.evidence_ingest import extract_pages

from test_studio_evidence import library

from scripts.serve_studio import StudioHost, create_app


def test_demo_scope_requires_authenticated_sessions(tmp_path, monkeypatch):
    monkeypatch.setenv("PPT_STUDIO_USE_CONTEXT","fao-internal-noncommercial-demo")
    monkeypatch.delenv("PPT_STUDIO_USER_PASSWORD", raising=False)
    with pytest.raises(ValueError,match="password"):
        StudioHost(tmp_path,tmp_path/"sessions",tmp_path/"ledger")


def test_demo_files_close_after_release_change(tmp_path, monkeypatch):
    monkeypatch.setenv("PPT_STUDIO_USER_PASSWORD","owned-fixture-password")
    host = StudioHost(tmp_path,tmp_path/"sessions",tmp_path/"ledger",service_factory=lambda *a,**k:
                      SimpleNamespace(new_session=lambda:{}, evidence=SimpleNamespace(check_current=stale)))
    host.evidence_config = {"evidence_manifest":"fixture"}
    token, session=host.new("user")
    doc=session.folder/"brief.pptx"
    doc.write_bytes(b"fixture")
    session.files[("v1","brief.pptx")]=doc
    with TestClient(create_app(host,render_teams=True),base_url="http://localhost") as client:
        client.cookies.set("ppt_studio_session",token)
        assert client.get("/api/files/v1/brief.pptx").status_code == 409


def stale():
    raise ValueError("The evidence collection changed.")

def test_private_grant_reaches_pin_preview_export_and_revocation(tmp_path, monkeypatch):
    cfg, pages, _ = library(tmp_path)
    sid = pages[1]["source_id"]
    catalogue = json.loads(cfg["evidence_catalogue"].read_bytes())
    owner = catalogue[0]["publisher"] = "Fixture author"
    path = cfg["originals_dir"] / catalogue[0]["file"]
    deck = Presentation(path)
    deck.slides[1].notes_slide.notes_text_frame.text = "© 2021 " + owner
    deck.save(path)
    scanned = extract_pages(path, sid, source_uri=catalogue[0]["source_uri"], language="en")
    page = scanned[1]
    digest = catalogue[0]["sha256"] = page["source_sha256"]
    cfg["evidence_catalogue"].write_text(json.dumps(catalogue))
    cfg["evidence_manifest"].write_text(json.dumps({"schema_version":1,"pages":scanned+pages[3:]}))
    decision = {"version":1,"decisions":[{"source_id":sid,"source_sha256":digest,"pages":[2],
        "scope":"whole-slide","decision":"allow","intended_use":"fao-internal-noncommercial-demo",
        "authority":"Fixture author","reviewer":"Fixture reviewer","reference":"Fixture decision 12",
        "conditions":"Internal review only.","reviewed_on":"2025-01-01"}]}
    register = tmp_path / "decisions.json"
    register.write_text(json.dumps(decision))
    coverage = tmp_path / "coverage.json"
    coverage.write_text(json.dumps({"schemaVersion":1,"sources":{sid:{"sourceSha256":digest,
        "byteVerified":True,"pageCount":3,"pages":[{"page":2,"nativeReuse":False,
        "rightsFlags":["source-publisher-ownership"],"technicalStatus":"native-copy-supported","rightsStatus":"missing-terms",
        "reasonCodes":["missing-terms"]}]}}}))
    monkeypatch.setenv("PPT_STUDIO_DEMO_PERMISSIONS",str(register))
    monkeypatch.setenv("PPT_STUDIO_REUSE_COVERAGE",str(coverage))
    monkeypatch.setenv("PPT_STUDIO_USER_PASSWORD","owned-fixture-password")
    host = StudioHost(tmp_path,tmp_path/"public",tmp_path/"budget",**cfg)
    assert page["page_id"] in host.evidence().blocked_native
    monkeypatch.setenv("PPT_STUDIO_USE_CONTEXT","fao-internal-noncommercial-demo")
    host = StudioHost(tmp_path,tmp_path/"sessions",tmp_path/"ledger",**cfg)
    with TestClient(create_app(host,render_teams=True),base_url="http://localhost") as client:
        pin = {k:page[k] for k in ("source_id","source_sha256","page_number")}
        payload = {"message":"Survey results","selection":[pin],"settings":{"count":1}}
        assert client.post("/api/chat",json=payload).status_code in (401,403)
        assert client.post("/api/login",json={"password":"owned-fixture-password"}).is_success
        plan = client.post("/api/chat",json=payload)
        assert plan.is_success, plan.text
        assert plan.json()["slides"][0]["id"] == page["page_id"]
        stats = client.get("/api/history").json()["stats"]
        assert (stats["planningCandidates"],stats["technicallyCopyable"],stats["nativeEligible"]) == (6,1,1)
        response = client.post("/api/export",json={})
        assert response.is_success, response.text
        files = response.json()["versions"][-1]["files"]
        source = client.get(files["sources"]).json()[-1]
        assert source["reuse_eligibility"]["approvalReference"] == "Fixture decision 12"
        original = Presentation(io.BytesIO(client.get(files["pptx"]).content))
        assert original.slides[-1].shapes[-1].has_table
        notes = original.slides[-1].notes_slide.notes_text_frame.text
        assert "Internal review only." in notes and "© 2021 Fixture author" in notes
        decision["decisions"][0]["decision"] = "deny"
        register.write_text(json.dumps(decision))
        assert client.get(files["pptx"]).status_code == 409
        assert page["page_id"] in host.evidence().blocked_native
