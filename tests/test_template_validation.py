import hashlib

from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE
from pptx.util import Inches, Pt
import pytest

from presentation_search.assembly import A
from presentation_search.layout_validation import validate_layout
from presentation_search.native_slides import fit_canvas
from presentation_search.templating import apply_template
from scripts.verify_native_export import compare
from test_assembly import source_deck


@pytest.fixture
def adapted(tmp_path):
    source, target, out = (tmp_path / name for name in ("science.pptx", "design.pptx", "out.pptx"))
    source_deck(source, "Programme surveillance")
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    design = Presentation()
    design.slide_width = Inches(13)
    design.save(target)
    size = (design.slide_width,design.slide_height)
    assembled = fit_canvas(source, tmp_path/"fitted.pptx", size)
    record = {"kind":"source_slide", "title":"Programme surveillance", "outputSlide":2, "original_page":2,
              "role":"content", "source_id":"science", "source_sha256":digest, "page_id":"science:p2",
              "deckTitle":"Annual report", "sourcePage":"https://example.org/report",
              "canvas_fit":{"original_emu":[Inches(10), Inches(7.5)]}}
    cover = {"kind":"cover", "role":"cover", "title":"Annual report", "outputSlide":1}
    report = apply_template(assembled,target,out,slide_roles={1:"cover",2:"visual"}, source_pages={2:record},
                            presentation_title=cover["title"])
    cover["template_decision"], record["template_decision"] = report["template"]["slideDesigns"]
    deck = Presentation(out)
    notes = deck.slides[1].notes_slide.notes_text_frame
    for item in (digest, record["page_id"]):
        notes.add_paragraph().text = item
    credit = notes.add_paragraph().add_run()
    credit.text = "Publisher"
    credit.hyperlink.address = record["sourcePage"]
    deck.save(out)
    return out, target, source, [cover,record]


def test_real_template_and_source_are_required_for_independent_validation(adapted):
    out, target, source, records = adapted
    report = compare(source.parent, out, records, template=target)
    assert report["passed"], report
    assert report["output_canvas"] == [Inches(13), Inches(7.5)]
    assert report["slides"][0]["checked"]["workbook"] == 1
    assert report["covers"][0]["passed"]
    with pytest.raises(ValueError, match="original target template"):
        compare(source.parent, out, records)


def test_detects_mislabeled_slide_and_changes_even_with_updated_receipt(adapted):
    out, target, source, records = adapted
    deck = Presentation(out)
    slide = deck.slides[1]
    chart = next(s for s in slide.shapes if s.has_chart)
    chart.width = chart.width//2
    chart.left = 0
    slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, chart.left+100, chart.top+100, chart.width//2, chart.height//2)
    # Forge accurate bounds and the wider region: independent checks still see distortion,
    # overlap and use of space outside the actual template's content placeholders.
    decision = records[1]["template_decision"]
    entry = next(s for s in decision["objects"] if s["shapeId"] == chart.shape_id)
    entry["boundsEmu"] = [chart.left,chart.top,chart.width,chart.height]
    decision["contentRegionEmu"] = [0,0,deck.slide_width,deck.slide_height]
    records[0]["template_decision"]["role"] = "content"
    deck.slide_width += Inches(.25)
    slide.shapes.title.text_frame.paragraphs[0].runs[0].font.size = Pt(4)
    deck.save(out)
    qa = validate_layout(out, native_sources={2:(source,2)}, template_path=target, records=records)
    codes = {i["code"] for s in qa["slides"] for i in s["templateValidation"]["errors"]}
    assert {"incorrect_template_dimensions", "incorrect_slide_role", "distorted_native_visual",
            "template_decoration_overlap", "unreadable_scaled_text", "content_region_outside_template_placeholders"} <= codes
    assert not compare(source.parent, out, records, template=target)["passed"]


def test_silent_fallback_or_removed_evidence_fails(adapted):
    out, target, source, records = adapted
    deck = Presentation(out)
    page = deck.slides[1]
    chart = next(s for s in page.shapes if s.has_chart)
    chart._element.getparent().remove(chart._element)
    decision = records[1]["template_decision"]
    entry = next(s for s in decision["objects"] if s["shapeId"] == chart.shape_id)
    entry.clear()
    entry.update(shapeId=chart.shape_id,role="ornament",omitted=True)
    deck.save(out)
    result = compare(source.parent, out, records, template=target)["slides"][0]
    assert "chart" in result["missing_kinds"] and not result["passed"]
    assert "missing_source_shape" in {i["code"] for i in result["template_validation"]["errors"]}
    decision.update(status="source-preserved", reason=" ")
    fallback = compare(source.parent, out, records, template=target)["slides"][0]
    assert {"unexplained_template_fallback", "incorrect_source_fallback_geometry"} <= {
        i["code"] for i in fallback["template_validation"]["errors"]}


def test_excess_whitespace_and_changed_theme_colors_detected_without_chart_xml_change(adapted):
    out, target, source, records = adapted
    deck = Presentation(out)
    slide = deck.slides[1]
    decision = records[1]["template_decision"]
    x,y,w,h = decision["contentRegionEmu"]
    for entry in decision["objects"]:
        if entry["role"] != "content":
            continue
        shape = next(s for s in slide.shapes if s.shape_id == entry["shapeId"])
        shape.left = x+w//4+(shape.left-x)//2
        shape.top = y+h//4+(shape.top-y)//2
        shape.width //= 2
        shape.height //= 2
        entry["boundsEmu"] = [shape.left,shape.top,shape.width,shape.height]
    chart = next(s.chart for s in slide.shapes if s.has_chart)
    override = next(r.target_part for r in chart.part.rels.values() if r.reltype.endswith("/themeOverride"))
    from lxml import etree as ET
    tree = ET.fromstring(override.blob)
    tree.find(A+"clrScheme/"+A+"accent1")[0].set("val","80FF00")
    override._blob = ET.tostring(tree)
    deck.save(out)
    result = compare(source.parent, out, records, template=target)["slides"][0]
    assert not result["missing_kinds"]
    assert {"excessive_unused_space", "changed_scientific_chart_colors"} <= {
        i["code"] for i in result["template_validation"]["errors"]}
