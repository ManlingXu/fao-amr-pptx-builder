import io
import hashlib
import os
from pathlib import Path
from zipfile import ZipFile

import pytest
from PIL import Image
from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import PP_ALIGN
from pptx.util import Inches, Pt

from presentation_search.templating import apply_template, inspect_template


def textbox(slide, name, text, x, y, w, h):
    box = slide.shapes.add_textbox(*map(Inches, (x, y, w, h)))
    box.name = name
    box.text = text
    return box


def test_painted_cover_layout_and_safe_whole_slide_fallback(tmp_path):
    template, source, output = (tmp_path / (n + '.pptx') for n in ('design', 'source', 'result'))
    design = Presentation()
    logo = io.BytesIO()
    Image.new('RGB', (24, 12), (12, 100, 160)).save(logo, 'PNG')
    for label in ('Presentation title', 'Standard content', 'Thank you'):
        slide = design.slides.add_slide(design.slide_layouts[6])
        title = textbox(slide, 'Event title', label, 1, 2, 8, 2)
        title.text_frame.paragraphs[0].runs[0].font.size = Pt(41)
        title.text_frame.paragraphs[0].runs[0].font.color.rgb = RGBColor(1, 24, 48)
        slide.shapes.add_picture(io.BytesIO(logo.getvalue()), Inches(.2), Inches(.1), Inches(.8), Inches(.4)).name = 'Institutional logo'
        band = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0), Inches(7.15), Inches(10), Inches(.35))
        band.name = 'Brand footer band'
        if label == 'Standard content':
            textbox(slide, 'Sample detail', 'Discard sample claim', 1, 3, 6, 1)
    design.save(template)
    profile = inspect_template(template)['profile']
    assert profile['roles']['cover']['exampleSlide'] == 1
    assert profile['roles']['content']['exampleSlide'] == 2
    assert profile['roles']['closing']['exampleSlide'] == 3
    deck = Presentation()
    for label in ('Draft header', 'Observed data', 'Simple content'):
        slide = deck.slides.add_slide(deck.slide_layouts[5])
        slide.shapes.title.text = label
        slide.notes_slide.notes_text_frame.text = 'Source citation'
    chart = CategoryChartData()
    chart.categories = ['A']
    chart.add_series('Source series', [7])
    deck.slides[1].shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(1), Inches(2), Inches(4), Inches(3), chart)
    deck.save(source)
    report = apply_template(source, template, output, slide_roles={1:'cover', 2:'visual', 3:'content'}, presentation_title='اجتماع AMR 会议')
    result = Presentation(output)
    cover = result.slides[0]
    assert len(result.slides) == 3 and cover.shapes.title.text == 'اجتماع AMR 会议'
    assert cover.shapes.title.text_frame.paragraphs[0]._p.pPr.get("rtl") == "1"
    assert cover.shapes.title.text_frame.paragraphs[0].alignment == PP_ALIGN.RIGHT
    assert cover.shapes.title.left == Inches(1) and cover.shapes.title.top == Inches(2)
    assert cover.shapes.title.text_frame.paragraphs[0].runs[0].font.size == Pt(41)
    assert any(shape.name == 'Brand footer band' for shape in cover.shapes)
    assert any(shape.name == 'Institutional logo' and shape.image.blob == logo.getvalue() for shape in cover.shapes)
    assert any(shape.name == 'Brand footer band' for shape in result.slides[2].shapes)
    assert next(s.chart for s in result.slides[1].shapes if s.has_chart).series[0].values == (7.0,)
    assert result.slides[1].notes_slide.notes_text_frame.text == 'Source citation'
    assert report['template']['slideDesigns'][1]['status'] == 'source-preserved'
    with ZipFile(output) as archive:
        assert all(b'Discard sample claim' not in archive.read(name) for name in archive.namelist() if name.endswith('.xml'))


def test_layout_role_detection_without_examples(tmp_path):
    design = Presentation()
    path = tmp_path / 'design.pptx'
    design.save(path)
    roles = inspect_template(path)['profile']['roles']
    assert roles['cover']['layout'] == 'Title Slide'
    assert roles['content']['layout'] == 'Title and Content'
    assert roles['alternative']['layout'] in {'Two Content', 'Comparison'}
    assert roles['divider']['layout'] == 'Section Header'
    assert roles['closing']['status'] == 'unavailable'


def test_pinned_nsa_cover_and_source_credit_clearance(tmp_path):
    template = Path(os.getenv("AMR_TEST_NSA_TEMPLATE", "deploy/render/vendor/studio/dist/templates/nsa.pptx"))
    if not template.is_file():
        pytest.skip("Prepare the approved NSA binary or set AMR_TEST_NSA_TEMPLATE.")
    assert hashlib.sha256(template.read_bytes()).hexdigest() == "685e6cfee7f400af831b696724706af20159804275ee5c29f74210a9606048eb"
    roles = inspect_template(template)["profile"]["roles"]
    assert roles["cover"]["layoutPart"] == "ppt/slideLayouts/slideLayout1.xml"
    assert roles["alternative"]["exampleSlide"] == 2 and roles["closing"]["exampleSlide"] == 3
    design, source = Presentation(template), Presentation()
    source.slide_width, source.slide_height = design.slide_width, design.slide_height
    for i in range(3):
        slide = source.slides.add_slide(source.slide_layouts[5])
        slide.shapes.title.text = "Original title"
        if i == 0:
            para = slide.shapes.title.text_frame.paragraphs[0]
            para.alignment = PP_ALIGN.RIGHT
            para._p.pPr.set("rtl","1")
            para.runs[0]._r.get_or_add_rPr().set("lang","ar-SA")
        slide.notes_slide.notes_text_frame.text = "Original notes"
        if i:
            data = CategoryChartData()
            data.categories = ["A"]
            data.add_series("Series", [7])
            slide.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(1), Inches(2), Inches(4), Inches(3), data)
        if i == 2:
            textbox(slide, "Source credit", "Original source credit", .1, 7.15, 9, .25)
    original, output = tmp_path/"source.pptx", tmp_path/"styled.pptx"
    source.save(original)
    report = apply_template(original,template,output,slide_roles={1:"cover",2:"content",3:"visual"},
                            presentation_title="AMR · اجتماع المراقبة")
    deck = Presentation(output)
    assert deck.slides[0].shapes.title.text == "AMR · اجتماع المراقبة"
    para = deck.slides[0].shapes.title.text_frame.paragraphs[0]
    assert para._p.pPr.get("rtl") == "1" and para.alignment == PP_ALIGN.RIGHT
    assert para.runs[0]._r.rPr.get("lang") == "ar-SA"
    assert deck.slides[0].shapes.title.left == design.slides[0].shapes[0].left
    assert deck.slides[0].shapes.title.top == design.slides[0].shapes[0].top
    assert [r["directArtwork"] for r in report["template"]["slideDesigns"]] == [0,1,0]
    for slide in list(deck.slides)[1:]:
        assert slide.notes_slide.notes_text_frame.text == "Original notes"
        assert next(s.chart for s in slide.shapes if s.has_chart).series[0].values == (7.0,)
    assert any(getattr(s,"text","") == "Original source credit" for s in deck.slides[2].shapes)
