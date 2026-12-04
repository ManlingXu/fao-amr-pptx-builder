from pptx import Presentation
from pptx.opc.constants import RELATIONSHIP_TYPE as RT
from pptx.oxml.xmlchemy import OxmlElement
from pptx.oxml.ns import qn

from presentation_search.studio_export import _has_publisher_link


def test_unrelated_original_actions_do_not_authorize_or_hide_the_publisher_link():
    deck = Presentation()
    page = deck.slides.add_slide(deck.slide_layouts[6])
    notes = page.notes_slide
    paragraph = notes.notes_text_frame.paragraphs[0]
    publisher = "https://example.org/publisher"
    external_image = notes.part.relate_to(publisher, RT.IMAGE, is_external=True)
    for rid in ("", "rIdMissing", external_image):
        run = paragraph.add_run()
        run.text = "Original action"
        action = OxmlElement("a:hlinkClick")
        action.set(qn("r:id"), rid)
        run._r.get_or_add_rPr().append(action)
    unrelated = paragraph.add_run()
    unrelated.hyperlink.address = "https://example.org/other"
    assert not _has_publisher_link(notes, publisher)
    credit = paragraph.add_run()
    credit.text = "Publisher"
    credit.hyperlink.address = publisher
    assert _has_publisher_link(notes, publisher)
    assert not _has_publisher_link(page, publisher)
