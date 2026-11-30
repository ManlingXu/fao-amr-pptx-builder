import json

import pytest

from presentation_search.evidence_search import EvidenceIndex


def test_spanish_function_words_do_not_retrieve_an_unrelated_slide():
    record = page()
    record["objects"] = [obj(record, 1, "text", "Una encuesta: cómo informar al consejo sobre ganadería.")]
    index = EvidenceIndex([record])
    assert index.search("¿Cómo calcular el desplazamiento al rojo de una galaxia distante?")["results"] == []
    assert index.search("encuesta sobre ganadería")["results"][0]["page_id"] == record["page_id"]


def page(number=1, source="sample", kind="pptx"):
    return {
        "page_id": f"ev1-{'a' * 64}:p{number}",
        "source_id": source,
        "source_sha256": "b" * 64,
        "document_id": "ev1-" + "a" * 64,
        "section_id": "ev1-" + "a" * 64 + ":s1",
        "section_title": "Dairy",
        "page_number": number,
        "title": "Résumé du programme",
        "source_uri": "https://example.org/report",
        "language": "fr",
        "kind": kind,
        "local_path": "C:/private/report",
        "objects": [],
    }


def obj(record, number, kind, text, **extra):
    return {"object_id": f'{record["page_id"]}:o{number}', "kind": kind, "text": text, **extra}


def test_search_attributes_exact_passage_from_long_chart_without_unrelated_notes():
    record = page()
    chart_text = "x " * 1000 + "Coût annuel, 2024\nTotal: 58 EUR"
    chart = obj(record, 1, "chart", chart_text, part="ppt/charts/chart2.xml",
                chart={"series": [{"name": "Costs", "values": [58]}]})
    notes = obj(record, 2, "notes", "A separate paragraph", local_path="C:/private/note")
    record["objects"] = [chart, notes]
    idx = EvidenceIndex([record])
    reply = idx.search("cout annuel")
    assert reply["strategy"] == "lexical-concept-v1"
    hit, = reply["results"]
    assert hit["source_sha256"] == record["source_sha256"]
    assert hit["page_number"] == 1
    match, = hit["matched_objects"]
    assert match["object_id"] == chart["object_id"]
    assert match["text"] == chart_text[match["start"]:match["end"]]
    assert "Coût annuel" in match["text"]
    assert match["part"] == "ppt/charts/chart2.xml"
    detail = idx.get_page(hit["page_id"])
    assert detail["objects"][0]["chart"] == chart["chart"]
    assert detail["source_uri"] == record["source_uri"]
    assert "C:/private" not in json.dumps(detail)


def test_non_latin_query_finds_inside_unsegmented_text_and_applies_object_filter():
    target = page()
    target["objects"] = [obj(target, 1, "notes", "讨论年度监测结果与下一步计划"),
                         obj(target, 2, "image", "", asset_sha256="c" * 64)]
    other = page(2, "other", "pdf")
    other["objects"] = [obj(other, 1, "text", "年度监测结果")]
    idx = EvidenceIndex([other, target])
    hit, = idx.search("监测结果", source_id="sample", kind="pptx", object_kind="notes")["results"]
    assert hit["matched_objects"][0]["object_id"] == target["objects"][0]["object_id"]
    assert idx.search("监测结果", kind="pptx", object_kind="image")["results"] == []
    assert idx.search("国际协调", source_id="sample")["results"] == []
    image = idx.get_page(target["page_id"])["objects"][1]
    assert image["asset_sha256"] == "c" * 64


def test_retrieval_explains_metadata_only_matches_and_stable_ties():
    records = [page(n) for n in (4, 10, 2)]
    a, b = EvidenceIndex(records), EvidenceIndex(reversed(records))
    reply = a.search("dairy", limit=2)
    assert reply == b.search("dairy", limit=2)
    assert [hit["page_number"] for hit in reply["results"]] == [2, 4]
    assert all(hit["matched_fields"] == ["section_title"] for hit in reply["results"])
    assert all(hit["matched_objects"] == [] for hit in reply["results"])
    assert not a.search("unfindable")["results"]
    with pytest.raises(KeyError):
        a.get_page("missing")


def test_language_filter_and_revisioned_manifest(tmp_path):
    record = page()
    manifest = tmp_path / "evidence.json"
    manifest.write_text(json.dumps({"schema_version": 1, "pages": [record]}), encoding="utf-8")
    idx = EvidenceIndex.from_manifest(manifest)
    assert idx.search("resume", language="FR")["results"][0]["page_id"] == record["page_id"]
    assert idx.search("resume", language="es")["results"] == []
    manifest.write_text('{"schema_version":2,"pages":[]}', encoding="utf-8")
    with pytest.raises(ValueError):
        EvidenceIndex.from_manifest(manifest)


def test_controlled_multilingual_retrieval_keeps_the_original_passage_and_discriminates_places():
    newest = {**page(3), "title": "Pilot", "issued": "2025-03", "language": "mul", "source_languages": ["en", "fr"]}
    earlier = {**page(2), "title": "Pilot", "issued": 2023}
    unknown = {**page(1), "title": "Pilot"}
    for record, country in ((newest, "Ghana"), (earlier, "Kenya"), (unknown, "Kenya")):
        text = ("introduction " * 80) + f"Poultry monitoring in {country}."
        record["objects"] = [obj(record, 1, "notes", text)]
    index = EvidenceIndex([earlier, unknown, newest])
    first = index.search("加纳家禽监测")["results"][0]
    assert first["page_id"] == newest["page_id"]
    match, = first["matched_objects"]
    assert "Poultry monitoring in Ghana" in match["text"]
    assert {"poultry", "surveillance", "place:ghana"} <= set(match["matched_concepts"])
    hits = index.search("家禽监测", min_year=2024, language="fr")["results"]
    assert [r["page_number"] for r in hits] == [3]
    assert hits[0]["issued"] == "2025-03"
    assert index.search("which of the pages is about interstellar quasars")["results"] == []
    assert index.search("which of the slides")["results"] == []
    with pytest.raises(ValueError):
        index.search("monitoring", min_year=True)


def test_preserves_original_slide_part_and_accepts_unlabelled_section():
    record = {**page(), "section_title": None, "part": "ppt/slides/slide2.xml"}
    detail = EvidenceIndex([record]).get_page(record["page_id"])
    assert detail["part"] == "ppt/slides/slide2.xml"
    assert detail.get("section_title") is None
    for uri in ("https://user@example.org/report", "https://example.org/report?token=abc"):
        with pytest.raises(ValueError):
            EvidenceIndex([{**record, "source_uri": uri}])


@pytest.mark.parametrize("query,limit", [(" ", 1), ("!?", 1), ("topic", 0), ("topic", 51)])
def test_rejects_invalid_query_and_limits(query, limit):
    with pytest.raises(ValueError):
        EvidenceIndex([]).search(query, limit=limit)


def test_fails_closed_on_ambiguous_evidence_ids_and_unsafe_metadata():
    record = page()
    with pytest.raises(ValueError):
        EvidenceIndex([record, record])
    record["objects"] = [obj(record, 1, "notes", "one"), obj(record, 1, "text", "two")]
    with pytest.raises(ValueError):
        EvidenceIndex([record])


def test_discards_extra_locator_metadata_and_rejects_invalid_object_shapes():
    record = page()
    record["objects"] = [obj(record, 1, "text", "sample", locator={"page_object": 2, "path": "/private/cache"},
                             excerpts=[{"field": "text", "text": "sample", "path": "/private/cache"}])]
    locator = EvidenceIndex([record]).get_page(record["page_id"])["objects"][0]
    assert locator["locator"] == {"page_object": 2}
    assert locator["excerpts"] == [{"field": "text", "text": "sample"}]
    for extra in ({"bounds": "wrong"}, {"bounds": [1, 2, 3, float("nan")]}, {"table": "wrong"},
                  {"locator": []}, {"chart": []}, {"excerpts": [23]}):
        record["objects"] = [obj(record, 1, "text", "test", **extra)]
        with pytest.raises(ValueError):
            EvidenceIndex([record])
    record["objects"] = [obj(record, 1, "image", "photo", part="C:/private/image.png")]
    with pytest.raises(ValueError):
        EvidenceIndex([record])
