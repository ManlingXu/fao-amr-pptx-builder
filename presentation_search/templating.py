"""Apply an uploaded master/layout design while retaining editable slide objects.

The role-aware path follows layout relationships and can transfer a small set of
verified direct design elements from example slides. Scientific slides with
design dependencies retain their source formatting on a common canvas.
"""
from __future__ import annotations

import io
import os
import posixpath
import re
import tempfile
import unicodedata
from contextlib import ExitStack
from copy import deepcopy
from pathlib import Path
from zipfile import BadZipFile, ZIP_DEFLATED, ZipFile

from lxml import etree as ET

from .assembly import (
    A, CT, MAIN, P, PRES, R, REL, RID, _Draft, _Source, _dims, _parse,
    _read_rels, _relations, _rel, _rels_name, _xml,
)
from .cover_text import cover_font_size
from .template_profile import ROLES, direct_bounds, marginal_artwork, profile_design, public_profile, shape_name, title_shape

POTX_MAIN = "application/vnd.openxmlformats-officedocument.presentationml.template.main+xml"
NOTICE = (
    "The template supplies master, layout, theme and page size. Check per-slide outcomes, "
    "text fit and layout in PowerPoint."
)
SAMPLES = "Example slide text and scientific objects are excluded. Role-aware exports can use identified title styling, solid backgrounds and vetted marginal artwork."


class _TemplateZip:
    """Normalize only a standard POTX's main type for the guarded source reader."""
    def __init__(self, archive):
        self.archive = archive

    def namelist(self):
        return self.archive.namelist()

    def infolist(self):
        return self.archive.infolist()

    def read(self, name):
        data = self.archive.read(name)
        if name == "[Content_Types].xml":
            node = _parse(data)
            for item in node:
                if item.get("PartName") == "/" + PRES and item.get("ContentType") == POTX_MAIN:
                    item.set("ContentType", MAIN)
            return _xml(node)
        return data


def _open_template(stack, path):
    path = Path(path)
    if path.suffix.lower() not in {".pptx", ".potx"}:
        raise ValueError("Upload a standard .pptx or .potx PowerPoint template.")
    archive = stack.enter_context(ZipFile(path))
    # _Source reuses the assembler's package, macro, DTD and size guards.
    source = _Source(_TemplateZip(archive))
    return source


def _layouts(source):
    result = []
    for master in source.root.findall(P + "sldMasterIdLst/" + P + "sldMasterId"):
        kind, part, external = source.manifest[master.get(RID)]
        if external or kind != R + "/slideMaster":
            raise ValueError("Invalid template master relationship.")
        node = _parse(source.zip.read(part))
        if node.tag != P + "sldMaster":
            raise ValueError("Invalid template master.")
        rels = source.rels(part)
        for entry in node.findall(P + "sldLayoutIdLst/" + P + "sldLayoutId"):
            kind, layout, external = rels[entry.get(RID)]
            if external or kind != R + "/slideLayout":
                raise ValueError("Invalid template layout relationship.")
            layout_node = _parse(source.zip.read(layout))
            if layout_node.tag != P + "sldLayout":
                raise ValueError("Invalid template layout.")
            result.append((layout, layout_node, part, node))
    if not result:
        raise ValueError("The template needs at least one slide master and layout.")
    return result


def _master_themes(source, layouts):
    results = []
    for master in dict.fromkeys(item[2] for item in layouts):
        for kind, part, external in source.rels(master).values():
            if kind != R+"/theme" or external:
                continue
            theme = _parse(source.zip.read(part)).find(A+"themeElements")
            if theme is None:
                continue
            colors = theme.find(A+"clrScheme")
            palette = {}
            for entry in colors if colors is not None else ():
                if len(entry) == 1 and entry[0].tag in {A+"srgbClr", A+"sysClr"}:
                    rgb = entry[0].get("lastClr") or entry[0].get("val", "")
                    if re.fullmatch(r"[a-fA-F0-9]{6}", rgb):
                        palette[ET.QName(entry).localname] = rgb.upper()
            fonts = {}
            for category in ("major", "minor"):
                latin = theme.find(A+"fontScheme/"+A+category+"Font/"+A+"latin")
                fonts[category+"Latin"] = latin.get("typeface") if latin is not None else None
            results.append({"masterPart":master, "themePart":part, "palette":palette, **fonts})
    return results


def inspect_template(path: Path) -> dict:
    """Validate a template's design graph and return safe display metadata."""
    try:
        with ExitStack() as stack:
            source = _open_template(stack, path)
            layouts = _layouts(source)
            width, height = _dims(source.root.find(P + "sldSz"))
            source.layouts.update(item[0] for item in layouts)
            # Copy the design graph to exercise exactly the same allowlist as drafts.
            with ZipFile(io.BytesIO(), "w", compression=ZIP_DEFLATED) as sink:
                draft = _Draft(sink)
                for part, *_ in layouts:
                    draft.copy(source, part)
            names = [node.find(P + "cSld").get("name", node.get("type", "Layout"))
                     for _, node, _, _ in layouts]
            profile = public_profile(profile_design(source, layouts))
            return {"slideWidth": width, "slideHeight": height, "layoutNames": names, "profile": profile,
                    "themes": _master_themes(source, layouts),
                    "warnings": sorted({NOTICE, SAMPLES, *draft.warnings})}
    except (BadZipFile, ET.XMLSyntaxError, KeyError, TypeError, AttributeError,
            OSError, RuntimeError, EOFError) as exc:
        raise ValueError("The PowerPoint template is invalid or unsupported.") from exc


def _placeholder(shape):
    return shape.find(".//" + P + "ph")


def _role(shape):
    ph = _placeholder(shape)
    return ph.get("type", "obj") if ph is not None else None


def _tree(node):
    return node.find(P + "cSld/" + P + "spTree")


def _shape_transform(shape):
    for path in (P + "spPr/" + A + "xfrm", P + "xfrm", P + "grpSpPr/" + A + "xfrm"):
        node = shape.find(path)
        if node is not None:
            return node
    return None


def _inherited_shape(shape, layout, master):
    ph = _placeholder(shape)
    if ph is None:
        return []
    idx, role = ph.get("idx", "0"), ph.get("type", "obj")
    inherited = []
    for node in (layout, master):
        candidates = list(_tree(node))
        match = next((s for s in candidates if _placeholder(s) is not None
                      and _placeholder(s).get("idx", "0") == idx), None)
        if node is master:
            match = next((s for s in candidates if _role(s) == role), match)
        if match is not None:
            inherited.append(match)
    return inherited


def _resolved_transform(shape, layout, master):
    result = _shape_transform(shape)
    result = deepcopy(result) if result is not None else ET.Element(A + "xfrm")
    for candidate in _inherited_shape(shape, layout, master):
        transform = _shape_transform(candidate)
        if transform is not None:
            for tag in ("off", "ext"):
                if result.find(A + tag) is None and transform.find(A + tag) is not None:
                    result.append(deepcopy(transform.find(A + tag)))
    if result.find(A + "off") is None or result.find(A + "ext") is None:
        raise ValueError("A source object has unsupported inherited geometry.")
    return result


def _bounds(transform):
    off, ext = transform.find(A + "off"), transform.find(A + "ext")
    return tuple(int(off.get(k)) for k in ("x", "y")) + tuple(int(ext.get(k)) for k in ("cx", "cy"))


def _set_transform(shape, transform):
    if shape.tag in {P + "sp", P + "pic", P + "cxnSp"}:
        parent = shape.find(P + "spPr")
        tag = A + "xfrm"
    elif shape.tag == P + "grpSp":
        parent = shape.find(P + "grpSpPr")
        tag = A + "xfrm"
    elif shape.tag == P + "graphicFrame":
        old = shape.find(P + "xfrm")
        if old is not None:
            shape.remove(old)
        transform.tag = P + "xfrm"
        shape.insert(1, transform)
        return
    else:
        raise ValueError("A source slide contains an unsupported drawing object.")
    if parent is None:
        raise ValueError("A source object is missing its shape properties.")
    old = parent.find(tag)
    if old is not None:
        parent.remove(old)
    transform.tag = tag
    parent.insert(0, transform)


def _rect_transform(bounds):
    x, y, width, height = bounds
    transform = ET.Element(A + "xfrm")
    ET.SubElement(transform, A + "off", x=str(x), y=str(y))
    ET.SubElement(transform, A + "ext", cx=str(width), cy=str(height))
    return transform


def _select_layout(layouts, source_type, has_title):
    preferred = ([source_type, "obj", "tx", "titleOnly", "blank"] if has_title else ["blank", "obj", "tx"])
    for kind in preferred:
        matching = [item for item in layouts if item[1].get("type") == kind]
        if matching:
            return matching[0]
    return layouts[0]


def _layout_name(layout):
    node = layout[1]
    return node.find(P + "cSld").get("name", node.get("type", "Layout"))


def _resolve_layout_overrides(layouts, slide_count, overrides):
    if not overrides:
        return {}
    resolved = {}
    for slide_number, layout_name in overrides.items():
        if not isinstance(slide_number, int) or not 1 <= slide_number <= slide_count:
            raise ValueError(f"Template layout override has invalid slide number {slide_number}.")
        matches = [layout for layout in layouts if _layout_name(layout) == layout_name]
        if not matches:
            raise ValueError(f"Template layout '{layout_name}' was not found.")
        if len(matches) > 1:
            raise ValueError(f"Template layout '{layout_name}' is ambiguous.")
        resolved[slide_number] = matches[0]
    return resolved


def _content_area(layout, master, width, height, has_title):
    candidates = []
    for shape in _tree(layout):
        if _role(shape) in {"body", "obj", "subTitle"}:
            try:
                candidates.append(_bounds(_resolved_transform(shape, layout, master)))
            except ValueError:
                continue
    candidates = [b for b in candidates if b[2] > 0 and b[3] > 0]
    if candidates:
        x1 = min(bounds[0] for bounds in candidates)
        y1 = min(bounds[1] for bounds in candidates)
        x2 = max(bounds[0] + bounds[2] for bounds in candidates)
        y2 = max(bounds[1] + bounds[3] for bounds in candidates)
        return x1, y1, x2 - x1, y2 - y1
    return (round(width * .05), round(height * (.20 if has_title else .08)),
            round(width * .90), round(height * (.70 if has_title else .84)))


def _restyle_slide(
    slide,
    source_layout,
    source_master,
    target_layout,
    target_master,
    source_width,
    source_height,
    width,
    height,
):
    # Shape animation timing depends on grouping and needs a dedicated converter.
    if slide.find(P + "timing") is not None:
        raise ValueError("Template replacement does not support animated source slides.")
    tree = _tree(slide)
    target_title = next((s for s in _tree(target_layout) if _role(s) in {"title", "ctrTitle"}), None)
    title_shape = next((s for s in tree if _role(s) in {"title", "ctrTitle"}), None)
    preserve_title = title_shape is not None and target_title is not None
    content = []
    for shape in list(tree):
        if shape.tag in {P + "nvGrpSpPr", P + "grpSpPr", P + "extLst"}:
            continue
        ph = _placeholder(shape)
        role = _role(shape)
        # The target template owns page numbering, while empty metadata
        # placeholders are only authoring prompts. Filled source headers,
        # footers and dates can contain citations or legal notices, so retain
        # them outside the reflowed content group at the same relative page
        # position.
        if ph is not None and role == "sldNum":
            tree.remove(shape)
            continue
        if ph is not None and role in {"dt", "date", "ftr", "footer", "hdr", "header"}:
            has_value = (
                any((text.text or "").strip() for text in shape.iter(A + "t"))
                or any(key.startswith("{" + R + "}") for node in shape.iter() for key in node.attrib)
            )
            if not has_value:
                tree.remove(shape)
                continue
            transform = _resolved_transform(shape, source_layout, source_master)
            x, y, shape_width, shape_height = _bounds(transform)
            scaled = deepcopy(transform)
            off, ext = scaled.find(A + "off"), scaled.find(A + "ext")
            off.set("x", str(round(x * width / source_width)))
            off.set("y", str(round(y * height / source_height)))
            ext.set("cx", str(round(shape_width * width / source_width)))
            ext.set("cy", str(round(shape_height * height / source_height)))
            _set_transform(shape, scaled)
            ph.getparent().remove(ph)
            continue
        # Empty placeholders are authoring prompts, not user content.
        if (shape.tag == P + "sp" and ph is not None
                and not any((t.text or "").strip() for t in shape.iter(A + "t"))
                and not any(k.startswith("{" + R + "}") for n in shape.iter() for k in n.attrib)
                and all(n.tag == A + "xfrm" for n in shape.find(P + "spPr"))):
            tree.remove(shape)
            continue
        transform = _resolved_transform(shape, source_layout, source_master)
        if preserve_title and shape is title_shape:
            target_transform = _resolved_transform(target_title, target_layout, target_master)
            _set_transform(shape, target_transform)
            ph.attrib.clear()
            ph.attrib.update(_placeholder(target_title).attrib)
            continue
        _set_transform(shape, transform)
        if ph is not None:
            ph.getparent().remove(ph)
        content.append((shape, _bounds(transform)))
    if content:
        x1 = min(b[0] for _, b in content)
        y1 = min(b[1] for _, b in content)
        x2 = max(b[0] + max(1, b[2]) for _, b in content)
        y2 = max(b[1] + max(1, b[3]) for _, b in content)
        bx, by, bw, bh = _content_area(target_layout, target_master, width, height, preserve_title)
        scale = min(bw / (x2 - x1), bh / (y2 - y1))
        # Do not enlarge small content beyond its original size just to fill space.
        scale = min(scale, 1.0)
        outw, outh = max(1, round((x2 - x1) * scale)), max(1, round((y2 - y1) * scale))
        ids = [int(n.get("id")) for n in slide.iter(P + "cNvPr")]
        group = ET.Element(P + "grpSp")
        nv = ET.SubElement(group, P + "nvGrpSpPr")
        ET.SubElement(nv, P + "cNvPr", id=str(max(ids, default=0) + 1), name="Template content")
        ET.SubElement(nv, P + "cNvGrpSpPr")
        ET.SubElement(nv, P + "nvPr")
        props = ET.SubElement(group, P + "grpSpPr")
        xfrm = _rect_transform((bx + (bw - outw) // 2, by + (bh - outh) // 2, outw, outh))
        ET.SubElement(xfrm, A + "chOff", x=str(x1), y=str(y1))
        ET.SubElement(xfrm, A + "chExt", cx=str(x2 - x1), cy=str(y2 - y1))
        props.append(xfrm)
        for shape, _ in content:
            group.append(shape)
        ext = tree.find(P + "extLst")
        tree.insert(tree.index(ext) if ext is not None else len(tree), group)
    common = slide.find(P + "cSld")
    background = common.find(P + "bg")
    if background is not None:
        common.remove(background)
    override = slide.find(P + "clrMapOvr")
    if override is not None:
        slide.remove(override)
    # Explicitly enable target master artwork even if the source hid its own.
    slide.set("showMasterSp", "1")


def _preserve_reason(slide, layout, master):
    if slide.find(P+"timing") is not None:
        return "animated content"
    if slide.find(P+"cSld/"+P+"bg") is not None:
        return "source background"
    if any(shape.tag in {P+"graphicFrame", P+"grpSp", P+"pic", P+"cxnSp"} for shape in _tree(slide)):
        return "native charts, tables, pictures, diagrams or grouped drawing"
    if any(shape.tag in {P+"sp", P+"pic", P+"graphicFrame", P+"grpSp", P+"cxnSp"} and _placeholder(shape) is None
           for parent in (layout, master) for shape in _tree(parent)):
        return "source master/layout artwork or attribution"
    for shape in _tree(slide):
        if _role(shape) in {"ftr", "footer", "hdr", "header"} and any((n.text or "").strip() for n in shape.iter(A+"t")):
            return "source header, footer or attribution"
        if shape.tag == P+"sp" and shape.find(P+"spPr/"+A+"prstGeom") is not None:
            return "source drawing geometry"
        if any(n.tag in {A+"schemeClr", A+"fillRef", A+"lnRef", A+"effectRef"} for n in shape.iter()):
            return "theme-dependent source styling"
    return None


def _write_role_title(shape, original, target, text):
    """Keep the source shape ID and one editable title; no sample text, fields or links."""
    if shape is None:
        raise ValueError("The generated cover needs a native title placeholder to receive the requested title.")
    if target is not None:
        transform = _shape_transform(target)
        if transform is not None and transform.find(A+"off") is not None and transform.find(A+"ext") is not None:
            _set_transform(shape, deepcopy(transform))
    body = shape.find(P+"txBody")
    if body is None:
        raise ValueError("The generated cover is missing its native title text body.")
    for child in list(body):
        body.remove(child)
    sample = target.find(P+"txBody") if target is not None else None
    source_body = original.find(P+"txBody")
    reference = sample if sample is not None else source_body
    body_props = reference.find(A+"bodyPr")
    # Only scalar body/text/paragraph formatting can cross the example boundary.
    bp = ET.SubElement(body, A+"bodyPr")
    if body_props is not None:
        for attr in ("wrap", "anchor", "anchorCtr", "lIns", "tIns", "rIns", "bIns", "vert"):
            if attr in body_props.attrib:
                bp.set(attr, body_props.get(attr))
    bp.set("wrap", "square")
    bp.set("anchor", "t")
    ET.SubElement(body, A+"lstStyle")
    old_p = reference.find(A+"p")
    old_run = old_p.find(A+"r/"+A+"rPr") if old_p is not None else None
    authored_paragraphs = source_body.findall(A+"p")
    for i, line in enumerate(text.split("\n")):
        paragraph = ET.SubElement(body, A+"p")
        old_props = old_p.find(A+"pPr") if old_p is not None else None
        attrs = {}
        if old_props is not None:
            attrs = {key:old_props.get(key) for key in ("algn", "rtl", "fontAlgn") if key in old_props.attrib}
        authored = authored_paragraphs[min(i,len(authored_paragraphs)-1)] if authored_paragraphs else None
        authored_props = authored.find(A+"pPr") if authored is not None else None
        authored_run = authored.find(A+"r/"+A+"rPr") if authored is not None else None
        rtl = authored_props.get("rtl") if authored_props is not None else None
        if rtl is None:
            first_strong = next((unicodedata.bidirectional(c) for c in line if unicodedata.bidirectional(c) in {"L","R","AL"}), "")
            if first_strong in {"R","AL"}:
                rtl = "1"
        if rtl is not None:
            attrs["rtl"] = rtl
            if rtl in {"1","true"}:
                attrs["algn"] = authored_props.get("algn","r") if authored_props is not None else "r"
        if attrs:
            ET.SubElement(paragraph, A+"pPr", **attrs)
        run = ET.SubElement(paragraph, A+"r")
        run_attrs = {key:old_run.get(key) for key in ("sz", "b", "i", "u", "kern", "spc", "baseline")
                     if old_run is not None and key in old_run.attrib}
        if authored_run is not None:
            run_attrs.update({key:authored_run.get(key) for key in ("lang","altLang") if key in authored_run.attrib})
        if old_run is not None or run_attrs:
            props = ET.SubElement(run, A+"rPr", **run_attrs)
        if old_run is not None:
            for child in old_run:
                if child.tag in {A+"latin", A+"ea", A+"cs"}:
                    ET.SubElement(props, child.tag, typeface=child.get("typeface", ""))
                if child.tag == A+"solidFill" and len(child) == 1 and child[0].tag in {A+"srgbClr", A+"schemeClr"}:
                    if len(child[0]) == 0:
                        props.append(deepcopy(child))
        ET.SubElement(run, A+"t").text = line


def _fit_cover_box(shape, text, bounds, preferred, bottom):
    x, y, width, height = bounds
    settings = list(shape.iter(A+"rPr"))
    if settings and settings[0].get("sz"):
        preferred = int(settings[0].get("sz")) / 100
    height = min(height, bottom-y)
    if width <= 0 or height <= 0:
        raise ValueError("The template has no usable space for its cover text.")
    if cover_font_size(text, width, height, preferred) < round(preferred):
        height = bottom-y
    _set_transform(shape, _rect_transform((x,y,width,height)))
    size = str(100*cover_font_size(text, width, height, preferred))
    for run in shape.iter(A+"r"):
        props = run.find(A+"rPr")
        if props is None:
            props = ET.Element(A+"rPr")
            run.insert(0, props)
        props.set("sz", size)


def _fit_styled_cover(node, title, original_title, caption, choice, layout, master, text, width, height):
    example = choice.node if choice else None
    target_title = title_shape(example) if example is not None else None
    _write_role_title(title, original_title, target_title, text)
    title_box = _bounds(_resolved_transform(title, layout, master))
    x, y, w, h = title_box
    gap = round(.025*height)
    bottom = round(.94*height)
    for part in (node, layout, master):
        for art in _tree(part):
            box = direct_bounds(art)
            if box and art is not title and _placeholder(art) is None:
                ax, ay, aw, _ = box
                if ax < x+w and ax+aw > x and ay >= y+h:
                    bottom = min(bottom, ay-gap)
    if caption is None:
        _fit_cover_box(title, text, title_box, 40, bottom)
        return
    sample = next((s for s in _tree(example) if _role(s) == "subTitle" or
                  re.search(r"sub[ -]?title|副标题|العنوان الفرعي",shape_name(s), re.I)), None) if example is not None else None
    if sample is None:
        sample = next((s for s in _tree(layout) if _role(s)=="subTitle"), None)
    sample_box = None
    if sample is not None:
        try:
            sample_box = _bounds(_resolved_transform(sample, layout, master))
        except ValueError:
            pass
    if sample_box is None or sample_box[1] <= y+gap or sample_box[1] >= bottom-gap:
        caption_y = min(max(round(height*.68), y+h+gap), bottom-round(.12*height))
        sample_box = (x,caption_y,w,bottom-caption_y)
    caption_text = "\n".join("".join(p.itertext(A+"t")) for p in caption.findall(P+"txBody/"+A+"p"))
    _write_role_title(caption, deepcopy(caption), sample, caption_text)
    _fit_cover_box(title, text, title_box, 40, sample_box[1]-gap)
    _fit_cover_box(caption, caption_text, sample_box, 20, bottom)
    _tree(node).append(caption)


def _available_artwork(slide, layout, master, candidates, width, height):
    """An unresolved transform, rotation, or source artwork at the edge blocks transfer."""
    occupied = []
    for parent in (slide, layout, master):
        for shape in _tree(parent):
            if shape.tag in {P+"nvGrpSpPr", P+"grpSpPr", P+"extLst"}:
                continue
            if parent is not slide and _placeholder(shape) is not None:
                continue
            try:
                transform = _resolved_transform(shape, layout, master)
                if int(transform.get("rot", 0)) % 21600000:
                    return []
                occupied.append(_bounds(transform))
            except (ValueError, AttributeError, TypeError):
                return []
    accepted = []
    for shape, part in candidates:
        # A vector painted with the destination theme would change colour on a
        # preserved source master. Retain only self-contained marginal artwork.
        if shape.tag != P+"pic" and any(n.tag in {A+"schemeClr", A+"fillRef", A+"lnRef", A+"effectRef"} for n in shape.iter()):
            continue
        box = direct_bounds(shape)
        if not box:
            continue
        x, y, w, h = box
        margin_x, margin_y = width * .012, height * .02
        if all(x+w+margin_x <= ox or ox+ow+margin_x <= x or
               y+h+margin_y <= oy or oy+oh+margin_y <= y for ox, oy, ow, oh in occupied):
            accepted.append((shape, part))
            occupied.append(box)
    return accepted


def _import_artwork(node, choice, template, prefix, rels, *, overlays=None, front=False):
    if overlays is None and choice.background is not None:
        node.find(P+"cSld").insert(0, deepcopy(choice.background))
    tree = _tree(node)
    next_id = max((int(n.get("id")) for n in tree.iter(P+"cNvPr")), default=0) + 1
    occupied = {rel.get("Id") for rel in rels}
    artwork = overlays if overlays is not None else [(shape, choice.part) for shape in choice.artwork]
    for index, (shape, part) in enumerate(artwork):
        copy = deepcopy(shape)
        nv = copy.find(".//"+P+"cNvPr")
        nv.set("id", str(next_id + index))
        for attr in ("descr", "title"):
            nv.attrib.pop(attr, None)
        for ext in list(copy.iter(A+"extLst")):
            ext.getparent().remove(ext)
        for child in copy.iter(A+"blip"):
            attr = "{"+R+"}embed"
            kind, path, external = template.rels(part)[child.get(attr)]
            rid = "rIdTemplateArtwork"+str(len(occupied)+1)
            while rid in occupied:
                rid += "a"
            occupied.add(rid)
            _rel(rels, rid, kind, "/"+prefix+path, external)
            child.set(attr, rid)
        # Place the design behind all native source evidence.
        if front:
            ext = tree.find(P+"extLst")
            tree.insert(tree.index(ext) if ext is not None else len(tree), copy)
        else:
            tree.insert(2+index, copy)


def _preserve_chart_theme(source, relations, theme, blobs, types):
    """Chart XML, style parts and workbook remain intact on a different master."""
    chart_parts = [p for k,p,e in relations.values() if not e and k==R+"/chart"]
    if not chart_parts or not theme.get("themePart"):
        return
    original = _parse(source.zip.read(theme["themePart"])).find(A+"themeElements")
    for chart in chart_parts:
        overrides=[path for kind,path,external in source.rels(chart).values() if kind==R+"/themeOverride" and not external]
        if overrides and _parse(source.zip.read(overrides[0])).find(A+"clrScheme") is None:
            raise ValueError("A partial chart theme depends on the publisher master palette")
        relname=_rels_name(chart)
        linked=_parse(blobs[relname]) if relname in blobs else _relations()
        if any(rel.get("Type")==R+"/themeOverride" for rel in linked):
            continue
        override=ET.Element(A+"themeOverride",nsmap={"a":A[1:-1]})
        for item in original:
            if item.tag in {A+"clrScheme",A+"fontScheme",A+"fmtScheme"}:
                if any(k.startswith("{"+R+"}") for e in item.iter() for k in e.attrib):
                    raise ValueError("Chart uses a linked publisher theme style")
                override.append(deepcopy(item))
        dest=chart.rsplit(".",1)[0]+"-sourceTheme.xml"
        while dest in blobs: dest=dest.replace(".xml","a.xml")
        blobs[dest]=_xml(override)
        ET.SubElement(types,CT+"Override",PartName="/"+dest,
                      ContentType="application/vnd.openxmlformats-officedocument.themeOverride+xml")
        rid="rIdPublisherTheme"
        while any(r.get("Id")==rid for r in linked): rid+="a"
        _rel(linked,rid,R+"/themeOverride","/"+dest)
        blobs[relname]=_xml(linked)


def _merged_package(source, template, layouts, layout_overrides=None, roles=None, presentation_title=None,
                    source_pages=None, language="en"):
    """Build a virtual OPC source; only selected dependencies reach final output."""
    blobs = {name: source.zip.read(name) for name in source.names}
    types = _parse(blobs["[Content_Types].xml"])
    prefix = "template/"
    counter = 1
    while any(name.startswith(prefix) for name in blobs):
        counter += 1
        prefix = f"template_{counter}/"
    for name in sorted(template.names):
        if name == "[Content_Types].xml" or name.endswith("/"):
            continue
        mapped = prefix + name
        if mapped in blobs:
            raise ValueError("Source package conflicts with the template namespace.")
        if name.endswith(".rels"):
            # Absolute and relative OPC targets must both enter the prefixed
            # template graph; raw absolute targets could resolve to source parts.
            if name == "_rels/.rels":
                part = ""
            else:
                parent, filename = posixpath.split(name)
                part = posixpath.join(posixpath.dirname(parent), filename[:-5])
            relations = _relations()
            for rid, (kind, target, external) in template.rels(part).items():
                _rel(relations, rid, kind, target if external else "/" + prefix + target, external)
            blobs[mapped] = _xml(relations)
        else:
            blobs[mapped] = template.zip.read(name)
            ET.SubElement(types, CT + "Override", PartName="/" + mapped,
                          ContentType=template.mime(name))
    root = _parse(blobs[PRES])
    source_width, source_height = _dims(root.find(P + "sldSz"))
    target_size = template.root.find(P + "sldSz")
    root.replace(root.find(P + "sldSz"), deepcopy(target_size))
    if not roles:
        default = root.find(P + "defaultTextStyle")
        if default is not None:
            root.remove(default)
        target_default = template.root.find(P + "defaultTextStyle")
        if target_default is not None:
            root.append(deepcopy(target_default))
    # Merge embedded template font references into the presentation manifest.
    pres_rels = _parse(blobs[_rels_name(PRES)])
    fonts = template.root.find(P + "embeddedFontLst")
    if fonts is not None:
        dest_fonts = root.find(P + "embeddedFontLst")
        if dest_fonts is None:
            dest_fonts = ET.Element(P + "embeddedFontLst")
            root.insert(list(root).index(root.find(P + "notesSz")) + 1, dest_fonts)
        for entry in fonts:
            copied = deepcopy(entry)
            for node in copied:
                rid = node.get(RID)
                if rid:
                    kind, target, external = template.manifest[rid]
                    if external or kind != R + "/font":
                        raise ValueError("Invalid template font reference.")
                    new_rid = "rIdTemplateFont" + str(len(pres_rels) + 1)
                    _rel(pres_rels, new_rid, kind, "/" + prefix + target)
                    node.set(RID, new_rid)
            dest_fonts.append(copied)
    width, height = _dims(target_size)
    used, decisions, warnings = [], [], []
    profile = profile_design(template, layouts) if roles else {}
    themes = {item["masterPart"]:item for item in _master_themes(template,layouts)} if source_pages else {}
    for slide_number, part in enumerate(source.slides, 1):
        rels = source.rels(part)
        layout_links = [(rid, target) for rid, (kind, target, ext) in rels.items()
                        if kind == R + "/slideLayout" and not ext]
        if len(layout_links) != 1:
            raise ValueError("A source slide needs exactly one layout.")
        layout_rid, old_layout = layout_links[0]
        old_layout_node = _parse(source.zip.read(old_layout))
        masters = [target for kind, target, ext in source.rels(old_layout).values()
                   if kind == R + "/slideMaster" and not ext]
        if len(masters) != 1:
            raise ValueError("A source layout needs exactly one master.")
        old_master = _parse(source.zip.read(masters[0]))
        node = _parse(blobs[part])
        has_title = any(_role(s) in {"title", "ctrTitle"} for s in _tree(node))
        role = (roles or {}).get(slide_number)
        choice = profile.get(role)
        if slide_number in (source_pages or {}):
            from .native_layout import adapt_source, two_columns
            record = source_pages[slide_number]
            old_name = _layout_name((old_layout,old_layout_node,None,old_master))
            if role in {"content","visual"} and old_layout_node.get("type") == "secHead":
                role = "divider"
            elif (role in {"content","visual"} and profile.get("alternative")
                    and two_columns(node,old_layout_node,old_master,width)):
                role = "alternative"
            if (role == "content" and title_shape(node) is not None and
                    re.fullmatch(r"thank you[!.]?|acknowledg[e]?ments|questions[?？]?|谢谢[！!]?|致谢|شكر[ًاا]+", record["title"].strip(), re.I)
                    and not node.findall(".//"+P+"graphicFrame")):
                role = "closing"
            choice = profile.get(role)
            role_match = "unavailable" if choice is None else "ambiguous" if choice.ambiguous else "matched"
            matched = role
            if choice is None or choice.ambiguous:
                matched, choice = "content", profile.get("content")
            if choice is None or choice.ambiguous:
                matched, choice = None, None
            decision={"slide":slide_number,"role":role,"templateRole":matched,
                      "templateLayout":_layout_name(choice.layout) if choice else None,
                      "templateLayoutPart":choice.layout[0] if choice else None,
                      "templateMasterPart":choice.layout[2] if choice else None,
                      "exampleSlide":choice.ordinal if choice else None,
                      "roleFallback":matched != role,"requestedRoleMatch":role_match}
            try:
                new_rels=_parse(blobs[_rels_name(part)])
                old_theme=next(iter(_master_themes(source,[(old_layout,old_layout_node,masters[0],old_master)])),{})
                style=adapt_source(node,source,(old_layout,old_layout_node),(masters[0],old_master),old_theme,choice,
                                   themes.get(choice.layout[2],{}) if choice else {},template,prefix,new_rels,
                                   record,(width,height),language,matched)
                for rel in new_rels:
                    if rel.get("Id")==layout_rid:
                        rel.set("Target","/"+prefix+choice.layout[0])
                _preserve_chart_theme(source, rels, old_theme, blobs, types)
                blobs[part]=_xml(node)
                blobs[_rels_name(part)]=_xml(new_rels)
                decision.update(style,layout=_layout_name(choice.layout))
            except ValueError as exc:
                decision.update(status="source-preserved",layout=old_name,reason=str(exc))
                warnings.append(f"Slide {slide_number} kept its publisher layout on the target canvas ({exc}).")
            used.append(decision["layout"])
            decisions.append(decision)
            continue
        explicit_layout = slide_number in (layout_overrides or {})
        if explicit_layout:
            choice = None
        reason = None
        if role and not explicit_layout:
            if role != "cover" or node.find(".//"+P+"graphicFrame") is not None:
                reason = _preserve_reason(node, old_layout_node, old_master)
            if not reason and (choice is None or choice.ambiguous):
                reason = "target role unavailable or ambiguous"
        if reason:
            if (source_width, source_height) != (width, height):
                raise ValueError(f"Slide {slide_number} requires source formatting ({reason}). Normalize source masters, layouts and slides to the target canvas before applying this template.")
            layout_name = _layout_name((old_layout, old_layout_node, None, old_master))
            if role == "cover" and presentation_title is not None:
                cover_title = next((s for s in _tree(node) if _role(s) in {"title", "ctrTitle"}), None)
                _write_role_title(cover_title, deepcopy(cover_title), None, presentation_title)
                blobs[part] = _xml(node)
            overlay_choice = choice if choice and not choice.ambiguous else profile.get("content")
            overlays = []
            if role in {"content", "alternative", "visual"} and overlay_choice and not overlay_choice.ambiguous:
                candidates = marginal_artwork(overlay_choice, template, width, height)
                overlays = _available_artwork(node, old_layout_node, old_master, candidates, width, height)
                if overlays:
                    new_rels = _parse(blobs[_rels_name(part)])
                    _import_artwork(node, overlay_choice, template, prefix, new_rels, overlays=overlays)
                    blobs[part] = _xml(node)
                    blobs[_rels_name(part)] = _xml(new_rels)
            used.append(layout_name)
            decisions.append({"slide": slide_number, "role": role, "layout": layout_name,
                              "status": "source-preserved", "reason": reason, "exampleSlide": None, "directArtwork": len(overlays)})
            warnings.append(f"Slide {slide_number} kept its source layout and theme ({reason}).")
            continue
        target, target_node, _, master_node = (layout_overrides or {}).get(
            slide_number,
            choice.layout if choice else _select_layout(layouts, old_layout_node.get("type"), has_title),
        )
        original_title = next((s for s in _tree(node) if _role(s) in {"title", "ctrTitle"}), None)
        title_before = deepcopy(original_title) if original_title is not None else None
        # Painted examples may target a blank layout whose title is a text box.
        # Supply only that geometry as a temporary layout placeholder for reflow.
        if choice and choice.node is not None and original_title is not None:
            painted_title = title_shape(choice.node)
            if painted_title is not None and _shape_transform(painted_title) is not None and not any(
                    _role(s) in {"title", "ctrTitle"} for s in _tree(target_node)):
                target_node = deepcopy(target_node)
                proxy = deepcopy(original_title)
                _set_transform(proxy, deepcopy(_shape_transform(painted_title)))
                _tree(target_node).append(proxy)
        caption = None
        if role == "cover" and presentation_title is not None:
            caption = next((s for s in _tree(node) if _role(s) == "subTitle"), None)
            if caption is not None:
                _tree(node).remove(caption)
        _restyle_slide(
            node,
            old_layout_node,
            old_master,
            target_node,
            master_node,
            source_width,
            source_height,
            width,
            height,
        )
        new_rels = _relations()
        for rid, (kind, rel_target, external) in rels.items():
            _rel(new_rels, rid, kind,
                 "/" + prefix + target if rid == layout_rid else rel_target if external else "/" + rel_target,
                 external)
        if choice:
            _import_artwork(node, choice, template, prefix, new_rels)
        if role == "cover" and presentation_title is not None:
            _fit_styled_cover(node,original_title,title_before,caption,choice,target_node,master_node,presentation_title,width,height)
        blobs[part] = _xml(node)
        blobs[_rels_name(part)] = _xml(new_rels)
        used.append(_layout_name((target, target_node, None, master_node)))
        decision = {"slide": slide_number, "role": role, "layout": used[-1], "status": "adapted",
                    "exampleSlide": choice.ordinal if choice else None,
                    "directArtwork": len(choice.artwork) if choice else 0}
        if role=="cover" and presentation_title is not None:
            decision.update(templateLayoutPart=target,templateMasterPart=choice.layout[2] if choice else None,
                            artwork=[{"name":shape_name(shape),"part":choice.part,"boundsEmu":list(direct_bounds(shape))}
                                     for shape in choice.artwork] if choice else [])
            for label,shape in (("title",original_title),("audience",caption)):
                if shape is not None:
                    decision[label]={"boundsEmu":list(_bounds(_resolved_transform(shape,target_node,master_node))),
                                     "fontSizesPt":sorted({int(run.get("sz"))/100 for run in shape.iter(A+"rPr") if run.get("sz")}),
                                     "rightToLeft":any(p.get("rtl") in {"1","true"} for p in shape.iter(A+"pPr"))}
        decisions.append(decision)
    blobs[PRES] = _xml(root)
    blobs[_rels_name(PRES)] = _xml(pres_rels)
    blobs["[Content_Types].xml"] = _xml(types)
    result = io.BytesIO()
    with ZipFile(result, "w", compression=ZIP_DEFLATED) as archive:
        for name, data in blobs.items():
            archive.writestr(name, data)
    result.seek(0)
    return result, used, decisions, warnings


def apply_template(
    source: Path,
    template: Path,
    output: Path,
    layout_overrides: dict[int, str] | None = None,
    *, slide_roles: dict[int, str] | None = None, presentation_title: str | None = None,
    source_pages: dict | None = None, language: str = "en",
) -> dict:
    """Apply a validated PPTX/POTX template, publishing a new PPTX atomically."""
    tmp = None
    try:
        source, template, output = Path(source), Path(template), Path(output)
        if output.resolve() in {source.resolve(), template.resolve()}:
            raise ValueError("Template output cannot replace an input file.")
        metadata = inspect_template(template)
        with ExitStack() as stack:
            original = _Source(stack.enter_context(ZipFile(source)))
            if not original.slides:
                raise ValueError("Select at least one slide for template replacement.")
            roles = {}
            for number, role in (slide_roles or {}).items():
                if type(number) is not int or not 1 <= number <= len(original.slides):
                    raise ValueError("Template role mapping requires a valid 1-based slide number.")
                role = "divider" if role == "section" else role
                if role not in ROLES:
                    raise ValueError("Unknown template slide role.")
                roles[number] = role
            if presentation_title is not None and (not isinstance(presentation_title, str) or not presentation_title.strip()):
                raise ValueError("The requested cover title must be nonempty text.")
            design = _open_template(stack, template)
            layouts = _layouts(design)
            overrides = _resolve_layout_overrides(layouts, len(original.slides), layout_overrides)
            merged_data, used, decisions, warnings = _merged_package(original, design, layouts, overrides, roles,
                                                                      presentation_title, source_pages, language)
            archive = stack.enter_context(ZipFile(merged_data))
            merged = _Source(archive)
            picks = [(merged, merged.select(i)) for i in range(1, len(merged.slides) + 1)]
            with tempfile.NamedTemporaryFile(dir=output.parent, prefix=".template-", suffix=".pptx", delete=False) as f:
                tmp = Path(f.name)
            with ZipFile(tmp, "w", compression=ZIP_DEFLATED) as dest:
                draft = _Draft(dest, native_reuse=bool(source_pages))
                draft.finish(picks, [merged])
            os.replace(tmp, output)
            return {"slide_count": len(picks), "template": {**metadata, "appliedLayouts": used, "slideDesigns": decisions},
                    "warnings": sorted({*metadata["warnings"], *draft.warnings, *warnings})}
    except (BadZipFile, ET.XMLSyntaxError, KeyError, TypeError, AttributeError,
            OSError, RuntimeError, EOFError) as exc:
        raise ValueError("Could not apply the PowerPoint template: unsupported or invalid package.") from exc
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)
