import csv
import hashlib
import json
from pathlib import Path

from pptx import Presentation
from pptx.util import Inches
from zipfile import ZipFile

from presentation_search.assembly import _Source
from presentation_search.reuse_eligibility import assess_reuse, assess_rights, native_page_rights_flags
from scripts.build_reuse_coverage import build


EDITION = "a"*64
ROW = {"id":"sample","sha256":EDITION,"license":"CC-BY-4.0","publisher":"Author"}
PAGE = {"source_id":"sample","source_sha256":EDITION,"page_number":2,"kind":"pptx","objects":[]}


def test_edition_and_page_grant_never_enables_unverified_bytes_or_out_of_range_page():
    args = dict(original_page=2, page_count=2, native_supported=True, page_record=PAGE)
    assert assess_reuse(ROW, byte_verified=True, **args)["nativeReuse"]
    assert not assess_reuse(ROW, byte_verified=False, **args)["nativeReuse"]
    assert not assess_reuse(ROW, byte_verified=True, **{**args,"page_count":1})["nativeReuse"]
    assert not assess_rights(ROW,original_page=2,page_record={**PAGE,"source_sha256":"b"*64})["permitted"]


def test_documented_whole_slide_grant_exceptions_and_human_decisions():
    image = {"kind":"image","text":""}
    for grant in ["CC BY 4.0","Open Government Licence v3.0 except where otherwise stated"]:
        row = {**ROW,"license":grant}
        assert assess_rights(row,original_page=2,page_record={**PAGE,"objects":[image]})["permitted"]
        held = assess_rights(row,original_page=2,page_record={**PAGE,"objects":[{"text":"Map used with permission"}]})
        assert not held["permitted"] and "page-rights-notice" in held["reasonCodes"]
    for missing in ["","See individual material terms","Reuse limited to figures and tables"]:
        assert not assess_rights({**ROW,"license":missing},original_page=2,page_record=PAGE)["permitted"]
    restricted = {**ROW,"license":""}
    approval = {"source_id":"sample","source_sha256":EDITION,"decision":"allow","pages":[2],"scope":"whole-slide",
                "reviewer":"Fixture reviewer","reference":"Fixture records 12"}
    assert assess_rights(restricted,original_page=2,approval=approval)["permitted"]
    assert not assess_rights(restricted,original_page=1,approval=approval)["permitted"]
    assert not assess_rights(restricted,original_page=2,approval={**approval,"reviewer":""})["permitted"]
    assert not assess_rights(ROW,original_page=2,approval={**approval,"decision":"deny"},page_record=PAGE)["permitted"]


def test_publisher_own_ogl_copyright_is_retained_and_separate_claims_require_review():
    vmd = {**ROW,"publisher":"UK Veterinary Medicines Directorate","license":"Open Government Licence v3.0 except where otherwise stated"}
    for own in ("© 2025 VMD","© Crown copyright 2025"):
        page = {**PAGE,"objects":[{"kind":"text","text":own}]}
        assert assess_rights(vmd,original_page=2,page_record=page)["permitted"]
        assert not assess_rights(ROW,original_page=2,page_record=page)["permitted"]
    for external in ("© 2025 VMD and Third Party","© Another publisher","© 2025 VMD; Map used with permission"):
        page = {**PAGE,"objects":[{"kind":"text","text":external}]}
        assert not assess_rights(vmd,original_page=2,page_record=page)["permitted"]


def test_original_copyright_text_box_is_independent_of_unrelated_later_boxes(tmp_path):
    p = Presentation()
    row = {**ROW,"publisher":"UK Veterinary Medicines Directorate","license":"Open Government Licence v3.0"}
    for extra in ("", "\nand Third Party"):
        s = p.slides.add_slide(p.slide_layouts[6])
        s.shapes.add_textbox(Inches(1), Inches(5), Inches(2), Inches(1)).text = "© 2021 VMD"+extra
        s.shapes.add_textbox(Inches(1), Inches(1), Inches(7), Inches(1)).text = "Antibiotic sales"
    path = tmp_path/"footer.pptx"
    p.save(path)
    with ZipFile(path) as archive:
        original = _Source(archive)
        assert native_page_rights_flags(original, 1, catalog_row=row) == []
        assert native_page_rights_flags(original, 2, catalog_row=row) == ["page-rights-notice"]


def _csv(path, rows):
    with path.open("w", encoding="utf8", newline="") as stream:
        writer = csv.DictWriter(stream,fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    return path


def _json(path, value):
    path.write_text(json.dumps(value),encoding="utf8")
    return path


def test_complete_inventory_includes_source_only_pages_historical_gaps_and_unknown_counts(tmp_path):
    original = tmp_path/"sample.pptx"
    p = Presentation()
    for label in ("First page","Second page"):
        p.slides.add_slide(p.slide_layouts[5]).shapes.title.text = label
    p.save(original)
    digest = hashlib.sha256(original.read_bytes()).hexdigest()
    good = {**ROW, "sha256":digest, "slide_count":"2"}
    bad = {**good,"id":"absent","sha256":"f"*64,"slide_count":"1","license":""}
    unknown = {**good,"id":"unknown","sha256":"","slide_count":"","license":""}
    catalog = _csv(tmp_path/"catalog.csv",[good,bad,unknown])
    verified = _csv(tmp_path/"verified.csv",[good])
    fetched = _json(tmp_path/"fetch.json",{"failed":[{"id":"absent","reason":"unavailable"},{"id":"unknown","reason":"unconfirmed edition"}]})
    index = _json(tmp_path/"index.json",{"pages":[{**PAGE,"source_sha256":digest}]})
    pack = _json(tmp_path/"pack.json",{"sources":[{"id":"absent","expectedSha256":"f"*64}],
                      "pages":[{"sourceId":"absent","page":1,"titleKind":"locator"}]})
    grant = {"source_id":"absent","source_sha256":"f"*64,"scope":"whole-slide","decision":"allow",
             "pages":[1],"reviewer":"Fixture rights reviewer","reference":"Fixture permit 9"}
    approvals = _json(tmp_path/"approvals.json",[grant,{**grant,"source_id":"sample","pages":[2]}])
    result = build(catalog,verified,fetched,index,tmp_path,pack,approvals)
    assert result["totals"]["planningCandidatePages"] == 1
    assert result["totals"]["technicallySupportedPages"] == 2
    assert result["sources"]["sample"]["pages"][1]["planningCandidate"] is True
    assert result["sources"]["sample"]["pages"][1]["rightsFlags"] == []
    assert not result["sources"]["absent"]["pages"][0]["demoEligible"]
    assert result["totals"]["knownCataloguePages"] == 3
    assert result["totals"]["unknownPageCountDocuments"] == 1
    assert result["totals"]["nativeEligiblePages"] == 2
    assert result["totals"]["historicalLocatorsMissingVerifiedBytes"] == 1
    assert result["sources"]["sample"]["pages"][0]["machineIndexed"] is False
    assert result["sources"]["sample"]["pages"][0]["nativeReuse"] is True
    assert result["sources"]["absent"]["fetchIssue"]["reason"] == "unavailable"
    assert result["sources"]["absent"]["pages"][0]["reuseApproval"] == grant
    assert result["sources"]["absent"]["pages"][0]["nativeReuse"] is False
    assert "reuseApproval" not in result["sources"]["sample"]["pages"][1]
    assert result["sources"]["unknown"]["pageCount"] is None
