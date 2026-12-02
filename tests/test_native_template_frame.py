import io
from zipfile import ZipFile, ZIP_DEFLATED

from PIL import Image
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE
from pptx.dml.color import RGBColor
from pptx.util import Inches

from presentation_search.assembly import _Source, MAIN
from presentation_search.native_slides import _background_needs_original_canvas, fit_canvas, inventory, verify_native
from presentation_search.template_frame import framed_canvas
from presentation_search.templating import POTX_MAIN, apply_template, inspect_template
from test_assembly import source_deck


def test_potx_and_ordinary_reference_band_on_complete_chart_page(tmp_path):
    template = tmp_path/"programme.potx"
    design = Presentation()
    logo = io.BytesIO()
    Image.new("RGB",(48,16),(101,21,45)).save(logo,"PNG")
    for label in ("Programme cover","Programme discussion"):
        page = design.slides.add_slide(design.slide_layouts[0 if "cover" in label else 1])
        page.shapes.title.text = label
        picture = page.shapes.add_picture(io.BytesIO(logo.getvalue()), Inches(.2),Inches(.04),width=Inches(.9))
        picture.name = "Programme logo"
        band = page.shapes.add_shape(MSO_SHAPE.RECTANGLE,0,Inches(7.1), Inches(10), Inches(.4))
        band.fill.solid()
        band.fill.fore_color.rgb = RGBColor.from_string("6C1931")
        band.line.fill.background()
    pptx = tmp_path/"reference.pptx"
    design.save(pptx)
    with ZipFile(pptx) as archive, ZipFile(template,"w",compression=ZIP_DEFLATED) as out:
        for name in archive.namelist():
            blob = archive.read(name)
            if name == "[Content_Types].xml":
                blob = blob.replace(MAIN.encode(),POTX_MAIN.encode())
            out.writestr(name,blob)
    source = tmp_path/"source.pptx"
    source_deck(source,"Annual reporting")
    source_size = (design.slide_width,design.slide_height)
    size = framed_canvas(source_size,[source_size])
    fitted = fit_canvas(source,tmp_path/"fitted-source.pptx",size)
    for ref in (pptx,template):
        assert inspect_template(ref)["profile"]["roles"]["content"]["artworkCount"] == 2
        fitted_ref = fit_canvas(ref,tmp_path/("fitted-"+ref.name),size,template=True)
        out = tmp_path/("out-"+ref.suffix[1:]+".pptx")
        record = {"original_page":2,"title":"Annual reporting","deckTitle":"تقرير المراقبة UK-VARSS 2023",
                  "sourcePage":"https://example.org/report","canvas_fit":{"original_emu":source_size}}
        decisions = apply_template(fitted,fitted_ref,out,slide_roles={1:"cover",2:"visual"},
                                   source_pages={2:record}, language="ar")["template"]["slideDesigns"]
        d = decisions[1]
        assert d["status"] == "template-framed" and d["roleFallback"]
        assert d["templateRole"] == "content" and d["exampleSlide"] == 2
        assert d["accentColor"] == "6C1931" and d["directArtwork"] == 2
        page = Presentation(out).slides[1]
        assert verify_native(inventory(source,2),out,2)["embedded_workbooks"] == 1
        header = next(s for s in page.shapes if s.name == "Source edition and original page")
        logo_out = next(s for s in page.shapes if s.name == "Programme logo")
        assert header.left >= logo_out.left+logo_out.width
        assert header.text_frame.paragraphs[0]._p.pPr.get("rtl") == "1"
        assert header.click_action.hyperlink.address == record["sourcePage"]
        assert "الصفحة الأصلية 2" in header.text and logo_out.image.blob == logo.getvalue()
        assert d["artwork"][1]["boundsEmu"][1] >= d["footerEmu"][1]


def test_canvas_sensitive_background_blocks_extra_frame_space(tmp_path):
    design = Presentation()
    page = design.slides.add_slide(design.slide_layouts[5])
    page.shapes.title.text = "Public reporting"
    page.background.fill.gradient()
    file = tmp_path/"background.pptx"
    design.save(file)
    with ZipFile(file) as archive:
        assert _background_needs_original_canvas(_Source(archive),1)
    page.background.fill.solid()
    design.save(file)
    with ZipFile(file) as archive:
        assert not _background_needs_original_canvas(_Source(archive),1)


def test_source_section_and_closing_select_the_corresponding_painted_example(tmp_path):
    from test_presentation_tools import reference_design
    ref = tmp_path/"programme.pptx"
    reference_design(ref)
    deck = Presentation()
    size = deck.slide_width, deck.slide_height
    section = deck.slides.add_slide(deck.slide_layouts[2])
    section.shapes.title.text = "Programme governance"
    closing = deck.slides.add_slide(deck.slide_layouts[5])
    closing.shapes.title.text = "Acknowledgements"
    path = tmp_path/"original.pptx"
    deck.save(path)
    canvas = framed_canvas(size,[size])
    fitted = fit_canvas(path,tmp_path/"source-fit.pptx",canvas)
    design = fit_canvas(ref,tmp_path/"design-fit.pptx",canvas,template=True)
    records = {i:{"original_page":i,"title":page.shapes.title.text,"deckTitle":"Governance review",
                  "sourcePage":"","canvas_fit":{"original_emu":size}}
               for i,page in enumerate(deck.slides,1)}
    out = tmp_path/"styled.pptx"
    report = apply_template(fitted,design,out,source_pages=records,slide_roles={1:"content",2:"content"})
    assert [(d["templateRole"],d["exampleSlide"]) for d in report["template"]["slideDesigns"]] == [
        ("divider",2),("closing",3)]
    for i,slide in enumerate(Presentation(out).slides,1):
        assert slide.shapes.title.text == records[i]["title"]
        assert "SAMPLE ONLY" not in [s.text for s in slide.shapes if s.has_text_frame]
