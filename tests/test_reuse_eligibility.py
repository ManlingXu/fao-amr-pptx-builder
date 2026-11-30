import csv
import hashlib
import json
from pathlib import Path

from pptx import Presentation

from presentation_search.reuse_eligibility import assess_reuse, assess_rights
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
    result = build(catalog,verified,fetched,index,tmp_path,pack)
    assert result["totals"]["knownCataloguePages"] == 3
    assert result["totals"]["unknownPageCountDocuments"] == 1
    assert result["totals"]["nativeEligiblePages"] == 2
    assert result["totals"]["historicalLocatorsMissingVerifiedBytes"] == 1
    assert result["sources"]["sample"]["pages"][0]["machineIndexed"] is False
    assert result["sources"]["sample"]["pages"][0]["nativeReuse"] is True
    assert result["sources"]["absent"]["fetchIssue"]["reason"] == "unavailable"
    assert result["sources"]["unknown"]["pageCount"] is None
