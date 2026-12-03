"""Native source reassembly and original-to-output verification for Teams Studio."""
from __future__ import annotations

import hashlib
import re
from collections import Counter
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from lxml import etree as ET
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Pt

from .assembly import A, P, R, PRES, COMMENTS, _Source, _classic_comments, _dims, _parse, _xml, assemble_slides
from .providers.base import read_bounded
from .cover_text import cover_font_size
from .evidence_ingest import extract_pages
from .reuse_eligibility import native_page_rights_flags

DEFAULT_SIZE = (12192000, 6858000)
NOTE_SIZE = (6858000, 9144000)
MC = "{http://schemas.openxmlformats.org/markup-compatibility/2006}"
P14 = "{http://schemas.microsoft.com/office/powerpoint/2010/main}"
TRANSFORMS = (P+"spPr/"+A+"xfrm", P+"grpSpPr/"+A+"xfrm", P+"xfrm", P14+"xfrm")
EMU_PER_EIGHTH_POINT = 12700 / 8


def _canvas_shapes(container):
    """Choice and fallback drawings inherit the same slide or group coordinate space."""
    for shape in container:
        if shape.tag == MC+"AlternateContent":
            for branch in shape:
                yield from _canvas_shapes(branch)
        else:
            yield shape


def _scale_attributes(node, ratio, specification):
    for tag, attributes in specification.items():
        for element in node.iter(tag):
            for key in attributes:
                if element.get(key):
                    element.set(key, str(round(int(element.get(key)) * ratio)))


def _background_needs_original_canvas(source, page_number):
    """A canvas-relative picture or gradient may carry labels or a figure."""
    slide = source.select(page_number)
    owner = slide
    for next_kind in ("slideLayout","slideMaster","theme"):
        root = _parse(source.zip.read(owner))
        bg = root.find(P+"cSld/"+P+"bg")
        if bg is not None:
            explicit = bg.find(P+"bgPr")
            if explicit is not None:
                return explicit.find(A+"solidFill") is None and explicit.find(A+"noFill") is None
            ref = bg.find(P+"bgRef")
            if ref is None:
                return True
            # A theme style reference can itself be a photograph or gradient.
            master = owner
            for kind in (("slideLayout","slideMaster") if owner==slide else
                         ("slideMaster",) if root.tag==P+"sldLayout" else ()):
                master = next((p for t,p,e in source.rels(master).values() if t==R+"/"+kind and not e), None)
                if master is None:
                    return True
            theme = next((p for t,p,e in source.rels(master).values() if t==R+"/theme" and not e), None)
            if theme is None:
                return True
            theme_root = _parse(source.zip.read(theme))
            idx = int(ref.get("idx","0"))
            if idx == 0:
                return False
            style = "bgFillStyleLst" if idx>=1001 else "fillStyleLst"
            index = idx-1001 if idx>=1001 else idx-1
            fills = theme_root.find(A+"themeElements/"+A+"fmtScheme/"+A+style)
            return fills is None or index>=len(fills) or fills[index].tag not in {A+"solidFill",A+"noFill"}
        owner = next((part for typ,part,ext in source.rels(owner).values() if typ==R+"/"+next_kind and not ext),None)
        if owner is None:
            break
    return False


def fit_canvas(path, fitted, size, *, template=False):
    """Fit each original master/layout/slide to a common canvas using a uniform scale."""
    with ZipFile(path) as original:
        if template:
            from .templating import _TemplateZip
            src = _Source(_TemplateZip(original))
        else:
            src = _Source(original)
        width, height = _dims(src.root.find(P+"sldSz"))
        if (width,height) == size and _dims(src.root.find(P+"notesSz")) == NOTE_SIZE:
            return path
        scale = min(size[0]/width, size[1]/height)
        if not template:
            scale = min(1.0, scale)
        dx, dy = (size[0]-width*scale)/2, (size[1]-height*scale)/2
        with ZipFile(fitted,"w",compression=ZIP_DEFLATED) as target:
            for name in original.namelist():
                data = original.read(name)
                if name == PRES:
                    for tag, dims in (("sldSz",size),("notesSz",NOTE_SIZE)):
                        elem = src.root.find(P+tag)
                        elem.set("cx",str(dims[0]))
                        elem.set("cy",str(dims[1]))
                        elem.attrib.pop("type",None)
                    data = _xml(src.root)
                elif src.overrides.get(name, src.defaults.get(name.rsplit(".", 1)[-1].lower())) == COMMENTS:
                    # The intermediate package still has every source page. Leave unsupported
                    # comments for the selected-page validator, including any on unused pages.
                    try:
                        comments = _classic_comments(data)
                    except (ValueError, ET.XMLSyntaxError):
                        pass
                    else:
                        for pos in comments.iter(P+"pos"):
                            for axis, shift in (("x", dx), ("y", dy)):
                                # Desktop PowerPoint stores classic anchors in eighths of a point.
                                pos.set(axis, str(round(int(pos.get(axis))*scale + shift/EMU_PER_EIGHTH_POINT)))
                        data = _xml(comments)
                elif name.endswith(".xml") and any(name.startswith("ppt/"+d+"/") for d in ("slides","slideLayouts","slideMasters")):
                    node = _parse(data)
                    tree = node.find(P+"cSld/"+P+"spTree")
                    if tree is None:
                        target.writestr(name,data)
                        continue
                    for shape in _canvas_shapes(tree):
                        if shape.tag in {P+"nvGrpSpPr",P+"grpSpPr",P+"extLst"}:
                            continue
                        for xp in TRANSFORMS:
                            xf = shape.find(xp)
                            if xf is None:
                                continue
                            for tag, keys, shifts in (("off",("x","y"),(dx,dy)),("ext",("cx","cy"),(0,0))):
                                part=xf.find(A+tag)
                                if part is not None:
                                    for key,shift in zip(keys,shifts):
                                        part.set(key,str(round(int(part.attrib[key])*scale+shift)))
                        if scale != 1 and shape.tag != P+"grpSp":
                            _scale_attributes(shape,scale,{
                                A+"rPr":("sz",), A+"defRPr":("sz",), A+"endParaRPr":("sz",), A+"ln":("w",),
                                A+"bodyPr":("lIns","rIns","bIns","tIns"), A+"gridCol":("w",), A+"tr":("h",)})
                    styles=node.find(P+"txStyles")
                    if styles is not None and scale != 1:
                        _scale_attributes(styles,scale,{A+"defRPr":("sz",)})
                    data = _xml(node)
                target.writestr(name,data)
    return fitted


def _ink_anchors(source, part, tree):
    width,height = _dims(source.root.find(P+"sldSz"))
    rels = source.rels(part)
    anchors = []
    for ink in tree.iter(P+"contentPart"):
        ref = rels.get(ink.get("{"+R+"}id"))
        if not ref or ref[2] or source.mime(ref[1]) != "application/inkml+xml":
            continue
        digest = hashlib.sha256(source.zip.read(ref[1])).hexdigest()
        origin = (0,0) if any(parent.tag==P+"grpSp" for parent in ink.iterancestors()) else (width/2,height/2)
        geometries = [("ink",ink.find(P14+"xfrm"))]
        alternate = next((p for p in ink.iterancestors() if p.tag==MC+"AlternateContent"),None)
        if alternate is not None:
            fallback = alternate.find(MC+"Fallback")
            if fallback is not None:
                for shape in _canvas_shapes(fallback):
                    for xp in TRANSFORMS:
                        xf = shape.find(xp)
                        if xf is not None:
                            geometries.append(("ink fallback", xf))
        for label,xf in geometries:
            if xf is None:
                continue
            off, ext = xf.find(A+"off"), xf.find(A+"ext")
            if off is not None and ext is not None:
                anchors.append(((digest,label), (int(off.get("x"))-origin[0],int(off.get("y"))-origin[1],
                                                 int(ext.get("cx")),int(ext.get("cy")))))
    return sorted(anchors)


def inventory(path, number):
    """Fingerprint editable scientific payloads independently of output part names."""
    with ZipFile(path) as archive:
        src = _Source(archive)
        part = src.select(number)
        root = _parse(archive.read(part))
        tree = root.find(P+"cSld/"+P+"spTree")
        if tree is None:
            raise ValueError("Native slide has no shape tree")
        items = Counter()
        for tag in ("pic","graphicFrame","grpSp","cxnSp"):
            items[("shape",tag)] = len(list(tree.iter(P+tag)))
        for shape in tree.iter(P+"sp"):
            text = tuple(t.text for t in shape.iter(A+"t") if t.text)
            if text:
                items[("text_shape",text)] += 1
        for table in tree.iter(A+"tbl"):
            cells=tuple(tuple(tuple(t.text or "" for t in cell.iter(A+"t")) for cell in row.findall(A+"tc"))
                        for row in table.findall(A+"tr"))
            items[("table",cells)] += 1
        for e in tree.iter(A+"srcRect"):
            items[("crop",tuple(sorted(e.attrib.items())))] += 1
        for color in tree.iter(A+"srgbClr"):
            items[("direct_color",color.get("val"))] += 1
        notes = []
        anchors = _ink_anchors(src,part,tree)
        visited = set()
        def dependencies(owner):
            for rel, target, external in src.rels(owner).values():
                kind = rel.rsplit("/",1)[-1]
                if external:
                    items[(kind, target)] += 1
                elif rel == R+"/comments" and src.mime(target) == COMMENTS:
                    authors = src.comment_authors()
                    width, height = _dims(src.root.find(P+"sldSz"))
                    for comment in _classic_comments(archive.read(target)):
                        author = authors.get(comment.attrib.pop("authorId"))
                        if author is None:
                            raise ValueError("Missing selected comment author.")
                        identity = tuple(sorted((k, v) for k, v in author.attrib.items() if k != "id"))
                        pos = comment.find(P+"pos")
                        # Anchors remain at the same offset from the center when Studio
                        # grows the canvas. PowerPoint rounds each to an eighth of a point.
                        origin = (width / (2*EMU_PER_EIGHTH_POINT), height / (2*EMU_PER_EIGHTH_POINT))
                        point = tuple(int(pos.get(k))-center for k, center in zip(("x", "y"), origin))
                        comment.remove(pos)
                        digest = hashlib.sha256(ET.tostring(comment, method="c14n", exclusive=True)).hexdigest()
                        items[("comment", digest, identity)] += 1
                        anchors.append(((digest, "comment", identity), point))
                elif kind == "notesSlide":
                    note = _parse(archive.read(target))
                    for shape in note.iter(P+"sp"):
                        ph=shape.find(P+"nvSpPr/"+P+"nvPr/"+P+"ph")
                        if ph is None or ph.get("type")=="body":
                            notes.extend(t.text for t in shape.iter(A+"t") if t.text)
                elif not external and kind not in {"slide","slideLayout","slideMaster","notesMaster"} and target not in visited:
                    visited.add(target)
                    blob=archive.read(target)
                    if target.endswith(".xml"):
                        from lxml import etree
                        blob=etree.tostring(_parse(blob),method="c14n",exclusive=True)
                    items[(kind, hashlib.sha256(blob).hexdigest())] += 1
                    dependencies(target)
        dependencies(part)
    return items, notes, sorted(anchors)


def verify_native(original, output, position):
    expected, notes, anchors = original
    actual, final_notes, final_anchors = inventory(output,position)
    missing = expected - actual
    if missing:
        raise ValueError("Native slide payload changed: " + ", ".join(sorted({key[0] for key in missing})))
    if len(anchors)!=len(final_anchors) or any(
            name!=other or any(abs(u-v)>1 for u,v in zip(bounds,final))
            for (name,bounds),(other,final) in zip(anchors,final_anchors)):
        raise ValueError("Native ink drawing, fallback or comment changed position.")
    remaining = iter(final_notes)
    if any(not any(value == excerpt for value in remaining) for excerpt in notes):
        raise ValueError("Original speaker notes changed")
    return {"verified":True,"original_text_shapes":sum(v for k,v in expected.items() if k[0]=="text_shape"),
            "tables":sum(v for k,v in expected.items() if k[0]=="table"),
            "charts":sum(v for k,v in expected.items() if k[0]=="chart"),
            "images":sum(v for k,v in expected.items() if k[0]=="image"),
            "embedded_workbooks":sum(v for k,v in expected.items() if k[0]=="package"),
            "ink_and_fallback_anchors":sum(name[1] != "comment" for name, _ in anchors),
            "groups":expected[("shape","grpSp")],"original_notes_runs":len(notes)}


def _cover(path, topic, audience, language, size, *, original_design=True):
    deck=Presentation()
    deck.slide_width, deck.slide_height=size
    page=deck.slides.add_slide(deck.slide_layouts[0])
    width, height = size
    if original_design:
        # Some preview engines apply the stock subtitle layout tint even to
        # explicitly colored runs. This layout belongs only to the generated cover.
        subtitle_layout = page.slide_layout.placeholders.get(idx=1)
        for tint in subtitle_layout._element.xpath("./p:txBody/a:lstStyle//a:tint"):
            tint.getparent().remove(tint)
    title_box = (.12, .43, 42) if original_design else (.19, .45, 40)
    audience_box = (.58, .22, 21) if original_design else (.68, .16, 20)
    for shape, text, (top, box_height, preferred) in (
            (page.shapes.title, topic, title_box), (page.placeholders[1], audience, audience_box)):
        is_title = shape.shape_id == page.shapes.title.shape_id
        shape.width, shape.height = round(width*(.73 if original_design else .85)), round(height*box_height)
        inset = round(width*.075)
        shape.left = width-shape.width-inset if original_design and language.startswith("ar") else inset
        shape.top = round(height*top)
        shape.text = text
        shape.text_frame.word_wrap = True
        shape.text_frame.vertical_anchor = MSO_ANCHOR.BOTTOM if original_design and is_title else MSO_ANCHOR.TOP
        size_pt = cover_font_size(text, shape.width, shape.height, preferred)
        for para in shape.text_frame.paragraphs:
            if original_design:
                para.alignment = PP_ALIGN.LEFT
            if language.lower().startswith("ar") or re.search(r"[\u0600-\u06ff]", para.text):
                props=para._p.get_or_add_pPr()
                props.set("rtl","1")
                props.set("algn","r")
            for run in para.runs:
                run.font.size = Pt(size_pt)
                if original_design:
                    run.font.bold = is_title
                    run.font.color.rgb = RGBColor.from_string("173E47" if is_title else "45585B")
    deck.save(path)


def build_native(evidence, rows, cards, topic, settings, work, output, size=DEFAULT_SIZE, *, template_frame=False,
                 layout_sources=None):
    paths, snapshots, fingerprints, records, picks, originals = {}, {}, [], [], [], {}
    requested_size=size
    dimensions={}
    background_limits = set()
    for row in rows:
        source=row["deck_id"]
        if row["format"]!="pptx":
            raise ValueError("Complete native slide reuse requires a PPTX original. Use explicit reconstruction for PDF excerpts.")
        if source not in snapshots:
            with evidence.open_source(source) as original:
                data=read_bounded(original)
            if hashlib.sha256(data).hexdigest()!=row["source_hash"]:
                raise ValueError("Original source SHA-256 mismatch")
            source_folder=work/f"source-{len(snapshots)+1}"
            source_folder.mkdir()
            snapshot=source_folder/"original.pptx"
            snapshot.write_bytes(data)
            snapshots[source]=snapshot
            with ZipFile(snapshot) as archive:
                package = _Source(archive)
                dimensions[source]=_dims(package.root.find(P+"sldSz"))
                if template_frame:
                    for selected in rows:
                        if selected["deck_id"]==source and _background_needs_original_canvas(package, selected["slide_number"]):
                            background_limits.add((source,selected["slide_number"]))
            width,height=dimensions[source]
            size=max(size[0],width),max(size[1],height)
            original_pages=extract_pages(snapshot,source,expected_sha256=row["source_hash"],
                                         page_numbers=[r["slide_number"] for r in rows if r["deck_id"]==source])
            originals[source]={p["page_number"]:p for p in original_pages}
    if background_limits:
        # A larger uploaded design alone must never stretch a publisher's
        # full-page picture relative to its editable foreground annotations.
        size = tuple(max(s[axis] for s in dimensions.values()) for axis in (0,1))
        if any(dimensions[source]!=size for source,_ in background_limits):
            raise ValueError("These source sizes would stretch a publisher background relative to its annotations. "
                             "This template cannot preserve the complete pages on a single canvas.")
    elif template_frame:
        # Reserve top and bottom margins without shrinking scientific objects. Keep
        # the uploaded design's aspect ratio when original canvases differ.
        from .template_frame import framed_canvas
        size = framed_canvas(requested_size, dimensions.values())
    for source,path in snapshots.items():
        paths[source]=fit_canvas(path,path.parent/"fit.pptx",size)
    has_cover = settings["count"] >= 2
    if has_cover:
        cover=work/"cover.pptx"
        _cover(cover,topic,settings["audience"],settings["language"],size,original_design=not template_frame)
        picks.append((fit_canvas(cover,work/"cover-fit.pptx",size),1))
        records.append({"kind":"cover","outputSlide":1,"title":topic,"source_id":None,
                        "assemblyMode":"generated cover","role":"cover"})
    for row,card in zip(rows,cards,strict=True):
        source=row["deck_id"]
        n=row["slide_number"]
        actual=evidence._row(originals[source][n],row["preferred"],row["query"],native=True)
        if any(actual[k]!=row[k] for k in ("slide_id","source_hash","claims","title","title_reference")):
            raise ValueError("Original-page identity, title or selected source passages changed.")
        meta=evidence.sources[source]
        release=evidence.release_decision(source,n)
        page=originals[source][n]
        with ZipFile(snapshots[source]) as archive:
            page["rights_flags"]=native_page_rights_flags(_Source(archive),n,catalog_row=meta)
        rights=evidence.current_rights(source,n,page)
        if (not rights["permitted"] or (release is not None and not release["nativeReuse"])
                or not row.get("reuse_eligibility",{}).get("nativeReuse")):
            raise ValueError("Whole-slide reuse could not be verified for this original page.")
        fingerprints.append(inventory(snapshots[source],n))
        picks.append((paths[source],n))
        if layout_sources is not None:
            layout_sources[len(picks)] = (snapshots[source], n)
        records.append({"kind":"source_slide","outputSlide":len(picks),"page_id":row["slide_id"],
                        "source_id":source,"source_sha256":row["source_hash"],"original_page":n,
                        "sourcePage":row["source_url"],"deckTitle":row["deck_title"],"slideNumber":n,
                        "slideId":row["slide_id"],"sourceHash":row["source_hash"],"title":row["title"],
                        "claims":row["claims"],"visual":None,"sourceLanguage":row["language"],"issued":row["issued"],
                        "title_reference":row.get("title_reference"),"reuse_eligibility":row["reuse_eligibility"],
                        "assemblyMode":"complete original slide","presenterNote":card["notes"],
                        "role":row.get("role","content"),"selection_reason":row["reason"],
                        "canvas_fit":{"original_emu":list(dimensions[source]),"output_emu":list(size),"scale":1.0},
                        "dependency_page_ids":row.get("dependency_page_ids",[])})
        if (source,n) in background_limits:
            records[-1]["canvas_fit"]["frame_limit"]="Canvas-dependent publisher background"
        elif background_limits:
            records[-1]["canvas_fit"]["canvas_limit"]="Another selected page requires its original background proportions"
    warnings=assemble_slides(picks,output,native_reuse=True)["warnings"]
    if requested_size!=size and not background_limits:
        warnings.append("The common canvas was enlarged to preserve original text, chart and group sizes and prevent paragraph reflow.")
    if background_limits:
        warnings.append("Extra template margins were omitted because a selected publisher background depends on the slide dimensions.")
    # Add provenance to notes without modifying any publisher slide/chart XML.
    deck=Presentation(output)
    for pos,record in enumerate(records):
        if record["kind"]=="cover":
            continue
        frame=deck.slides[pos].notes_slide.notes_text_frame
        rights=record["reuse_eligibility"]
        credit=" · ".join(dict.fromkeys(v for v in rights["attribution"].values() if v))
        for value in (record["presenterNote"],record["deckTitle"]+" · Original page "+str(record["original_page"]),
                      record["sourcePage"],record["source_sha256"],record["page_id"],credit,rights["sourceNotice"],
                      rights["rightsNotice"],rights["licenseUrl"],rights.get("approvalReference"),
                      "Reassembled for this presentation with canvas fitting and source notes. Template decisions are recorded in the QA report."):
            if value:
                p=frame.add_paragraph()
                p.text=value
                if value in (record["sourcePage"],rights["licenseUrl"]):
                    p.runs[0].hyperlink.address=value
        for claim in record["claims"]:
            for ref in claim["references"]:
                frame.add_paragraph().text=f"{ref['object_id']} · {ref['field']} [{ref['start']}:{ref['end']}] · {ref['excerpt']}"
    deck.save(output)
    for origin,record in zip(fingerprints,records[int(has_cover):],strict=True):
        record["native_integrity"]=verify_native(origin,output,record["outputSlide"])
    return records,warnings,fingerprints
