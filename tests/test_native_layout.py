import io
import pytest
from zipfile import ZipFile, ZIP_DEFLATED

from PIL import Image
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE
from pptx.dml.color import RGBColor
from pptx.util import Inches

from presentation_search.assembly import _Source, MAIN
from presentation_search.native_slides import _background_needs_original_canvas, fit_canvas, inventory, verify_native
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
    size = source_size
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
        assert d["status"] == "adapted" and d["roleFallback"]
        assert d["templateRole"] == "content" and d["exampleSlide"] == 2
        assert d["directArtwork"] == 2
        page = Presentation(out).slides[1]
        assert verify_native(inventory(source,2,design=d),out,2,design=d)["embedded_workbooks"] == 1
        header = next(s for s in page.shapes if s.name == "Source edition and original page")
        logo_out = next(s for s in page.shapes if s.name == "Programme logo")
        assert header.top >= logo_out.top+logo_out.height
        assert header.text_frame.paragraphs[0]._p.pPr.get("rtl") == "1"
        assert header.click_action.hyperlink.address == record["sourcePage"]
        assert "الصفحة الأصلية 2" in header.text and logo_out.image.blob == logo.getvalue()
        assert d["creditRegionEmu"][1]+d["creditRegionEmu"][3] <= Inches(7.1)
        assert page.slide_layout.name == d["templateLayout"]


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
    canvas = size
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

@pytest.mark.parametrize("source_inches,target_inches,body_left", [
    ((10,7.5),(13+1/3,7.5),.8),
    ((13+1/3,7.5),(10,7.5),1.2),
    ((10,7.5),(10,7.5),1.5),
    ((11,6),(8.2,8.7),.7),
])
def test_native_chart_fits_exact_custom_canvas_and_layout_margins(tmp_path,source_inches,target_inches,body_left):
    source,template,out=[tmp_path/(name+".pptx") for name in ("source","reference","output")]
    source_deck(source,"المبيعات السنوية",width=source_inches[0])
    original=Presentation(source)
    original.slide_height=Inches(source_inches[1])
    original.save(source)
    target=Presentation()
    target.slide_width,target.slide_height=map(Inches,target_inches)
    body=target.slide_layouts[1].placeholders.get(idx=1)
    body.left,body.top=Inches(body_left), Inches(1.7)
    body.width=target.slide_width-body.left-Inches(.6)
    body.height=target.slide_height-body.top-Inches(.75)
    target.save(template)
    size=target.slide_width,target.slide_height
    fitted=fit_canvas(source,tmp_path/"fitted.pptx",size)
    records={2:{"original_page":2,"title":"المبيعات السنوية","sourcePage":"https://example.org/study",
                "canvas_fit":{"original_emu":list(map(Inches,source_inches))}}}
    report=apply_template(fitted,template,out,slide_roles={1:"cover",2:"visual"},source_pages=records,language="ar")
    decision=report["template"]["slideDesigns"][1]
    result=Presentation(out)
    assert (result.slide_width,result.slide_height)==size
    assert decision["status"]=="adapted" and decision["roleFallback"]
    assert decision["contentRegionEmu"] == [body.left,body.top,body.width,body.height]
    original_chart=next(s for s in original.slides[1].shapes if s.has_chart)
    final_chart=next(s for s in result.slides[1].shapes if s.has_chart)
    assert final_chart.width/final_chart.height==pytest.approx(original_chart.width/original_chart.height,rel=1e-5)
    assert body.left<=final_chart.left and final_chart.left+final_chart.width<=body.left+body.width+1
    assert body.top<=final_chart.top and final_chart.top+final_chart.height<=body.top+body.height+1
    assert verify_native(inventory(source,2,design=decision),out,2,design=decision)["verified"]


def test_full_width_visual_role_uses_actual_picture_placeholder(tmp_path):
    from pptx.enum.shapes import PP_PLACEHOLDER
    template=Presentation()
    template.slide_width,template.slide_height=Inches(12),Inches(6.75)
    layout=template.slide_layouts[8]
    layout._element.cSld.set("name","Full Width Visual")
    picture=next(s for s in layout.placeholders if s.placeholder_format.type==PP_PLACEHOLDER.PICTURE)
    picture.left,picture.top,picture.width,picture.height=map(Inches,(.25,1.3,11.5,4.7))
    layout.placeholders.get(idx=0).left=Inches(.3)
    layout.placeholders.get(idx=0).top=Inches(.2)
    layout.placeholders.get(idx=0).width=Inches(11)
    layout.placeholders.get(idx=0).height=Inches(.8)
    for s in list(layout.placeholders):
        if s.placeholder_format.type==PP_PLACEHOLDER.BODY:
            layout._element.spTree.remove(s._element)
    template.save(tmp_path/"design.pptx")
    source=Presentation()
    page=source.slides.add_slide(source.slide_layouts[6])
    raw=io.BytesIO()
    Image.new("RGB",(640,260),"navy").save(raw,"PNG")
    page.shapes.add_picture(io.BytesIO(raw.getvalue()), Inches(2), Inches(2), width=Inches(6))
    source.save(tmp_path/"visual.pptx")
    size=template.slide_width,template.slide_height
    fitted=fit_canvas(tmp_path/"visual.pptx",tmp_path/"fitted.pptx",size)
    out=tmp_path/"result.pptx"
    info=apply_template(fitted,tmp_path/"design.pptx",out,slide_roles={1:"visual"},
                        source_pages={1:{"original_page":1,"title":"Survey map",
                                         "canvas_fit":{"original_emu":[source.slide_width,source.slide_height]}}})
    decision=info["template"]["slideDesigns"][0]
    assert decision["status"]=="adapted" and decision["templateRole"]=="visual"
    assert decision["contentRegionEmu"]==[picture.left,picture.top,picture.width,picture.height]
    photo=next(s for s in Presentation(out).slides[0].shapes if s._element.tag.endswith("}pic"))
    assert photo.width/photo.height==pytest.approx(640/260)
    assert photo.image.blob==raw.getvalue()


def test_canvas_dependent_fallback_paints_background_behind_notes_and_objects(tmp_path):
    from presentation_search.native_slides import fit_background_page
    source=Presentation()
    page=source.slides.add_slide(source.slide_layouts[5])
    page.shapes.title.text="Map observations"
    page.background.fill.gradient()
    page.notes_slide.notes_text_frame.text="Original note"
    path=tmp_path/"original.pptx"
    source.save(path)
    design=Presentation()
    design.slide_width,design.slide_height=Inches(13+1/3),Inches(7.5)
    target=tmp_path/"template.pptx"
    design.save(target)
    size=design.slide_width,design.slide_height
    original_size=source.slide_width,source.slide_height
    fitted=fit_canvas(path,tmp_path/"fit.pptx",size)
    fallback=fit_background_page(fitted,tmp_path/"contained.pptx",1,original_size,size)
    record={"original_page":1,"title":"Map observations",
            "canvas_fit":{"original_emu":original_size,"frame_limit":"Canvas-dependent publisher background"}}
    out=tmp_path/"out.pptx"
    result=apply_template(fallback,target,out,slide_roles={1:"content"},source_pages={1:record})
    decision=result["template"]["slideDesigns"][0]
    assert decision["status"]=="source-preserved" and "background" in decision["reason"]
    saved=Presentation(out)
    assert (saved.slide_width,saved.slide_height)==size
    backdrop=next(s for s in saved.slides[0].slide_layout.slide_master.shapes if s.name=="Original publisher background")
    assert (backdrop.left,backdrop.top,backdrop.width,backdrop.height)==((size[0]-original_size[0])//2,0,*original_size)
    assert backdrop._element.xpath("./p:spPr/a:gradFill")
    assert verify_native(inventory(path,1),out,1)["verified"]

def test_original_page_number_is_the_linked_locator_when_unambiguous(tmp_path):
    from lxml import etree as ET
    from presentation_search.assembly import P
    deck=Presentation()
    page=deck.slides.add_slide(deck.slide_layouts[1])
    page.shapes.title.text="Surveillance evidence"
    number=page.shapes.add_textbox(Inches(9),Inches(7),Inches(.5),Inches(.3))
    number.text="18"
    ET.SubElement(number._element.find(P+"nvSpPr/"+P+"nvPr"),P+"ph",type="sldNum",idx="14")
    original=tmp_path/"source.pptx"
    deck.save(original)
    template=tmp_path/"target.pptx"
    Presentation().save(template)
    record={"title":"Surveillance evidence","original_page":18,"sourcePage":"https://example.org/study",
            "canvas_fit":{"original_emu":[deck.slide_width,deck.slide_height]}}
    out=tmp_path/"adapted.pptx"
    info=apply_template(original,template,out,slide_roles={1:"content"},source_pages={1:record})
    decision=info["template"]["slideDesigns"][0]
    assert decision["status"]=="adapted" and decision["citation"]=="Original page 18"
    page=Presentation(out).slides[0]
    numbers=[s for s in page.shapes if s.has_text_frame and "18" in s.text]
    assert len(numbers)==1 and numbers[0].text=="18"
    assert numbers[0].click_action.hyperlink.address==record["sourcePage"]
    assert numbers[0]._element.xpath(".//a:hlinkClick")[0].get("tooltip")=="Original page 18"
