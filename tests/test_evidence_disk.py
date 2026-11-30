import json
from pathlib import Path

import pytest

from presentation_search.evidence_disk import build_search_db, open_evidence_index
from presentation_search.evidence_search import EvidenceIndex
from presentation_search.slide_curation import curate_slides


def records():
    return [
        {"page_id": f"page-{n}", "source_id": sid, "source_sha256": char*64,"page_number": n,
         "section_id": sid, "title": title, "kind": "pptx", "issued":"2024","language":"en",
         "objects":[{"object_id":f"p{n}:o1","kind":"text","text":body}]}
        for n,sid,char,title,body in [
            (2,"council","a","District reporting","Voluntary annual poultry monitoring by six councils."),
            (3,"office","b","Planning workshop","A steering committee reviewed municipal accounts.")]]


def test_disk_search_deck_lookup_scope_and_neighbor_locations(tmp_path):
    ps=records()
    manifest=tmp_path/"pages.json"
    manifest.write_text(json.dumps({"pages":ps,"schema_version":1}), encoding="utf8")
    target=tmp_path/"search.sqlite"
    build_search_db(manifest,target,{"council":{"sha256":"a"*64,"title":"Annual returns","publisher":"North Office"}})
    idx=open_evidence_index(target)
    assert idx.get_page("page-2")==EvidenceIndex(ps).get_page("page-2")
    assert {r["page_id"] for r in idx.locations()}=={"page-2","page-3"}
    hit,=idx.search("家禽监测")["results"]
    assert hit["matched_objects"][0]["object_id"]=="p2:o1"
    assert idx.search("poultry",source_id="office")["results"]==[]
    assert idx.search("poultry",eligible_page_ids=set())["results"]==[]
    assert idx.search("poultry",min_year=2025)["results"]==[]
    assert idx.search_decks("North Office")[0]["source_id"]=="council"
    assert idx.search_decks("committee")[0]["source_id"]=="office"
    assert idx.search_decks("Australian municipal committee")==[]
    assert curate_slides(idx,"poultry monitoring",limit=1)["slides"][0]["page_id"]=="page-2"
    assert open_evidence_index(manifest) is open_evidence_index(manifest)


def test_failed_build_keeps_previous_database_and_replacement_invalidates_snapshot(tmp_path):
    source=tmp_path/"pages.json"
    target=tmp_path/"approved.sqlite"
    def save(pages):
        source.write_text(json.dumps({"schema_version":1,"pages":pages}),encoding="utf-8")
    save(records());build_search_db(source,target)
    old=open_evidence_index(target)
    save([records()[0],records()[0]])
    with pytest.raises(ValueError):
        build_search_db(source,target)
    assert old.get_page("page-2")["page_number"]==2
    save([]);build_search_db(source,target)
    with pytest.raises(ValueError):
        old.get_page("page-2")
    assert list(open_evidence_index(target).locations())==[]
