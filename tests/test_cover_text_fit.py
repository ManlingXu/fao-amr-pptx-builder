import pytest
from pptx import Presentation
from pptx.enum.shapes import PP_PLACEHOLDER
from pptx.enum.text import MSO_ANCHOR
from pptx.util import Inches

from presentation_search.native_slides import _cover
from presentation_search.templating import apply_template
from test_presentation_tools import reference_design


TITLES = [
    ("en", "five slides on ethical access to antimicrobials for national public health leaders, affordability and responsible stewardship."),
    ("ar", "حوكمة استخدام المضادات الحيوية في الماشية وتنسيق جمع البيانات والتوعية البيطرية في نهج الصحة الواحدة UK-VARSS 2022"),
    ("zh", "英国 UK-VARSS 2022 畜牧业兽用抗菌药物销售和使用监测简报：公平获得抗菌药物、可负担性与负责任使用"),
]


@pytest.mark.parametrize("language,title", TITLES)
def test_long_cover_title_and_audience_fit_in_separate_native_boxes(tmp_path, language, title):
    original, template, styled = [tmp_path/(s+".pptx") for s in ("original","template","styled")]
    size = (Inches(13+1/3), Inches(7.5))
    _cover(original, title, "National public health leadership", language, size)
    cover = Presentation(original).slides[0]
    assert cover.shapes.title.text_frame.vertical_anchor == MSO_ANCHOR.BOTTOM
    assert str(cover.placeholders[1].text_frame.paragraphs[0].runs[0].font.color.rgb) == "45585B"
    assert not cover.slide_layout.placeholders.get(idx=1)._element.xpath("./p:txBody/a:lstStyle//a:tint")
    reference_design(template)
    from presentation_search.native_slides import fit_canvas
    wide = fit_canvas(template, tmp_path/"wide.pptx", size)
    apply_template(original, wide, styled, slide_roles={1:"cover"}, presentation_title=title)
    for path in (original, styled):
        slide = Presentation(path).slides[0]
        heading = slide.shapes.title
        caption = next(s for s in slide.placeholders if s.placeholder_format.type == PP_PLACEHOLDER.SUBTITLE)
        assert heading.text == title and caption.text == "National public health leadership"
        assert heading.text_frame.word_wrap and caption.text_frame.word_wrap
        assert 0 <= heading.top < heading.top+heading.height <= caption.top-Inches(.08)
        assert caption.top+caption.height <= size[1] and heading.left+heading.width <= size[0]
        assert heading.text_frame.paragraphs[0].runs[0].font.size.pt >= 18
        assert caption.text_frame.paragraphs[0].runs[0].font.size.pt >= 14
        if language == "ar":
            assert heading.text_frame.paragraphs[0]._p.pPr.get("rtl") == "1"
    assert any(s.name == "Brand footer band" for s in Presentation(styled).slides[0].shapes)
