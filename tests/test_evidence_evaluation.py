"""A small, independently authored reference and deliberate provenance errors."""
import hashlib
import json
from io import BytesIO

from PIL import Image
from pptx import Presentation
from pptx.util import Inches
from pptx.chart.data import CategoryChartData
from pptx.enum.chart import XL_CHART_TYPE

from scripts.evaluate_evidence_pilot import audit_originals, benchmark


def page(number, title):
    return {"page_id": f"test:p{number}", "source_sha256": "a" * 64, "source_id": "sample",
            "page_number": number, "title": title, "objects": [], "kind": "pptx",
            "part": f"ppt/slides/slide{number}.xml"}


def question(name, kind, gold, *, text="census", year="", lang="en"):
    return {"case": name, "kind": kind, "partition": "checks", "language": lang, "prompt": text,
            "accepted_source_pages": json.dumps(gold), "min_year": year, "missing_concept": ""}


def test_metrics_use_eligible_gold_and_separate_negative_partial_and_year_cases():
    records = [page(1, "census"), page(2, "census"), page(3, "calendar")]
    records[0]["issued"] = "2020-02-01"
    records[1]["issued"] = 2025
    rows = [
        question("ranked", "positive", {"sample": [1, 2], "outside": [3]}),
        question("some", "partial", {"sample": [1]}),
        question("absent", "positive", {"outside": [8]}, lang="es"),
        question("future", "negative", {}, year="2099"),
        question("noise", "negative", {}, text="xylophone"),
        question("dated", "positive", {"sample": [1, 2]}, year="2023"),
    ]
    result = benchmark(records, rows)
    for metrics in result["overall"].values():
        assert metrics["positive"]["cases"] == 2 and metrics["partial"]["cases"] == 1
        assert metrics["positive"]["recall@1"] == 0.75
        assert metrics["positive"]["recall@5"] == metrics["positive"]["MRR@5"] == 1
        assert metrics["negative"] == {"cases": 2, "empty_results": 2, "empty_result_rate": 1.0}
    assert result["excluded"] == {"no_gold_in_pilot": 1}
    assert "en" in result["by_language"]
    assert len(result["cases"]) == len(rows)
    assert result["cases"][0]["gold_in_pilot"] == [["sample", 1], ["sample", 2]]
    assert result["cases"][-1]["gold_in_pilot"] == [["sample", 2]]
    assert result["cases"][-1]["gold_below_or_unknown_year"] == 1


def test_reads_original_objects_and_detects_wrong_chart_values_notes_images_and_extras(tmp_path):
    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[5])
    slide.shapes.title.text = "Synthetic census"
    body = slide.shapes.add_textbox(0, 0, Inches(1), Inches(1))
    body.text = "private test phrase"
    slide.notes_slide.notes_text_frame.text = "Author note"
    table = slide.shapes.add_table(1, 1, 0, 0, Inches(1), Inches(1))
    table.table.cell(0, 0).text = "North"
    data = CategoryChartData()
    data.categories = ["North"]
    data.add_series("Farms", [8])
    chart = slide.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, 0, 0, Inches(2), Inches(2), data)
    png = BytesIO()
    Image.new("RGB", (2, 1), "red").save(png, "PNG")
    img = slide.shapes.add_picture(BytesIO(png.getvalue()), 0, 0)
    path = tmp_path / "sample.pptx"
    prs.save(path)
    record = page(1, "Synthetic census")
    record["source_sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    def obj(kind, shape, text="", **kwargs):
        return dict(kind=kind, shape_id=str(shape.shape_id), text=text, **kwargs)
    record["objects"] = [
        obj("text", slide.shapes.title, "Synthetic census", part=record["part"]),
        obj("text", body, "private test phrase", part=record["part"]),
        obj("notes", slide.notes_slide.notes_placeholder, "Author note", part="ppt/notesSlides/notesSlide1.xml"),
        obj("table", table, table={"rows": [["North"]]}, part=record["part"]),
        obj("chart", chart, chart={"title": "", "series": [{"name": "Farms", "points": [
            {"index": 0, "category": "North", "value": "8"}]}]}, part="ppt/charts/chart1.xml"),
        obj("image", img, asset_sha256=hashlib.sha256(png.getvalue()).hexdigest(), part="ppt/media/image1.png"),
    ]
    report = audit_originals([record], tmp_path)
    assert report["totals"]["passed"] >= 9
    assert all(report["totals"][key] == 0 for key in ["failed", "missing", "extra", "skipped"])
    record["objects"][4]["chart"]["series"][0]["points"][0]["value"] = "9"
    record["objects"][5]["asset_sha256"] = "1" * 64
    record["objects"].pop(2)
    record["objects"].append(dict(kind="text", shape_id="5000", text="unbound"))
    report = audit_originals([record], tmp_path)
    assert report["totals"]["failed"] == 2
    assert report["totals"]["missing"] == report["totals"]["extra"] == 1
    assert "private test phrase" not in json.dumps(report)
