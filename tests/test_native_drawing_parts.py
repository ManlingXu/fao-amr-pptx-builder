import io
from pathlib import PurePosixPath
import struct
from zipfile import ZipFile

from lxml import etree as ET
import pytest
import xlsxwriter
from PIL import Image

from presentation_search.assembly import assemble_slides
from presentation_search.native_slides import fit_canvas, inventory, verify_native, DEFAULT_SIZE
from test_assembly import A, CT, P, R, REL, modify_zip, source_deck


CHART="http://schemas.openxmlformats.org/drawingml/2006/chart"
P14="http://schemas.microsoft.com/office/powerpoint/2010/main"
A14="http://schemas.microsoft.com/office/drawing/2010/main"
INK="http://www.w3.org/2003/InkML"
HD="http://schemas.microsoft.com/office/2007/relationships/hdphoto"
def passive_wdp():
    body=b"WMPHOTO\x00"+bytes(30)
    ifd=b"".join(struct.pack("<HHII",tag,4,1,value) for tag,value in
                 [(0xbc80,80),(0xbc81,40),(0xbcc0,62),(0xbcc1,len(body))])
    return b"II\xbc\x01"+struct.pack("<IH",8,4)+ifd+bytes(4)+body
TYPES={
    "chartUserShapes":("ppt/charts/chart1.xml",R+"/chartUserShapes","../drawings/drawing1.xml",
        "application/vnd.openxmlformats-officedocument.drawingml.chartshapes+xml",CHART,"userShapes",
        f'<c:userShapes xmlns:c="{CHART}"/>'.encode()),
    "ink":("ppt/slides/slide2.xml",R+"/customXml","../ink/ink1.xml","application/inkml+xml",P,"contentPart",
        f'<ink xmlns="{INK}"><trace>0 0,1 1</trace></ink>'.encode()),
    "hdphoto":("ppt/slides/slide2.xml",HD,"../media/hdphoto1.wdp","image/vnd.ms-photo",A14,"imgLayer",
        passive_wdp()),
    "tags":("ppt/slides/slide2.xml",R+"/tags","../tags/tag1.xml",
        "application/vnd.openxmlformats-officedocument.presentationml.tags+xml",P,"tags",
        f'<p:tagLst xmlns:p="{P}"><p:tag name="NATIVE" val="plain"/></p:tagLst>'.encode())}


def extra_part(file,feature,*,blob=None,mime=None,external=False):
    owner,reltype,dest,content_type,ns,el,payload=TYPES[feature]
    target=PurePosixPath(owner).parent.parent / dest.removeprefix("../")
    relfile=PurePosixPath(owner).parent/"_rels"/(PurePosixPath(owner).name+".rels")
    def add(data,tag,attributes):
        root=ET.fromstring(data)
        ET.SubElement(root,tag,attributes)
        return ET.tostring(root)
    spec={"Id":"rIdNative","Type":reltype,"Target":dest}
    if external:
        spec["TargetMode"]="External"
        spec["Target"]="https://example.invalid/resource"
    payload=payload if blob is None else blob
    modify_zip(file,{str(target):payload,str(relfile):lambda b:add(b,f"{{{REL}}}Relationship",spec),
        owner:lambda b:add(b,f"{{{ns}}}"+el,{f"{{{R}}}"+("embed" if feature=="hdphoto" else "id"):"rIdNative"}),
        "[Content_Types].xml":lambda b:add(b,f"{{{CT}}}Override",{"PartName":"/"+str(target),"ContentType":mime or content_type})})
    return payload


@pytest.mark.parametrize("feature",TYPES)
def test_native_drawing_parts_are_copied_with_their_unchanged_bytes(tmp_path,feature):
    src,out=tmp_path/"original.pptx",tmp_path/"assembled.pptx"
    source_deck(src,"Published drawing")
    payload=extra_part(src,feature)
    assemble_slides([(src,2)],out,native_reuse=True)
    with ZipFile(out) as z:
        assert any(z.read(n)==payload for n in z.namelist())
        assert any(TYPES[feature][1].encode() in z.read(n) for n in z.namelist() if n.endswith(".rels"))


@pytest.mark.parametrize("feature,changes",[
    ("ink",{"blob":b"<metadata/>"}),("ink",{"blob":f'<ink xmlns="{INK}"><trace contextRef="https://example.invalid/r">0 0</trace></ink>'.encode()}),
    ("chartUserShapes",{"blob":f'<c:userShapes xmlns:c="{CHART}"><c:sp macro="test"/></c:userShapes>'.encode()}),
    ("chartUserShapes",{"blob":f'<c:userShapes xmlns:c="{CHART}" xmlns:a="{A}"><a:hlinkClick action="unsupported-action"/></c:userShapes>'.encode()}),
    ("hdphoto",{"blob":b"unrecognized stream"}),("hdphoto",{"blob":b"II\xbc\x01"+bytes(50)}),("hdphoto",{"external":True}),
    ("tags",{"blob":f'<p:tagLst xmlns:p="{P}"><p:attachment/></p:tagLst>'.encode()}),
    ("tags",{"blob":f'<p:tagLst xmlns:p="{P}"><p:tag name="LABEL" val="ok">unexpected payload</p:tag></p:tagLst>'.encode()}),
])
def test_unrecognized_or_linked_content_fails_without_publishing(tmp_path,feature,changes):
    src,out=tmp_path/"original.pptx",tmp_path/"assembled.pptx"
    source_deck(src,"Published drawing")
    extra_part(src,feature,**changes)
    with pytest.raises(ValueError):
        assemble_slides([(src,2)],out,native_reuse=True)
    assert not out.exists()


@pytest.mark.parametrize("linked",[False,True])
def test_native_chart_workbook_with_its_own_worksheet_drawing(tmp_path,linked):
    src,out=tmp_path/"original.pptx",tmp_path/"assembled.pptx"
    source_deck(src,"Published drawing")
    data=tmp_path/"underlying.xlsx"
    with xlsxwriter.Workbook(data) as wb:
        sheet=wb.add_worksheet()
        sheet.write_column("A1",[12,5,21])
        chart=wb.add_chart({"type":"column"})
        chart.add_series({"values":"=Sheet1!$A$1:$A$3"})
        sheet.insert_chart("C1",chart)
    if linked:
        rel=f'<Relationships xmlns="{REL}"><Relationship Id="rIdForeign" Type="{R}/externalLinkPath" Target="https://example.invalid/data" TargetMode="External"/></Relationships>'
        modify_zip(data,{"xl/charts/_rels/chart1.xml.rels":rel.encode()})
    with ZipFile(src) as z:
        contained=next(n for n in z.namelist() if n.endswith(".xlsx"))
    modify_zip(src,{contained:data.read_bytes()})
    if linked:
        with pytest.raises(ValueError):
            assemble_slides([(src,2)],out,native_reuse=True)
    else:
        assemble_slides([(src,2)],out,native_reuse=True)
        with ZipFile(out) as z:
            assert z.read(next(n for n in z.namelist() if n.endswith(".xlsx")))==data.read_bytes()


def test_original_workbook_can_keep_its_passive_thumbnail(tmp_path):
    source,out=tmp_path/"original.pptx",tmp_path/"export.pptx"
    source_deck(source,"Published drawing")
    with ZipFile(source) as ppt:
        part=next(n for n in ppt.namelist() if n.endswith(".xlsx"))
        sheet=tmp_path/"data.xlsx";sheet.write_bytes(ppt.read(part))
    img=io.BytesIO()
    Image.new("RGB",(12,12),"blue").save(img,"JPEG")
    def thumbnail(data):
        root=ET.fromstring(data)
        ET.SubElement(root,f"{{{REL}}}Relationship",Id="thumb",Type=REL+"/metadata/thumbnail",Target="docProps/thumbnail.jpeg")
        return ET.tostring(root)
    def types(data):
        root=ET.fromstring(data)
        ET.SubElement(root,f"{{{CT}}}Override",PartName="/docProps/thumbnail.jpeg",ContentType="image/jpeg")
        return ET.tostring(root)
    modify_zip(sheet,{"_rels/.rels":thumbnail,"[Content_Types].xml":types,"docProps/thumbnail.jpeg":img.getvalue()})
    modify_zip(source,{part:sheet.read_bytes()})
    assemble_slides([(source,2)],out,native_reuse=True)
    with ZipFile(out) as ppt:
        assert ppt.read(next(n for n in ppt.namelist() if n.endswith(".xlsx")))==sheet.read_bytes()


def test_native_ink_and_its_fallback_receive_the_same_canvas_offset(tmp_path):
    source,out=tmp_path/"original.pptx",tmp_path/"fitted.pptx"
    source_deck(source,"Ink on a chart")
    extra_part(source,"ink")
    mc="http://schemas.openxmlformats.org/markup-compatibility/2006"
    slide_part="ppt/slides/slide2.xml"
    def wrap(blob):
        slide=ET.fromstring(blob)
        ink=slide.find(f"{{{P}}}contentPart");slide.remove(ink)
        tree=slide.find(f"{{{P}}}cSld/{{{P}}}spTree")
        pic=next(tree.iter(f"{{{P}}}pic"))
        original=pic.find(f"{{{P}}}spPr/{{{A}}}xfrm")
        alt=ET.SubElement(tree,f"{{{mc}}}AlternateContent",nsmap={"mc":mc,"p14":P14})
        choice=ET.SubElement(alt,f"{{{mc}}}Choice",Requires="p14");choice.append(ink)
        xf=ET.SubElement(ink,f"{{{P14}}}xfrm")
        for child in original:xf.append(ET.fromstring(ET.tostring(child)))
        ET.SubElement(alt,f"{{{mc}}}Fallback").append(pic)
        return ET.tostring(slide)
    modify_zip(source,{slide_part:wrap})
    def xs(path):
        with ZipFile(path) as archive:
            page=ET.fromstring(archive.read(slide_part))
            return [int(e.get("x")) for e in page.find(f".//{{{mc}}}AlternateContent").iter(f"{{{A}}}off")]
    original=inventory(source,2)
    offsets=xs(source)
    fit_canvas(source,out,DEFAULT_SIZE)
    assert xs(out)==[x+1524000 for x in offsets]
    verify_native(original,out,2)
    def move_ink(blob):
        page=ET.fromstring(blob);off=page.find(f".//{{{P14}}}xfrm/{{{A}}}off");off.set("x","0")
        return ET.tostring(page)
    modify_zip(out,{slide_part:move_ink})
    with pytest.raises(ValueError,match="ink.*position"):
        verify_native(original,out,2)
