import csv
import hashlib
import os
from pathlib import Path
from types import SimpleNamespace

import pytest
from lxml import etree as ET

from presentation_search.assembly import A, P, R
from presentation_search.publisher_rights import EDITION_TERMS
from presentation_search.reuse_eligibility import assess_rights, native_page_rights_flags


ROOT = Path(__file__).resolve().parents[1]
CATALOG = {r["id"]:r for r in csv.DictReader(
    (ROOT/"examples/public_corpus/amr/catalog.csv").read_text(encoding="utf-8-sig").splitlines())}


def classify(row, n, approval=None, flags=()):
    return assess_rights(row, original_page=n, approval=approval, page_record={
        "source_id":row["id"], "source_sha256":row["sha256"], "kind":"pptx",
        "page_number":n, "rights_flags":list(flags)})


def test_real_catalog_bindings_and_publisher_exclusions():
    for (sid, digest), terms in EDITION_TERMS.items():
        row = CATALOG[sid]
        assert row["sha256"] == digest and int(row["slide_count"]) == terms.page_count
        assert classify(row,1)["publisherReview"]["evidence"]
    row = CATALOG["ec-amr-teaching-materials"]
    for n in (*range(2, 17), 18, 19):
        assert classify(row,n)["reasonCodes"] == ["commission-corporate-logo"], n
    assert not any(classify(row,n)["permitted"] for n in range(1, 22))
    assert classify(row,17)["reasonCodes"] == ["identifiable-private-person"]
    assert not classify(row,22)["permitted"]
    assert not classify({**row,"sha256":"a"*64},4)["permitted"]
    assert not classify({**row,"license":"New terms. All rights reserved."},4)["permitted"]
    assert not classify(row,4,flags=["page-rights-notice"])["permitted"]


def test_scoped_operator_denial_and_purpose_limited_editions():
    row = CATALOG["amr-cgiar-strategy-on-antimicrobial-resistance-ilri-s-position-o-608d9d72"]
    deny = {"scope":"whole-slide","decision":"deny","source_id":row["id"],"source_sha256":row["sha256"],
            "pages":[4],"reference":"Fixture audit","reviewer":"Fixture reviewer"}
    assert classify(row,4)["permitted"]
    assert classify(row,4,deny)["rightsStatus"] == "denied-whole-slide"
    assert not classify(row,4,deny)["permitted"]
    for (sid,_), terms in EDITION_TERMS.items():
        if terms.status == "purpose-limited":
            result = classify(CATALOG[sid],2)
            assert not result["permitted"]
            assert result["publisherReview"]["scope"] != "whole-slide-except-separate-rights"


def test_native_screen_reaches_chart_annotations_and_skips_unselected_layouts():
    drawing = ET.Element("{urn:chartDrawing}userShapes")
    body = ET.SubElement(drawing,"{urn:chartDrawing}txBody")
    para = ET.SubElement(body,A+"p")
    ET.SubElement(para,A+"t").text = "Figure reproduced with permission"
    tags = ET.Element(P+"tagLst")
    ET.SubElement(tags,P+"tag",name="Image credit",val="Courtesy of example outside agency")
    ink = ET.Element("{http://www.w3.org/2003/InkML}ink")
    ET.SubElement(ink,"{http://www.w3.org/2003/InkML}annotation").text = "Used with permission"
    parts={"slide":ET.Element(P+"sld"),"layout":ET.Element(P+"sldLayout"),"chart":ET.Element("{urn:chart}chart"),
           "master":ET.Element(P+"sldMaster"),"drawing":drawing,"tags":tags,"ink":ink}
    rels={"slide":{"l":(R+"/slideLayout","layout",False),"c":(R+"/chart","chart",False),"i":(R+"/customXml","ink",False)},
          "layout":{"m":(R+"/slideMaster","master",False)},"master":{"other":(R+"/slideLayout","other-layout",False)},
          "chart":{"d":(R+"/chartUserShapes","drawing",False),"t":(R+"/tags","tags",False)}}
    s = SimpleNamespace(slides=["slide"],zip=SimpleNamespace(read=lambda name:ET.tostring(parts[name])),
                        rels=lambda part:rels.get(part,{}))
    cache={}
    assert native_page_rights_flags(s,1,cache) == ["page-rights-notice"]
    assert cache["ink"] == cache["drawing"] == cache["tags"] == {"page-rights-notice"}
    assert "other-layout" not in cache


def test_local_source_displays_edition_wide_cc_by_on_selected_closing_layouts():
    root = os.getenv("AMR_TEST_PUBLISHER_ORIGINALS")
    if not root:
        pytest.skip("Set AMR_TEST_PUBLISHER_ORIGINALS to the directory of verified originals.")
    from zipfile import ZipFile
    from presentation_search.assembly import _Source, _parse
    from scripts.find_publisher_licence_notices import discover
    for suffix in ("3f814048","608d9d72"):
        row = next(r for r in CATALOG.values() if r["id"].endswith(suffix))
        path = Path(root)/(row["id"]+".pptx")
        with path.open("rb") as stream:
            assert hashlib.file_digest(stream,"sha256").hexdigest() == row["sha256"]
        with ZipFile(path) as archive:
            source = _Source(archive)
            target = next(part for kind,part,ext in source.rels(source.slides[-1]).values() if kind == R+"/slideLayout" and not ext)
            text = " ".join(n.text or "" for n in _parse(archive.read(target)).iter(A+"t"))
            assert "This presentation is licensed for use under" in text
            assert "Creative Commons Attribution 4.0 International Licence" in text
            hints = discover(path,row)
            assert any(h["part"] == target and h["pages"] == [len(source.slides)] for h in hints)


def test_plain_language_material_permission_is_a_review_candidate():
    from scripts.find_publisher_licence_notices import TERMS
    for text in ("Reproduction is authorised, provided source is acknowledged.",
                 "This illustration may be copied.", "Das Material kann frei genutzt werden."):
        assert TERMS.search(text)
