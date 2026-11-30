"""Independently compare a Studio source ledger and exported PPTX against public originals."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path

from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE
from lxml import etree as ET


def _fingerprint(slide):
    features = Counter()
    bounds = {}
    def drawing_parts(part):
        types={"chartUserShapes":"editable_chart_drawing", "hdphoto":"hd_photo",
               "tags":"slide_tags","customXml":"ink","model3d":"embedded_3d_model"}
        for rel in part.rels.values():
            kind=rel.reltype.rsplit("/",1)[-1]
            if rel.is_external and kind == "image" and rel.target_ref.lower().startswith("cid:"):
                image_ns = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
                rel_ns = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
                for blip in ET.fromstring(part.blob).iter(image_ns+"blip"):
                    if blip.get(rel_ns+"link") == rel.rId:
                        image = part.rels[blip.attrib[rel_ns+"embed"]].target_part
                        features["embedded_email_picture",rel.target_ref,hashlib.sha256(image.blob).hexdigest()] += 1
            if rel.is_external or kind not in types:
                continue
            child=rel.target_part
            if kind=="customXml" and child.content_type!="application/inkml+xml":
                continue
            features[types[kind],hashlib.sha256(child.blob).hexdigest()]+=1
    drawing_parts(slide.part)
    drawing_parts(slide.slide_layout.part)
    drawing_parts(slide.slide_layout.slide_master.part)
    # python-pptx's shapes collection does not expose Office AlternateContent.
    # Measure both the modern ink object and the older-client fallback picture.
    ns = {"p":"http://schemas.openxmlformats.org/presentationml/2006/main",
          "p14":"http://schemas.microsoft.com/office/powerpoint/2010/main",
          "mc":"http://schemas.openxmlformats.org/markup-compatibility/2006",
          "r":"http://schemas.openxmlformats.org/officeDocument/2006/relationships",
          "a":"http://schemas.openxmlformats.org/drawingml/2006/main"}
    root = ET.fromstring(slide.part.blob)
    seen_anchors = Counter()
    for ink in root.xpath(".//p:contentPart",namespaces=ns):
        rid=ink.get("{"+ns["r"]+"}id")
        if not rid or rid not in slide.part.rels:
            continue
        rel=slide.part.rels[rid]
        if rel.is_external or rel.target_part.content_type!="application/inkml+xml":
            continue
        digest=hashlib.sha256(rel.target_part.blob).hexdigest()
        positions=[("ink_anchor",n) for n in ink.xpath("./p14:xfrm",namespaces=ns)]
        for n in ink.xpath("ancestor::mc:AlternateContent[1]/mc:Fallback/p:pic/p:spPr/a:xfrm",namespaces=ns):
            positions.append(("ink_fallback_anchor",n))
        for kind,n in positions:
            off,ext=n.find("a:off",ns),n.find("a:ext",ns)
            if off is None or ext is None:
                continue
            x,y,w,h=int(off.get("x")),int(off.get("y")),int(ext.get("cx")),int(ext.get("cy"))
            for group in n.iterancestors("{"+ns["p"]+"}grpSp"):
                transform=group.find("p:grpSpPr/a:xfrm",ns)
                if transform is None:
                    continue
                origin=transform.find("a:off",ns); extent=transform.find("a:ext",ns)
                child=transform.find("a:chOff",ns); area=transform.find("a:chExt",ns)
                sx=int(extent.get("cx"))/int(area.get("cx")); sy=int(extent.get("cy"))/int(area.get("cy"))
                x=int(origin.get("x"))+sx*(x-int(child.get("x"))); y=int(origin.get("y"))+sy*(y-int(child.get("y")))
                w*=sx;h*=sy
            key=(kind,digest)
            seen_anchors[key]+=1
            bounds[(key,seen_anchors[key])]=(x,y,w,h)
    def visit(shapes, sx=1.0, sy=1.0, dx=0., dy=0.):
        for shape in shapes:
            if shape.shape_type == MSO_SHAPE_TYPE.GROUP:
                features[("group",)] += 1
                xf = shape._element.grpSpPr.xfrm
                if xf is not None and xf.chExt.cx and xf.chExt.cy:
                    kx, ky = shape.width/xf.chExt.cx, shape.height/xf.chExt.cy
                    visit(shape.shapes, sx*kx, sy*ky,
                          dx+sx*(shape.left-kx*xf.chOff.x), dy+sy*(shape.top-ky*xf.chOff.y))
                else:
                    visit(shape.shapes, sx,sy,dx,dy)
                continue
            keys = []
            if shape.has_text_frame and shape.text.strip():
                keys.append(("text", shape.text))
            if shape.has_table:
                keys.append(("table",tuple(tuple(c.text for c in row.cells) for row in shape.table.rows)))
            if shape.has_chart:
                chart = shape.chart
                drawing_parts(chart.part)
                structure = []
                for n in chart._chartSpace.iter():
                    # Preserve data-point indices, labels, units, axis associations, styles and colors.
                    structure.append((n.tag,tuple(sorted(n.attrib.items())),n.text or ""))
                keys.append(("chart",hashlib.sha256(repr(structure).encode()).hexdigest()))
                for rel in chart.part.rels.values():
                    if not rel.is_external and rel.reltype.endswith(("/package","/oleObject")):
                        keys.append(("workbook" if rel.reltype.endswith("/package") else "source_data_container",
                                     hashlib.sha256(rel.target_part.blob).hexdigest()))
            if shape.shape_type == MSO_SHAPE_TYPE.PICTURE:
                keys.append(("picture",hashlib.sha256(shape.image.blob).hexdigest(),
                             tuple(round(getattr(shape,"crop_"+s),6) for s in ("top","right","bottom","left"))))
            for key in keys:
                features[key] += 1
            if keys and all(v is not None for v in (shape.left,shape.top,shape.width,shape.height)):
                bounds[(keys[0],features[keys[0]])]=(dx+sx*shape.left,dy+sy*shape.top,sx*shape.width,sy*shape.height)
    visit(slide.shapes)
    notes=slide.notes_slide.notes_text_frame.text if slide.has_notes_slide and slide.notes_slide.notes_text_frame else ""
    return features,bounds,notes


def compare(original_dir, output, records):
    dest=Presentation(output)
    checks=[]
    sources={}
    if len(dest.slides)!=len(records):
        raise ValueError("Source ledger/output count mismatch")
    for row in records:
        if row.get("kind")=="cover":
            if dest.slides[row["outputSlide"]-1].shapes.title.text != row["title"]:
                raise ValueError("Cover title changed")
            continue
        key=row["source_id"]
        if key not in sources:
            path=(original_dir/(key+".pptx")).resolve()
            if path.parent!=original_dir.resolve() or hashlib.sha256(path.read_bytes()).hexdigest()!=row["source_sha256"]:
                raise ValueError("Source edition mismatch")
            sources[key]=Presentation(path)
        document=sources[key]
        source=document.slides[row["original_page"]-1]
        output_page=dest.slides[row["outputSlide"]-1]
        expected, original_bounds, notes=_fingerprint(source)
        actual, final_bounds, all_notes=_fingerprint(output_page)
        missing=expected-actual
        sw,sh=document.slide_width,document.slide_height
        dw,dh=dest.slide_width,dest.slide_height
        scale=min(1.,dw/sw,dh/sh)
        dx,dy=(dw-sw*scale)/2,(dh-sh*scale)/2
        deviations=[]
        for ident,(x,y,w,h) in original_bounds.items():
            if ident in final_bounds:
                left,top,width,height=final_bounds[ident]
                deviations.append(max(abs(left-(dx+x*scale))/dw,abs(top-(dy+y*scale))/dh,
                                      abs(width-w*scale)/dw,abs(height-h*scale)/dh))
        checked={kind:sum(n for feature,n in expected.items() if feature[0]==kind)
                 for kind in sorted({feature[0] for feature in expected})}
        note_ok=all(line in all_notes for line in notes.splitlines() if line.strip())
        refs_ok=row["page_id"] in all_notes and row["source_sha256"] in all_notes
        maximum=max(deviations,default=0)
        geometry_ok=len(deviations)==len(original_bounds) and maximum<=0.00001
        checks.append({"output":row["outputSlide"],"source":key,"original_page":row["original_page"],
                       "original_canvas":[sw,sh],"checked":checked,"missing_kinds":sorted({v[0] for v in missing}),
                       "original_notes_characters":len(notes.strip()),"original_notes_present":note_ok,
                       "edition_and_page_in_notes":refs_ok,"geometry_samples":len(deviations),
                       "max_uniform_fit_deviation":round(maximum,6),"geometry_verified":geometry_ok,
                       "passed":not missing and note_ok and refs_ok and geometry_ok})
    return {"passed":all(c["passed"] for c in checks),"count":len(checks),"slides":checks}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ("originals","pptx","source-report","out"):
        parser.add_argument("--"+name,type=Path,required=True)
    args=parser.parse_args()
    result=compare(args.originals,args.pptx,json.loads(args.source_report.read_text(encoding="utf-8")))
    args.out.write_text(json.dumps(result,indent=2,ensure_ascii=False)+"\n",encoding="utf-8")
    print(f"{sum(r['passed'] for r in result['slides'])}/{result['count']} original pages passed")
    return 0 if result["passed"] else 1


if __name__=="__main__":
    raise SystemExit(main())
