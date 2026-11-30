import io
from zipfile import ZipFile

from PIL import Image
from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE
from pptx.enum.shapes import MSO_SHAPE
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
    report = apply_template(source, template, output, slide_roles={1:'cover', 2:'visual', 3:'content'}, presentation_title='AMR 会议 اجتماع')
    result = Presentation(output)
    cover = result.slides[0]
    assert len(result.slides) == 3 and cover.shapes.title.text == 'AMR 会议 اجتماع'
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
