"""Editable template furniture around a complete, unscaled publisher page."""
from __future__ import annotations

from copy import deepcopy
from math import ceil
import re

from lxml import etree as ET

from .assembly import A, P, R, RID, _parse, _rel
from .cover_text import cover_font_size
from .template_profile import direct_bounds, marginal_artwork, shape_name


MARGIN = .068


def framed_canvas(template_size, source_sizes):
    tw, th = template_size
    sizes = list(source_sizes)
    factor = max([1., *(w/tw for w, _ in sizes), *(h/(th*(1-2*MARGIN)) for _, h in sizes)])
    size = (ceil(tw*factor), ceil(th*factor))
    # PowerPoint's maximum supported slide dimension is 56 inches.
    if max(size) > 56*914400:
        return max([tw, *(w for w, _ in sizes)]), max([th, *(h for _, h in sizes)])
    return size


def _contrast_ink(accent, palette):
    def luminance(rgb):
        values = [int(rgb[i:i+2],16)/255 for i in (0,2,4)]
        return sum(weight*(v/12.92 if v <= .04045 else ((v+.055)/1.055)**2.4)
                   for weight, v in zip((.2126,.7152,.0722), values))
    base = palette.get("lt1", "FFFFFF")
    paper = "".join(f"{round(int(base[i:i+2],16)*.93+int(accent[i:i+2],16)*.07):02X}" for i in (0,2,4))
    light = luminance(paper)
    for candidate in (accent, palette.get("dk2","000000"), palette.get("dk1","000000"), "000000", "FFFFFF"):
        ink = luminance(candidate)
        if (max(ink,light)+.05)/(min(ink,light)+.05) >= 4.5:
            return paper, candidate
    return "FFFFFF", "000000"


def _band_fill(shape, theme, template):
    """Resolve template solid and gradient band fills before using a publisher master."""
    if shape.tag != P+"sp":
        return None
    props = shape.find(P+"spPr")
    geom = props.find(A+"prstGeom")
    if geom is None or geom.get("prst")!="rect":
        return None
    fill = next((f for f in props if f.tag in {A+"solidFill",A+"gradFill"}),None)
    if fill is None and any(f.tag in {A+"pattFill",A+"noFill",A+"grpFill",A+"blipFill"} for f in props):
        return None
    base = None
    if fill is None:
        ref = shape.find(P+"style/"+A+"fillRef")
        if ref is None or not theme.get("themePart") or not ref.get("idx","").isdigit():
            return None
        idx = int(ref.get("idx"))-1
        styles = _parse(template.zip.read(theme["themePart"])).find(A+"themeElements/"+A+"fmtScheme/"+A+"fillStyleLst")
        if (styles is None or not 0<=idx<len(styles) or styles[idx].tag not in {A+"solidFill",A+"gradFill"}
                or len(ref)!=1 or len(ref[0])):
            return None
        base = (theme.get("palette",{}).get(ref[0].get("val")) if ref[0].tag==A+"schemeClr"
                else ref[0].get("val") if ref[0].tag==A+"srgbClr" else None)
        fill = styles[idx]
    copy = deepcopy(fill)
    for color in copy.iter(A+"schemeClr"):
        key = color.get("val")
        value = base if key=="phClr" else theme.get("palette",{}).get(key)
        if not value:
            return None
        color.tag = A+"srgbClr"
        color.set("val",value)
    if any(n.tag==A+"extLst" or any(k.startswith("{"+R+"}") for k in n.attrib) for n in copy.iter()):
        return None
    first = next(copy.iter(A+"srgbClr"),None)
    primary = base or (first.get("val") if first is not None else None)
    return (copy,primary.upper()) if primary and re.fullmatch(r"[a-fA-F0-9]{6}",primary) else None


def _shape(tree, name, bounds, fill, *, text="", font=None, size=16, color=None, rtl=False, link=None):
    from .templating import _rect_transform
    identifier = max(int(n.get("id")) for n in tree.iter(P+"cNvPr"))+1
    shape = ET.Element(P+"sp")
    nv = ET.SubElement(shape, P+"nvSpPr")
    identity = ET.SubElement(nv, P+"cNvPr", id=str(identifier), name=name)
    if link:
        ET.SubElement(identity,A+"hlinkClick",{RID:link})
    ET.SubElement(nv, P+"cNvSpPr", txBox="1" if text else "0")
    ET.SubElement(nv, P+"nvPr")
    props = ET.SubElement(shape, P+"spPr")
    props.append(_rect_transform(bounds))
    geom = ET.SubElement(props,A+"prstGeom",prst="rect")
    ET.SubElement(geom,A+"avLst")
    ET.SubElement(ET.SubElement(props,A+"solidFill"),A+"srgbClr",val=fill)
    ET.SubElement(ET.SubElement(props,A+"ln"),A+"noFill")
    if text:
        body = ET.SubElement(shape,P+"txBody")
        inset = str(round(bounds[2]*.03))
        ET.SubElement(body,A+"bodyPr",anchor="ctr",wrap="square",lIns=inset,rIns=inset,tIns="0",bIns="0")
        ET.SubElement(body,A+"lstStyle")
        para = ET.SubElement(body,A+"p")
        ET.SubElement(para,A+"pPr",algn="r" if rtl else "l",rtl="1" if rtl else "0")
        run = ET.SubElement(para,A+"r")
        style = ET.SubElement(run,A+"rPr",sz=str(100*size),b="1")
        ET.SubElement(ET.SubElement(style,A+"solidFill"),A+"srgbClr",val=color)
        if font:
            ET.SubElement(style,A+"latin",typeface=font)
        ET.SubElement(run,A+"t").text=text
    ext = tree.find(P+"extLst")
    tree.insert(tree.index(ext) if ext is not None else len(tree),shape)
    return shape


def add_source_frame(node, template, choice, theme, prefix, rels, record, size, language):
    """Source drawing and layout XML remain independent of imported design artwork."""
    from .templating import _import_artwork, _tree, _shape_transform
    width, height = size
    fit = record["canvas_fit"]
    original_width, original_height = fit["original_emu"]
    if limit := fit.get("frame_limit"):
        return {"status":"source-preserved","reason":limit}
    margin = round(height*MARGIN)
    if (height-original_height)//2 < margin-1:
        return {"status":"source-preserved","reason":fit.get("canvas_limit","PowerPoint canvas limit leaves no safe space for template margins")}
    offered = marginal_artwork(choice,template,width,height) if choice else []
    candidates = [(shape,part) for shape,part in offered
                  if int(_shape_transform(shape).get("rot",0))%21600000==0 and
                  not any(n.tag in {A+"outerShdw",A+"glow",A+"softEdge",A+"reflection",A+"scene3d",A+"sp3d"}
                          for n in shape.iter())]
    palette = theme.get("palette",{})
    accent = palette.get("accent1","365A70")
    for shape, _ in candidates:
        bounds = direct_bounds(shape)
        color = _band_fill(shape,theme,template)
        if bounds and bounds[2] >= .75*width and color:
            accent = color[1]
            break
    paper, ink = _contrast_ink(accent,palette)
    rtl = language.startswith("ar")
    page_number = record["original_page"]
    locator = (f"原文第 {page_number} 页" if language.startswith("zh") else
               f"الصفحة الأصلية {page_number}" if rtl else f"Original page {page_number}")
    title = " ".join(record["deckTitle"].split())
    def caption(source_title):
        return f"{locator}  ·  {source_title}" if rtl else f"{source_title}  ·  {locator}"
    text = caption(title)
    font = theme.get("minorLatin") or theme.get("majorLatin")
    header_x, header_right = 0,width
    header_logos = []
    for shape, part in candidates:
        x,y,w,h = direct_bounds(shape)
        if shape.tag != P+"pic" or y+h > height*.22 or w>width*.22 or not (x+w <= width*.30 or x>=width*.70):
            continue
        scale = min(1.,margin*.80/h)
        dw,dh = round(w*scale),round(h*scale)
        nx = max(0,min(width-dw,x if x<width*.30 else x+w-dw))
        ny = (margin-dh)//2
        if x<width*.30:
            header_x = max(header_x,nx+dw)
        else:
            header_right = min(header_right,nx)
        header_logos.append((shape,part,(nx,ny,dw,dh)))
    header_width = header_right-header_x
    preferred = min(22,round(height/12700*.032))
    available = round(header_width*.94)
    font_size = cover_font_size(text,available,margin,preferred)
    shortened = False
    floor = min(12,preferred)
    if font_size<floor and len(title)>24:
        # An edition may have a paragraph-long catalogue title. Preserve its
        # full text in the source ledger and notes, and keep the locator legible.
        low, high = 0, len(title)
        while low<high:
            mid = (low+high+1)//2
            test = caption(title[:mid].rstrip()+"…")
            if cover_font_size(test,available,margin,floor)>=floor:
                low=mid
            else:
                high=mid-1
        text=caption(title[:low].rstrip()+"…")
        shortened=True
        font_size=cover_font_size(text,available,margin,preferred)
    link = None
    for item in rels:
        if item.get("Type")==R+"/hyperlink" and item.get("Target")==record.get("sourcePage"):
            link = item.get("Id")
            break
    if not link and record.get("sourcePage"):
        link = "rIdFrameSource"
        taken = {item.get("Id") for item in rels}
        while link in taken:
            link += "a"
        _rel(rels,link,R+"/hyperlink",record["sourcePage"],True)
    tree = _tree(node)
    left, top = (width-original_width)//2, (height-original_height)//2
    right, bottom = left+original_width, top+original_height
    # Mask any originally off-slide text, credits or picture bleed newly exposed
    # by the larger canvas. Every mask lies outside the publisher page.
    for name, bounds in (("Left margin",(0,margin,left,height-2*margin)),
                         ("Right margin",(right,margin,width-right,height-2*margin)),
                         ("Top margin",(left,margin,original_width,top-margin)),
                         ("Bottom margin",(left,bottom,original_width,height-margin-bottom))):
        if min(bounds[2:]) > 1:
            _shape(tree,name,bounds,paper)
    if header_logos:
        _shape(tree,"Template header",(0,0,width,margin),paper)
    _shape(tree,"Source edition and original page",(header_x,0,header_width,margin),paper,text=text,font=font,
           size=font_size,color=ink,rtl=rtl,link=link)
    # Add a neutral backing to hide any publisher bleed outside the original page.
    _shape(tree,"Template footer",(0,height-margin,width,margin),paper)
    placements = list(header_logos)
    for shape, part in candidates:
        box = direct_bounds(shape)
        if not box:
            continue
        x,y,w,h = box
        # Only use footer decorations in this margin. Keep full picture proportions,
        # drawing order and an asset's position along the template's bottom edge.
        if y < height*.78 or h <= 0 or w <= 0:
            continue
        scale = min(1.,margin/h)
        dest_w, dest_h = round(w*scale),round(h*scale)
        nx = round(x+(w-dest_w)*.5)
        ny = max(height-margin,min(y,height-dest_h))
        placements.append((shape,part,(nx,ny,dest_w,dest_h)))
    placed = []
    for shape,part,(nx,ny,dest_w,dest_h) in placements:
        copy = deepcopy(shape)
        xf = _shape_transform(copy)
        xf.find(A+"off").attrib.update({"x":str(nx),"y":str(ny)})
        xf.find(A+"ext").attrib.update({"cx":str(dest_w),"cy":str(dest_h)})
        # A preserved publisher master cannot resolve a destination theme color.
        style = copy.find(P+"style")
        # Office rectangles commonly carry a generic style as well as a direct
        # fill and explicitly empty line. The latter fully specify a flat band.
        if (style is not None and copy.find(P+"spPr/"+A+"solidFill/"+A+"srgbClr") is not None
                and copy.find(P+"spPr/"+A+"ln/"+A+"noFill") is not None):
            copy.remove(style)
        bounds = (nx,ny,dest_w,dest_h)
        transfer = "copied native artwork"
        if any(n.tag==A+"schemeClr" for n in copy.iter()):
            resolved = _band_fill(shape,theme,template)
            if not resolved:
                continue
            fill, base = resolved
            flat = _shape(tree,shape_name(shape),bounds,base).find(P+"spPr")
            flat.replace(flat.find(A+"solidFill"),fill)
            transfer = "template fill with resolved color stops; outline and theme effects omitted"
        else:
            _import_artwork(node,choice,template,prefix,rels,overlays=[(copy,part)],front=True)
        placed.append({"name":shape_name(shape),"part":part,"boundsEmu":list(bounds),"transfer":transfer})
    has_footer_art = any(a["boundsEmu"][1]>=height-margin for a in placed)
    if not has_footer_art:
        line = max(1,round(margin*.18))
        _shape(tree,"Template accent",(0,height-line,width,line),accent)
    return {"status":"template-framed","sourceViewportEmu":[
                (width-record["canvas_fit"]["original_emu"][0])//2,(height-original_height)//2,
                *record["canvas_fit"]["original_emu"]],
            "headerEmu":[0,0,width,margin],"footerEmu":[0,height-margin,width,margin],
            "citation":text,"citationAbbreviated":shortened,"citationHyperlink":bool(link),"font":font,"fontSizePt":font_size,
            "paperColor":paper,"paperAccentPercentage":7,"textColor":ink,"accentColor":accent,"directArtwork":len(placed),
            "artwork":placed,"availableArtwork":len(offered),"footerSource":"template artwork" if has_footer_art else "template accent rule",
            "preserved":"Publisher master, layout, editable objects, annotations and original notes"}
