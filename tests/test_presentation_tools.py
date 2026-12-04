import json
from copy import deepcopy

import pytest
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE
from pptx.oxml.xmlchemy import OxmlElement
from pptx.oxml.ns import qn
from pptx.util import Inches

from presentation_search.studio_service import StudioService
from presentation_search.studio_export import _has_publisher_link
from presentation_search.templating import apply_template, inspect_template
from test_studio_evidence import library


@pytest.mark.parametrize("request_text,design", [
    ("Apply the NSA template.", "nsa"), ("Switch back to the original design", "original"),
    ("Use my uploaded template", "custom"), ("换成 NSA 模板。", "nsa"), ("切换到原始设计", "original"),
    ("请使用我刚上传的模板", "custom"), ("طبّق قالب NSA", "nsa"),
    ("استخدم التصميم الأصلي", "original"), ("استخدم القالب الذي رفعته", "custom"),
    ("Explain the NSA template", None), ("Use the NSA template and add two charts", None),
    ("概述 NSA 模板中的抗菌素耐药性数据", None), ("لا تستخدم قالب NSA", None),
])
def test_standalone_template_intent(request_text, design):
    from presentation_search.presentation_tools import parse_template_request
    assert parse_template_request(request_text) == design


@pytest.mark.parametrize("message,expected", [
    ("Keep the same original pages and their order. Apply the NSA template.", "nsa"),
    ("Keep the existing content and use my custom template", "custom"),
    ("保留原有内容和顺序，应用 NSA 模板。", "nsa"),
    ("احتفظ بالشرائح الأصلية وترتيبها، استخدم قالب NSA", "nsa"),
    ("Replace slide three. Apply the NSA template.", None),
    ("Keep the existing content and add two charts. Apply the NSA template.", None),
])
def test_template_switch_with_preservation_instruction(message, expected):
    from presentation_search.presentation_tools import parse_template_request
    assert parse_template_request(message) == expected


def reference_design(path):
    template = Presentation()
    for label in ("Presentation title", "Section divider", "Thank you"):
        page = template.slides.add_slide(template.slide_layouts[6])
        title = page.shapes.add_textbox(Inches(1), Inches(1), Inches(8), Inches(1))
        title.name, title.text = "Event title", label
        band = page.shapes.add_shape(MSO_SHAPE.RECTANGLE, 0, Inches(7), Inches(10), Inches(.3))
        band.name = "Brand footer band"
        page.shapes.add_textbox(0, Inches(4), Inches(2), Inches(1)).text = "SAMPLE ONLY"
    template.save(path)


def test_template_evidence_and_scientific_divider_fallback(tmp_path):
    cfg, pages, _ = library(tmp_path)
    original = cfg["originals_dir"] / (pages[0]["source_id"]+".pptx")
    deck = Presentation(original)
    for label in ("Results", "Summary"):
        deck.slides.add_slide(deck.slide_layouts[5]).shapes.title.text = label
    deck.save(original)
    template, styled = tmp_path/"template.pptx", tmp_path/"styled.pptx"
    reference_design(template)
    info = inspect_template(template)
    roles = info["profile"]["roles"]
    assert roles["divider"]["designSource"] == "example-slide" and roles["divider"]["exampleSlide"] == 2
    assert roles["content"]["designSource"] == "master-layout"
    assert roles["closing"]["exampleSlide"] == 3
    assert info["themes"][0]["majorLatin"] and info["themes"][0]["palette"]["accent1"]
    result = apply_template(original, template, styled, slide_roles={
        1:"divider", 2:"closing", 3:"content", 4:"divider", 5:"closing"})
    decisions = result["template"]["slideDesigns"]
    assert decisions[0]["status"] == decisions[1]["status"] == "source-preserved"
    assert [d["exampleSlide"] for d in decisions[3:]] == [2,3]
    output = Presentation(styled)
    assert next(sh.image.blob for sh in output.slides[0].shapes if hasattr(sh, "image"))
    assert next(sh.table for sh in output.slides[1].shapes if sh.has_table).cell(1,1).text == "17"
    assert [s.shapes.title.text for s in list(output.slides)[3:]] == ["Results","Summary"]
    assert "SAMPLE ONLY" not in [s.text for p in output.slides for s in p.shapes if s.has_text_frame]


def test_five_session_tools_use_real_export_preview_and_source_validation(tmp_path, monkeypatch):
    from presentation_search.presentation_tools import PRESENTATION_TOOLS, execute_presentation_tool
    cfg, pages, _ = library(tmp_path)
    catalogue = json.loads(cfg["evidence_catalogue"].read_text(encoding="utf-8"))
    for item in catalogue:
        item.update(license="CC BY 4.0", author="Fixture author")
    cfg["evidence_catalogue"].write_text(json.dumps(catalogue), encoding="utf-8")
    svc = StudioService(tmp_path, tmp_path/"session", **cfg)
    state = svc.new_session()
    refs = [{k: p[k] for k in ("source_id","source_sha256","page_number")} for p in pages[:2]]
    svc.turn(state, "Surveillance briefing", selection=refs)
    svc.output_dir.mkdir(exist_ok=True)
    upload = svc.output_dir/"template.pptx"
    reference_design(upload)
    state.settings.update(template="custom", model="openai")
    original_order = deepcopy(state.selected)
    for member in ("interpret", "adapt"):
        monkeypatch.setattr("presentation_search.studio_model."+member,
                            lambda *a, **k: pytest.fail("unexpected model call"), raising=False)
    def run(name, args=None, **extra):
        return execute_presentation_tool(svc, state, name, args if args is not None else {},
                                         template_path=upload, **extra)
    names = {t["name"] for t in PRESENTATION_TOOLS}
    assert names == {"AnalyzeTemplate","ApplyTemplate","PreviewPresentation","ValidatePresentation","GeneratePresentation"}
    for name in names - {"AnalyzeTemplate"}:
        with pytest.raises(ValueError, match="intent"):
            run(name)
    with pytest.raises(ValueError):
        run("AnalyzeTemplate", {"path":"../other/template.pptx"})
    model_info = run("AnalyzeTemplate")
    assert model_info["selection"] == "custom" and model_info["profile"]["roles"]["closing"]["exampleSlide"] == 3
    assert not state.versions
    preview = run("PreviewPresentation", authorized_action="PreviewPresentation")
    assert preview["artifact"] == "preview/brief.pptx" and preview["slideCount"] == 3 and not state.versions
    preview_deck = Presentation(svc.output_dir / preview["artifact"])
    assert any(s.name == "Brand footer band" for s in preview_deck.slides[0].shapes)
    for row, slide in zip(original_order, list(preview_deck.slides)[1:], strict=True):
        assert row["slide_id"] in slide.notes_slide.notes_text_frame.text
        assert row["source_hash"] in slide.notes_slide.notes_text_frame.text
        assert _has_publisher_link(slide.notes_slide, row["source_url"])
    with pytest.raises(ValueError, match="version"):
        run("ValidatePresentation", authorized_action="ValidatePresentation")
    generated = run("GeneratePresentation", authorized_action="GeneratePresentation")
    styled = run("ApplyTemplate", authorized_action="ApplyTemplate")
    assert generated["versionId"] == styled["versionId"] and len(state.versions) == 1
    # Native notes may carry a slide-show action before their added publisher credit.
    deckpath = svc.output_dir/generated["versionId"]/"brief.pptx"
    deck = Presentation(deckpath)
    notes = deck.slides[1].notes_slide
    credit_run = notes._element.xpath(".//a:r[a:rPr/a:hlinkClick]")[0]
    action_run = notes.notes_text_frame.paragraphs[0].add_run()
    action_run.text = "Next slide"
    original_action = OxmlElement("a:hlinkClick")
    original_action.set(qn("r:id"), "")
    original_action.set("action", "ppaction://hlinkshowjump?jump=nextslide")
    action_run._r.get_or_add_rPr().append(original_action)
    credit_run.addprevious(action_run._r)
    deck.save(deckpath)
    validated = run("ValidatePresentation", authorized_action="ValidatePresentation")
    assert validated["verifiedSourceSlides"] == 2
    assert validated["layout"] == state.versions[-1]["qa_summary"]
    assert validated["layout"]["publisherIssues"] + validated["layout"]["exportIssues"] == validated["layout"]["issues"]
    assert state.selected == original_order
    design_bytes = upload.read_bytes()
    upload.write_bytes(design_bytes + b"changed edition")
    with pytest.raises(ValueError, match="current"):
        run("ValidatePresentation", authorized_action="ValidatePresentation")
    upload.write_bytes(design_bytes)
    other = StudioService(tmp_path, tmp_path/"other", **cfg)
    with pytest.raises(ValueError):
        execute_presentation_tool(other, state, "AnalyzeTemplate", {}, template_path=upload)
    # Alter an exported evidence table while leaving its persisted QA file unchanged.
    deck = Presentation(deckpath)
    next(s.table for s in deck.slides[2].shapes if s.has_table).cell(1,1).text = "99"
    deck.save(deckpath)
    with pytest.raises(ValueError, match="payload"):
        run("ValidatePresentation", authorized_action="ValidatePresentation")
