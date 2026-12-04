"""Adapt editable publisher objects to measured institutional layout regions."""
from copy import deepcopy
from math import cos, radians, sin
import re

from lxml import etree as ET

from .assembly import A, P, R, RID, _parse, _rel
from .cover_text import cover_font_size
from .template_profile import shape_name, shape_text, title_shape, ph_role
from .templating import (
    _bounds, _import_artwork, _placeholder, _rect_transform, _resolved_transform,
    _set_transform, _shape_transform, _tree,
)

DRAWINGS = {P+k for k in ("sp", "pic", "grpSp", "graphicFrame", "cxnSp")}
META = {P+k for k in ("nvGrpSpPr", "grpSpPr", "extLst")}


def _id(shape):
    return int(shape.find(".//"+P+"cNvPr").get("id"))


def _union(boxes):
    x, y = min(b[0] for b in boxes), min(b[1] for b in boxes)
    return (x, y, max(b[0]+b[2] for b in boxes)-x, max(b[1]+b[3] for b in boxes)-y)


def _visible(box, angle):
    """OOXML rotates around the centre of the unrotated rectangle."""
    x,y,w,h = box
    theta = radians(angle/60000)
    vw = abs(w*cos(theta))+abs(h*sin(theta))
    vh = abs(w*sin(theta))+abs(h*cos(theta))
    return (x+(w-vw)/2,y+(h-vh)/2,vw,vh)


def _overlap(a, b):
    return (min(a[0]+a[2],b[0]+b[2])-max(a[0],b[0]),
            min(a[1]+a[3],b[1]+b[3])-max(a[1],b[1]))


def _place(shape, box, xf):
    out = tuple(round(v) for v in box)
    transform = deepcopy(xf)
    for tag,keys,vals in (("off",("x","y"),out[:2]),("ext",("cx","cy"),out[2:])):
        transform.find(A+tag).attrib.update({k:str(v) for k,v in zip(keys,vals)})
    _set_transform(shape,transform)
    return list(out)


def _ornament(shape, title, box, title_box):
    if (title is None or shape.tag not in {P+"sp",P+"grpSp"} or shape_text(shape)
            or any(n.tag in {P+"pic",P+"graphicFrame",P+"cxnSp",P+"contentPart",A+"blip"}
                   or any(k.startswith("{"+R+"}") for k in n.attrib) for n in shape.iter())):
        return False
    # A vector behind (or immediately beside) the title can be institutional
    # furniture. Shapes in the scientific body always remain evidence.
    tx,ty,tw,th = title_box
    x,y,w,h = box
    return (ty-th*.65 <= y+h/2 <= ty+th*1.1 and y+h <= ty+th*1.65
            and h <= th*2 and min(_overlap(box,title_box)) > 0
            and not any(n.get("descr") or n.get("title") for n in shape.iter(P+"cNvPr")))


def _layout_box(shape, choice):
    return _bounds(_resolved_transform(shape,choice.layout[1],choice.layout[3]))


def _trim(box, decoration):
    """Remove a marginal obstruction along the side losing the least area."""
    x,y,w,h = box
    a,b,c,d = decoration
    ix,iy = _overlap(box,decoration)
    if ix <= 0 or iy <= 0:
        return box
    possible = [(x,y,max(0,a-x),h), (a+c,y,max(0,x+w-a-c),h),
                (x,y,w,max(0,b-y)), (x,b+d,w,max(0,y+h-b-d))]
    return max(possible,key=lambda v:v[2]*v[3])


def _regions(choice, width, height, has_title, role):
    layout,master = choice.layout[1],choice.layout[3]
    target_title = title_shape(choice.node) if choice.node is not None else None
    if target_title is None:
        target_title = title_shape(layout)
    if target_title is not None:
        title = _layout_box(target_title,choice)
    else:
        title = (round(width*.05),round(height*.04),round(width*.9),round(height*.12))
    body_boxes = []
    for shape in _tree(layout):
        if ph_role(shape) in {"body","obj","pic","chart","tbl","media","subTitle"}:
            body_boxes.append(_layout_box(shape,choice))
    if choice.node is not None:
        example_boxes = []
        for shape in _tree(choice.node):
            named_body = re.fullmatch(r"(?:main )?(?:content|body|visual|figure|image) (?:area|placeholder|region)(?: \d+)?",
                                      shape_name(shape),re.I)
            large_visual = (role=="visual" and shape.tag==P+"pic" and _layout_box(shape,choice)[2]>=width*.65)
            if (ph_role(shape) in {"body","obj","pic","chart","tbl","media","subTitle"} or named_body or large_visual):
                example_boxes.append(_layout_box(shape,choice))
        if example_boxes:
            body_boxes = example_boxes
    if body_boxes:
        content = _union(body_boxes)
    else:
        top = max(height*.04,title[1]+title[3]+height*.025) if has_title else height*.04
        content = (width*.04,top,width*.92,height*.94-top)
    # Conflicting placeholders can be off the physical page in a custom template.
    def clamp(box):
        x,y,w,h = box
        l,t=max(0,x),max(0,y)
        return l,t,max(0,min(width,x+w)-l),max(0,min(height,y+h)-t)
    title, content = clamp(title),clamp(content)
    if has_title:
        content = _trim(content,title)
    art = [(s,part) for s,part in choice.shared_artwork]+[(s,choice.part) for s in choice.artwork]
    decorations = [s for node in (master,layout) for s in _tree(node)
                   if node is not master or layout.get("showMasterSp","1") not in {"0","false"}
                   if s.tag in DRAWINGS and ph_role(s) is None] + [s for s,_ in art]
    credit = (content[0],content[1]+content[3]+height*.001,content[2],height*.09)
    for s in decorations:
        b = _layout_box(s,choice)
        if b[2]*b[3] > .80*width*height:
            continue  # full-slide background artwork is behind placeholders
        if b[3]<=height*.006:  # an underline can fall inside its own title placeholder
            continue
        content = _trim(content,b)
        title = _trim(title,b)
        credit = _trim(credit,b)
    if has_title and title[2]*title[3] < width*height*.008:
        raise ValueError("Target design has no clear title region")
    if content[2]<width*.18 or content[3]<height*.10:
        raise ValueError("Target design has no unobstructed content region")
    # Keep one quiet line for the original publisher credit. Common layouts
    # run to the very bottom, so reserve that line inside the content box.
    ch = min(height*.044, 280000)
    if credit[3] < ch or credit[2] < content[2]*.8 or credit[1]+ch > height:
        x,y,w,h = content
        credit = (x,y+h-ch,w,ch)
        content = (x,y,w,h-ch-height*.012)
    else:
        credit = (*credit[:3],ch)
    return tuple(map(round,title)),tuple(map(round,content)),tuple(map(round,credit)),target_title


def _source_colors(master, layout, slide, theme):
    mapping = dict(master.find(P+"clrMap").attrib) if master.find(P+"clrMap") is not None else {}
    for node in (layout,slide):
        override = node.find(P+"clrMapOvr/"+A+"overrideClrMapping")
        if override is not None:
            mapping.update(override.attrib)
    palette = dict(theme.get("palette",{}))
    return {**palette, **{k:palette[v] for k,v in mapping.items() if v in palette}}


def _resolve_colors(node, colors):
    for color in node.iter(A+"schemeClr"):
        value = colors.get(color.get("val"))
        if value:
            color.tag = A+"srgbClr"
            color.set("val",value)


def _resolve_drawing_styles(shape, source_theme, colors):
    """Expand source theme shape styles before the object acquires a new master."""
    for drawing in shape.iter():
        style = drawing.find(P+"style")
        props = drawing.find(P+"spPr")
        if style is None or props is None:
            continue
        for kind, list_name, direct_tags in (
                ("fillRef","fillStyleLst",("noFill","solidFill","gradFill","blipFill","pattFill","grpFill")),
                ("lnRef","lnStyleLst",("ln",)), ("effectRef","effectStyleLst",("effectLst","effectDag"))):
            ref = style.find(A+kind)
            if ref is None or any(props.find(A+t) is not None for t in direct_tags):
                continue
            index = int(ref.get("idx","0"))
            if not index:
                continue
            if index>=1001 and kind=="fillRef":
                list_name,index="bgFillStyleLst",index-1000
            choices = source_theme.find(A+"fmtScheme/"+A+list_name)
            if choices is None or not 1<=index<=len(choices):
                raise ValueError("A source drawing style cannot be resolved")
            paint = deepcopy(choices[index-1])
            if any(k.startswith("{"+R+"}") for e in paint.iter() for k in e.attrib):
                raise ValueError("A publisher theme uses a linked drawing fill")
            for color in list(paint.iter(A+"schemeClr")):
                if color.get("val")=="phClr" and len(ref):
                    base=deepcopy(ref[0])
                    for modifier in color: base.append(deepcopy(modifier))
                    color.getparent().replace(color,base)
            _resolve_colors(paint,colors)
            additions = list(paint) if kind=="effectRef" else [paint]
            for added in additions:
                order=("xfrm","prstGeom","custGeom","noFill","solidFill","gradFill","blipFill","pattFill","grpFill",
                       "ln","effectLst","effectDag","scene3d","sp3d","extLst")
                rank={A+t:i for i,t in enumerate(order)}
                if added.tag not in rank or props.find(added.tag) is not None: continue
                pos=next((i for i,n in enumerate(props) if rank.get(n.tag,99)>rank[added.tag]),len(props))
                props.insert(pos,added)


def _typography(shape, font, scale=1):
    """Scale explicit point dimensions and retain scientific signs, emphasis and scripts."""
    from .native_slides import _scale_attributes
    legible = [r for r in shape.iter() if r.tag in {A+"rPr",A+"defRPr",A+"endParaRPr"}
               and int(r.get("sz",0)) >= 900]
    if shape.tag != P+"grpSp":
        _scale_attributes(shape,scale,{A+"rPr":("sz",), A+"defRPr":("sz",), A+"endParaRPr":("sz",),
                                      A+"gridCol":("w",), A+"tr":("h",), A+"ln":("w",),
                                      A+"bodyPr":("lIns","rIns","tIns","bIns"), A+"spcPts":("val",)})
    for r in legible:
        if int(r.get("sz")) < 900:
            r.set("sz","900")
    if font and shape.tag == P+"sp":
        for style in shape.iter():
            if style.tag in {A+"rPr",A+"endParaRPr",A+"defRPr"}:
                latin = style.find(A+"latin")
                if latin is not None:
                    latin.set("typeface",font)


def _title(shape, reference, choice, box):
    body = shape.find(P+"txBody")
    if body is None:
        raise ValueError("Title has no editable text body")
    # Use the destination title placeholder's actual master formatting. Keep
    # individual source runs/fields and their hyperlinks and language settings.
    template_body = reference.find(P+"txBody") if reference is not None else None
    for tag in (A+"bodyPr",A+"lstStyle"):
        old = body.find(tag)
        sample = template_body.find(tag) if template_body is not None else None
        new = deepcopy(sample) if sample is not None else ET.Element(tag)
        if old is not None: body.replace(old,new)
    ref_ph = _placeholder(reference) if reference is not None else None
    nv = shape.find(P+"nvSpPr/"+P+"nvPr")
    old_ph = _placeholder(shape)
    if old_ph is not None: nv.remove(old_ph)
    nv.insert(0,deepcopy(ref_ph) if ref_ph is not None else ET.Element(P+"ph",type="title"))
    target_style = choice.layout[3].find(P+"txStyles/"+P+"titleStyle/"+A+"lvl1pPr/"+A+"defRPr")
    ref_style = next(iter(reference.iter(A+"rPr")),None) if reference is not None else None
    preferred = int((ref_style.get("sz") if ref_style is not None else None) or
                    (target_style.get("sz") if target_style is not None else None) or 3200)/100
    size = cover_font_size(shape_text(shape),box[2],box[3],preferred)
    if size < 9: raise ValueError("Institutional title would be unreadable")
    for para in body.findall(A+"p"):
        props = para.find(A+"pPr")
        if props is not None:
            for n in list(props):
                if n.tag != A+"extLst": props.remove(n)
            for k in list(props.attrib):
                if k not in {"rtl","algn"}: del props.attrib[k]
        for run in para.iter():
            if run.tag not in {A+"r",A+"fld"}: continue
            style = run.find(A+"rPr")
            if style is None:
                style = ET.Element(A+"rPr"); run.insert(0,style)
            for k in list(style.attrib):
                if k not in {"lang","altLang","baseline"}: del style.attrib[k]
            for n in list(style):
                if n.tag not in {A+"hlinkClick",A+"hlinkMouseOver",A+"extLst"}: style.remove(n)
            # Directly painted reference titles can have no placeholder.
            if ref_style is not None:
                for n in ref_style:
                    if n.tag in {A+"solidFill",A+"latin",A+"ea",A+"cs"}: style.insert(0,deepcopy(n))
                if ref_style.get("b"): style.set("b",ref_style.get("b"))
            style.set("sz",str(size*100))
    _set_transform(shape,_rect_transform(box))


def _source_credit_shapes(source, node, source_layout, source_master, source_top, height):
    result = []
    if node.get("showMasterSp","1") in {"0","false"}: return result
    for part,root in ((source_master[0],source_master[1]),(source_layout[0],source_layout[1])):
        if root is source_master[1] and source_layout[1].get("showMasterSp","1") in {"0","false"}:
            continue
        for shape in _tree(root):
            if shape.tag in META or ph_role(shape): continue
            b = _bounds(_resolved_transform(shape,source_layout[1],source_master[1]))
            # Retain footer text, publisher marks and their hyperlinks. Unknown
            # scientific/master artwork cannot safely disappear on rebinding.
            if b[1] < source_top+height*.80 or b[3] > height*.16 or shape.tag not in {P+"sp",P+"pic"}:
                raise ValueError("Publisher master/layout contains artwork outside an identifiable credit area")
            if shape_text(shape) or shape.tag == P+"pic": result.append((part,shape,b))
    return result


def two_columns(node,layout,master,width):
    """Recognize separate visual panels; a plot with an axis label is one panel."""
    figures = [_bounds(_resolved_transform(s,layout,master)) for s in _tree(node)
               if s.tag in {P+"pic",P+"graphicFrame"}]
    return (any(x+w <= width*.53 and w >= width*.22 for x,y,w,h in figures)
            and any(x >= width*.47 and w >= width*.22 for x,y,w,h in figures))


def _horizontal_panels(items):
    """Adjacent or overlaid figure components must share one isotropic transform."""
    panels = []
    for item in items:
        merged=[item]
        remaining=[]
        for panel in panels:
            box=_union([s["visible"] for s in merged])
            other=_union([s["visible"] for s in panel])
            ix,iy=_overlap(box,other)
            if iy > 0 and ix >= -.08*max(box[2],other[2]):
                merged+=panel
            else:
                remaining.append(panel)
        panels=remaining+[merged]
    return panels


def _content(items, region, font):
    if not items: return
    x,y,w,h=region
    sx,sy,sw,sh=_union([i["visible"] for i in items])
    if not sw or not sh: raise ValueError("Scientific evidence has zero extent")
    stretch_x,stretch_y=w/sw,h/sh
    # Adjacent plot annotations stay in the plot's coordinate system. Separate
    # plots retain their own proportions; prose can use all of its column width.
    for panel in _horizontal_panels(items):
        l,t,pw,ph=_union([i["visible"] for i in panel])
        tx,ty=x+(l-sx)*stretch_x,y+(t-sy)*stretch_y
        dw,dh=pw*stretch_x,ph*stretch_y
        scale=min(stretch_x,stretch_y)
        for i in panel:
            old=i["bounds"]
            editable_prose=(len(panel)==1 and i["shape"].tag==P+"sp" and shape_text(i["shape"])
                            and i["angle"]==0 and i["shape"].find(P+"spPr/"+A+"custGeom") is None)
            if editable_prose:
                box=(tx,ty,dw,dh)
                font_scale=min(stretch_y,stretch_x,1.30)
            else:
                box=(tx+(dw-pw*scale)/2+(old[0]-l)*scale,ty+(dh-ph*scale)/2+(old[1]-t)*scale,
                     old[2]*scale,old[3]*scale)
                font_scale=scale
            i["report"]["boundsEmu"]=_place(i["shape"],box,i["xf"])
            _typography(i["shape"],font,font_scale)


def _map_panels(items, choice, body, font):
    slots=[]
    for shape in _tree(choice.layout[1]):
        if ph_role(shape) in {"obj","pic","chart","tbl"}:
            slots.append(_layout_box(shape,choice))
    if len(slots)!=2 or not items:
        _content(items,body,font)
        return
    left,right=sorted(slots)
    if left[0]+left[2] > right[0] or left[1]+left[3] < right[1]:
        _content(items,body,font)
        return
    sx,sy,sw,sh=_union([i["visible"] for i in items])
    split=sx+sw/2
    columns=[[],[]]
    shared=[]
    for item in items:
        x,y,w,h=item["visible"]
        if x+w <= split+sw*.035: columns[0].append(item)
        elif x >= split-sw*.035: columns[1].append(item)
        else: shared.append(item)
    if not all(columns):
        _content(items,body,font)
        return
    top=body[1]
    bottom=body[1]+body[3]
    for item in shared:
        x,y,w,h=item["visible"]
        all_columns=columns[0]+columns[1]
        if y >= max(i["visible"][1]+i["visible"][3] for i in all_columns)-sh*.02:
            height=body[3]*h/sh
            bottom=min(bottom,body[1]+body[3]-height-body[3]*.018)
        elif y+h <= min(i["visible"][1] for i in all_columns)+sh*.02:
            top=max(top,body[1]+body[3]*h/sh+body[3]*.018)
        else:
            _content(items,body,font)
            return
    for item in shared:
        x,y,w,h=item["visible"]
        area=(body[0]+body[2]*(x-sx)/sw,body[1]+body[3]*(y-sy)/sh,
              body[2]*w/sw,body[3]*h/sh)
        _content([item],area,font)
    for slot,column in zip((left,right),columns):
        x=max(body[0],slot[0]); end=min(body[0]+body[2],slot[0]+slot[2])
        _content(column,(x,top,end-x,bottom-top),font)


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


def _credit(node, source, relations, inherited, local, box, colors, language, record, next_id):
    tree = _tree(node)
    entries=[]
    for part,shape,b in inherited:
        copied=deepcopy(shape)
        identity=copied.find(".//"+P+"cNvPr")
        identity.set("id",str(next_id))
        next_id+=1
        for elt in copied.iter():
            for attr, old in list(elt.attrib.items()):
                if attr.startswith("{"+R+"}"):
                    k,t,e=source.rels(part)[old]
                    rid="rIdPublisher"+str(next_id)+"_"+str(len(relations))
                    _rel(relations,rid,k,t if e else "/"+t,e)
                    elt.set(attr,rid)
        _resolve_colors(copied,colors)
        tree.insert(2,copied)
        entries.append((copied,b,None))
    entries += [(i["shape"],i["bounds"],i["report"]) for i in local]
    # The source locator links to the publisher. A source number field would
    # otherwise show the output slide number when PowerPoint refreshes fields.
    link_target=record.get("sourcePage")
    label=("原文第 %s 页" if language.startswith("zh") else "الصفحة الأصلية %s" if language.startswith("ar") else "Original page %s") % record["original_page"]
    rid=None
    if link_target:
        rid="rIdPublisherLocator"
        while any(r.get("Id")==rid for r in relations): rid+="a"
        _rel(relations,rid,R+"/hyperlink",link_target,True)
    numbered = [s for s,_,_ in entries if ph_role(s)=="sldNum"
                and shape_text(s).strip()==str(record["original_page"])
                and s.find(".//"+A+"hlinkClick") is None]
    number = numbered[0] if len(numbered)==1 else None
    if number is not None:
        identity=number.find(".//"+P+"cNvPr")
        identity.set("descr",label)
        if rid:
            identity.insert(0,ET.Element(A+"hlinkClick",{RID:rid,"tooltip":label}))
        entries.sort(key=lambda entry:entry[0] is number)
    x,y,w,h=box
    for shape,b,report in entries:
        if ph_role(shape)=="sldNum":
            for fld in shape.iter(A+"fld"):
                fld.tag=A+"r"; fld.attrib.clear()
                fld_props=fld.find(A+"pPr")
                if fld_props is not None: fld.remove(fld_props)
        ph=_placeholder(shape)
        if ph is not None: ph.getparent().remove(ph)
    # A footer line can contain a long detailed figure reference. Allocate by
    # text length, and retain the original aspect ratio of each publisher mark.
    weights=[max(.65,min(2.4,b[2]/max(1,b[3])*.20)) if s.tag==P+"pic" else
             max(.6,len(shape_text(s))*.09) for s,b,_ in entries]
    total=sum(weights)+(0 if number is not None else 2.5)
    cursor=x
    for (shape,b,report),weight in zip(entries,weights):
        segment=w*weight/total
        if shape.tag==P+"pic":
            scale=min(segment*.94/max(1,b[2]),h*.88/max(1,b[3]))
            dest=(cursor,y+(h-b[3]*scale)/2,b[2]*scale,b[3]*scale)
        else:
            dest=(cursor,y,segment*.98,h)
            _credit_style(shape,h,segment)
        placed=_place(shape,dest,_rect_transform(b))
        if report is not None: report["boundsEmu"]=placed
        cursor+=segment
    if number is not None:
        return label
    right=(round(cursor),y,round(x+w-cursor),h)
    locator=_shape(tree,"Source edition and original page",right,"FFFFFF",text=label,font=None,
                   size=max(7,min(11,int(h/12700*.67))),color="43494D",rtl=language.startswith("ar"),link=rid)
    locator.find(".//"+P+"cNvPr").set("id",str(next_id))
    props=locator.find(P+"spPr")
    props.replace(props.find(A+"solidFill"),ET.Element(A+"noFill"))
    return label


def _credit_style(shape,height,width):
    body=shape.find(P+"txBody")
    if body is None: return
    props=body.find(A+"bodyPr")
    for k in ("lIns","rIns","tIns","bIns"): props.set(k,"0")
    props.set("anchor","ctr")
    for child in list(props):
        if child.tag in {A+"spAutoFit",A+"normAutofit"}: props.remove(child)
    size=max(7,min(11,round(height/12700*.64),int(width/12700/max(1,len(shape_text(shape))*.48))))
    for item in body.iter():
        if item.tag in {A+"r",A+"fld"} and item.find(A+"rPr") is None: item.insert(0,ET.Element(A+"rPr"))
        if item.tag in {A+"rPr",A+"defRPr",A+"endParaRPr"}: item.set("sz",str(size*100))


def adapt_source(node, source, source_layout, source_master, source_theme, choice, target_theme,
                 template, prefix, relations, record, canvas, language, role):
    width,height=canvas
    lo,ma=source_layout[1],source_master[1]
    if not choice: raise ValueError("No compatible template role or content layout")
    if record.get("canvas_fit",{}).get("frame_limit"):
        raise ValueError(record["canvas_fit"]["frame_limit"])
    if node.find(P+"timing") is not None or any(k.get("Type","").endswith("/comments") for k in relations):
        raise ValueError("Publisher animations or anchored comments require the source layout")
    if any(s.tag not in DRAWINGS|META for s in _tree(node)):
        raise ValueError("Publisher drawing or ink has a separate coordinate system")
    fit = record["canvas_fit"]
    ow,oh = fit["original_emu"]
    factor = fit.get("scale",min(1.,width/ow,height/oh))
    inherited=_source_credit_shapes(source,node,source_layout,source_master,(height-oh*factor)/2,oh*factor)
    title=title_shape(node)
    if title is not None and not shape_text(title): title=None
    title_box,body_box,credit_box,reference=_regions(choice,width,height,title is not None,role)
    if title is not None:
        title_source=_bounds(_resolved_transform(title,lo,ma))
    colors=_source_colors(ma,lo,node,source_theme)
    theme_elements=(_parse(source.zip.read(source_theme["themePart"])).find(A+"themeElements")
                    if source_theme.get("themePart") else None)
    if any(n.tag.startswith("{http://schemas.openxmlformats.org/drawingml/2006/diagram}")
           for n in node.iter()) and source_theme.get("palette") != target_theme.get("palette"):
        raise ValueError("The publisher diagram needs its original theme")
    if any(True for _ in node.iter(A+"tableStyleId")) and source_theme.get("palette") != target_theme.get("palette"):
        raise ValueError("Publisher table style depends on its original theme palette")
    reports,items,local=[],[],[]
    tree=_tree(node)
    next_id=max(int(n.get("id")) for n in tree.iter(P+"cNvPr"))+1
    for shape in list(tree):
        if shape.tag in META: continue
        report={"shapeId":_id(shape)}
        reports.append(report)
        xf=_resolved_transform(shape,lo,ma)
        box=_bounds(xf)
        if shape is title:
            _title(shape,reference,choice,title_box)
            report.update(role="title",boundsEmu=list(title_box))
            continue
        angle=int(xf.get("rot","0"))
        visible=_visible(box,angle)
        if title is not None and _ornament(shape,title,visible,title_source):
            report.update(role="ornament",omitted=True)
            tree.remove(shape)
            continue
        role=ph_role(shape)
        if (shape.tag == P+"sp" and not shape_text(shape) and (role or "placeholder" in shape_name(shape).casefold())
                and not any(k.startswith("{"+R+"}") for n in shape.iter() for k in n.attrib)
                and not any(n.tag in {A+"solidFill",A+"gradFill",A+"pattFill",A+"blipFill",A+"custGeom"}
                            for n in shape.find(P+"spPr"))):
            # Empty editing prompts have no bearing on the evidence envelope.
            ph=_placeholder(shape)
            if ph is not None: ph.getparent().remove(ph)
            report.update(role="content",boundsEmu=_place(shape,body_box,xf))
            continue
        is_credit=(role in {"sldNum","ftr","hdr","dt"} or
                   re.match(r"^(source|credit|fuente|来源|来源于|المصدر)\s*[:：]",shape_text(shape),re.I))
        if theme_elements is not None:
            _resolve_drawing_styles(shape,theme_elements,colors)
        _resolve_colors(shape,colors)
        if not is_credit:
            ph=_placeholder(shape)
            if ph is not None: ph.getparent().remove(ph)
        result={"shape":shape,"report":report,"bounds":box,"visible":visible,"xf":xf,"angle":angle}
        report["role"]="credit" if is_credit else "content"
        (local if is_credit else items).append(result)
    _map_panels(items,choice,body_box,target_theme.get("minorLatin"))
    citation=_credit(node,source,relations,inherited,local,credit_box,colors,language,record,next_id)
    common=node.find(P+"cSld")
    bg=common.find(P+"bg")
    if bg is not None: common.remove(bg)
    override=node.find(P+"clrMapOvr")
    if override is not None: node.remove(override)
    node.set("showMasterSp","1")
    _import_artwork(node,choice,template,prefix,relations)
    if choice.shared_artwork: _import_artwork(node,choice,template,prefix,relations,overlays=choice.shared_artwork)
    return {"status":"adapted","titleRegionEmu":list(title_box) if title is not None else None,
            "contentRegionEmu":list(body_box),"creditRegionEmu":list(credit_box),"objects":reports,
            "inheritedCreditCount":len(inherited),"citation":citation,"citationHyperlink":bool(record.get("sourcePage")),
            "directArtwork":len(choice.artwork)+len(choice.shared_artwork)}
