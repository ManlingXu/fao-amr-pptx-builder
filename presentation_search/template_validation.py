"""Verify the saved native slide against its publisher page and the uploaded design."""
from __future__ import annotations

from contextlib import ExitStack
from hashlib import sha256
from math import cos, radians, sin
import re

from lxml import etree as ET
from pptx.enum.shapes import PP_PLACEHOLDER

from .assembly import A, P, R, _dims
from .template_profile import ph_role, profile_design, shape_name, title_shape, tree
from .templating import _bounds, _layouts, _open_template, _resolved_transform


_TOL = 12700  # one point, allows for serialized EMU and rotation rounding
_CREDIT = re.compile(r"©|copyright|licensed under|all rights reserved|source\s*[:：]|来源\s*[:：]|المصدر", re.I)


def _signature(node):
    """Compare expanded XML names and values across namespace serialization changes."""
    # python-pptx's CT_TextParagraph.text getter synthesizes text from its runs.
    xml = ET.fromstring(ET.tostring(node))
    return tuple((el.tag, tuple(sorted(el.attrib.items())), (el.text or "").strip()) for el in xml.iter())


def _design_key(layout, master, theme):
    return (_signature(layout), _signature(master.find(P + "cSld")), _signature(master.find(P + "txStyles"))
            if master.find(P + "txStyles") is not None else (), sha256(theme).digest())


def _theme(master):
    return next((rel.target_part.blob for rel in master.part.rels.values()
                 if rel.reltype == R + "/theme" and not rel.is_external), b"")


def chart_palette(slide, chart):
    """Resolve the actual color scheme used by a chart, including its part-level override."""
    layout = slide.slide_layout
    master = layout.slide_master
    theme = _theme(master)
    scheme = ET.fromstring(theme).find(A+"themeElements/"+A+"clrScheme") if theme else None
    for rel in chart.part.rels.values():
        if rel.reltype == R+"/themeOverride" and not rel.is_external:
            override = ET.fromstring(rel.target_part.blob).find(A+"clrScheme")
            if override is not None:
                scheme = override
    colors = {ET.QName(entry).localname:_signature(entry[0]) for entry in scheme if len(entry)} if scheme is not None else {}
    master_map = master._element.find(P+"clrMap")
    mapping = dict(master_map.attrib) if master_map is not None else {}
    for owner in (layout._element, slide._element, chart._chartSpace):
        explicit = owner.find(".//"+A+"overrideClrMapping")
        if explicit is not None:
            mapping.update(explicit.attrib)
    # Office can color automatic series from accent slots with no explicit
    # schemeClr in the chart XML. Also resolve explicitly referenced colors.
    used = {f"accent{i}" for i in range(1,7)}
    used.update(n.get("val") for n in chart._chartSpace.iter(A+"schemeClr"))
    return tuple((key, colors.get(mapping.get(key,key))) for key in sorted(used))


_BODY = {PP_PLACEHOLDER.BODY, PP_PLACEHOLDER.OBJECT, PP_PLACEHOLDER.PICTURE, PP_PLACEHOLDER.CHART,
         PP_PLACEHOLDER.TABLE, PP_PLACEHOLDER.MEDIA_CLIP, PP_PLACEHOLDER.SUBTITLE}


def _layout_body(layout):
    boxes = [_box(s) for s in layout.placeholders if s.placeholder_format.type in _BODY]
    valid = [b for b in boxes if b and min(b[2:]) > 0]
    return _union(valid) if valid else None


def _painted_body(choice, role, width):
    if choice.node is None:
        return None
    boxes = []
    for shape in tree(choice.node):
        explicit = re.fullmatch(r"(?:main )?(?:content|body|visual|figure|image) (?:area|placeholder|region)(?: \d+)?",
                                shape_name(shape), re.I)
        body = ph_role(shape) in {"body","obj","pic","chart","tbl","media","subTitle"}
        visual = role == "visual" and shape.tag == P+"pic"
        if not (body or explicit or visual):
            continue
        try:
            box = _bounds(_resolved_transform(shape, choice.layout[1], choice.layout[3]))
        except ValueError:
            continue
        if body or explicit or box[2] >= .65*width:
            boxes.append(box)
    return _union(boxes) if boxes else None


def _box(shape, *, rotated=True):
    bounds = (shape.left, shape.top, shape.width, shape.height)
    if None in bounds:
        return None
    x, y, w, h = bounds
    if rotated and shape.rotation:
        theta = radians(shape.rotation)
        rw = abs(w * cos(theta)) + abs(h * sin(theta))
        rh = abs(w * sin(theta)) + abs(h * cos(theta))
        return (x + (w-rw)/2, y + (h-rh)/2, rw, rh)
    return bounds


def _inside(box, region):
    x,y,w,h = box
    l,t,rw,rh = region
    return x >= l-_TOL and y >= t-_TOL and x+w <= l+rw+_TOL and y+h <= t+rh+_TOL


def _intersection(a, b):
    x,y,w,h = a
    l,t,rw,rh = b
    return max(0, min(x+w,l+rw)-max(x,l)) * max(0, min(y+h,t+rh)-max(y,t))


def _union(boxes):
    x = min(b[0] for b in boxes)
    y = min(b[1] for b in boxes)
    return x, y, max(b[0]+b[2] for b in boxes)-x, max(b[1]+b[3] for b in boxes)-y


def _has_text(shape):
    return shape.has_text_frame and bool(shape.text.strip())


def _empty_prompt(shape):
    return (shape._element.tag == P+"sp" and not _has_text(shape) and
            (shape.is_placeholder or "placeholder" in shape.name.casefold()) and
            not any(shape._element.find(P+"spPr/"+A+fill) is not None
                    for fill in ("solidFill","gradFill","blipFill","pattFill","custGeom")))


def _source_title(slide):
    node = title_shape(slide._element)
    return next((s for s in slide.shapes if s._element is node), None)


def _empty_vector(shape):
    """An omitted ornament cannot hide a diagram label, image, chart, link or drawing extension."""
    if any(n.tag.startswith("{"+R+"}") or any(k.startswith("{"+R+"}") for k in n.attrib)
           or n.tag in {P+"extLst", P+"contentPart", P+"graphicFrame", P+"pic", A+"graphic"}
           or n.tag == P+"cNvPr" and (n.get("descr") or n.get("title"))
           for n in shape._element.iter()):
        return False
    if shape._element.tag == P+"grpSp":
        return bool(len(shape.shapes)) and all(_empty_vector(s) for s in shape.shapes)
    return shape._element.tag == P+"sp" and not _has_text(shape) and not shape.is_placeholder


def permitted_ornaments(source, decision):
    """Determine which reported omissions really are empty header vectors over the publisher title."""
    title = _source_title(source)
    if title is None or _box(title) is None:
        return set()
    _,title_top,_,title_height = _box(title)
    if title_top > source.part.package.presentation_part.presentation.slide_height*.35:
        return set()
    declared = {item["shapeId"] for item in decision.get("objects", ())
                if item.get("role") == "ornament" and not item.get("boundsEmu")}
    return {shape.shape_id for shape in source.shapes
            if shape.shape_id in declared and _empty_vector(shape) and (b := _box(shape))
            and b[3] <= 2*title_height and b[1]+b[3] <= title_top+1.65*title_height
            and _intersection(b, _box(title)) > 0}


def _font_sizes(shape):
    if shape._element.tag == P+"grpSp":
        xf = shape._element.grpSpPr.xfrm
        scale = (min(shape.width/xf.chExt.cx, shape.height/xf.chExt.cy)
                 if xf is not None and xf.chExt is not None and min(xf.chExt.cx,xf.chExt.cy) > 0 else 1)
        return [s*scale for child in shape.shapes for s in _font_sizes(child)]
    if not _has_text(shape):
        return []
    sizes = [int(el.get("sz")) / 100 for el in shape._element.iter()
             if el.tag in {A+"rPr", A+"defRPr"} and el.get("sz")]
    return sizes


def _is_visual(shape):
    return (shape._element.tag in {P+"graphicFrame", P+"grpSp", P+"pic"}
            or shape._element.find(P+"spPr/"+A+"custGeom") is not None)


def _inherited(slide):
    layout = slide.slide_layout
    if slide._element.get("showMasterSp") not in {"false", "0"}:
        yield from (s for s in layout.shapes if not s.is_placeholder)
        if layout._element.get("showMasterSp") not in {"false", "0"}:
            yield from (s for s in layout.slide_master.shapes if not s.is_placeholder)


def _assets(shape):
    for node in shape._element.iter(A+"blip"):
        rid = node.get("{"+R+"}embed")
        if rid:
            yield sha256(shape.part.related_part(rid).blob).digest()


def _visible_credits(source, output):
    before = list(_inherited(source))
    after = list(output.shapes) + list(_inherited(output))
    text = {s.text.strip() for s in after if _has_text(s)}
    images = {key for s in after for key in _assets(s)}
    missing = [s.name for s in before if _has_text(s) and _CREDIT.search(s.text) and s.text.strip() not in text]
    for s in before:
        # A publisher mark can simply be named "Picture 3". Any visible inherited
        # image on a page claimed to be safely adapted must survive that change.
        if set(_assets(s)) - images:
            missing.append(s.name)
    return missing


def _fallback_geometry(source, output, canvas):
    publisher = source.part.package.presentation_part.presentation
    sw, sh = publisher.slide_width, publisher.slide_height
    dw, dh = canvas
    k = min(1., dw/sw, dh/sh)
    dx, dy = (dw-sw*k)/2, (dh-sh*k)/2
    shapes = {s.shape_id:s for s in output.shapes}
    for shape in source.shapes:
        box = _box(shape, rotated=False)
        if box is None:
            continue
        saved = shapes.get(shape.shape_id)
        observed = _box(saved, rotated=False) if saved is not None else None
        x,y,w,h = box
        fitted = (dx+x*k, dy+y*k, w*k, h*k)
        if not observed or max(abs(a-b) for a,b in zip(fitted, observed)) > 8:
            yield shape


def _group_geometry(group):
    """Measure the child coordinate system independently of the movable group box."""
    xf = group._element.grpSpPr.xfrm
    coordinates = tuple((el.tag, tuple(sorted(el.attrib.items()))) for el in xf
                        if el.tag in {A+"chOff", A+"chExt"}) if xf is not None else ()
    return coordinates, tuple((s.shape_id, _box(s, rotated=False), s.rotation,
                               _group_geometry(s) if s._element.tag == P+"grpSp" else None)
                              for s in group.shapes)


class TemplateAudit:
    """Read the actual template once. Never infer the expected canvas from the export receipt."""

    def __init__(self, path):
        with ExitStack() as stack:
            package = _open_template(stack, path)
            self.size = _dims(package.root.find(P+"sldSz"))
            layouts = _layouts(package)
            self.roles = {}
            self.painted_bodies = {}
            for role, choice in profile_design(package, layouts).items():
                if choice.ambiguous:
                    continue
                part, layout, master_part, master = choice.layout
                theme = next((target for kind,target,external in package.rels(master_part).values()
                              if kind == R+"/theme" and not external), None)
                self.roles[role] = _design_key(layout, master, package.zip.read(theme) if theme else b"")
                self.painted_bodies[role] = _painted_body(choice, role, self.size[0])

    def check(self, output, record, source=None, *, canvas):
        errors, warnings = [], []
        def issue(code, shape=None, **extra):
            errors.append({"code":code, **({"shapeId":shape.shape_id, "shapeName":shape.name} if shape is not None else {}), **extra})

        if tuple(canvas) != tuple(self.size):
            issue("incorrect_template_dimensions", expectedEmu=list(self.size), actualEmu=list(canvas))
        decision = record.get("template_decision") or {}
        status = decision.get("status")
        result = {"status":status, "errors":errors, "warnings":warnings}
        canvas_box = (0, 0, *canvas)
        is_cover = record.get("kind") == "cover"
        if is_cover:
            title = output.shapes.title
            if title is None or title.text != record.get("title") or not _box(title) or not _inside(_box(title), canvas_box):
                issue("cover_title_missing_or_clipped")
        if status == "source-preserved":
            if not str(decision.get("reason") or "").strip():
                issue("unexplained_template_fallback")
            if source is not None:
                if (source.slide_layout.name != output.slide_layout.name or
                        _theme(source.slide_layout.slide_master) != _theme(output.slide_layout.slide_master)):
                    issue("changed_source_fallback_layout")
                if _visible_credits(source, output):
                    issue("missing_publisher_credit")
                for shape in _fallback_geometry(source, output, canvas):
                    issue("incorrect_source_fallback_geometry", shape)
            return dict(result, passed=not errors)
        if status != "adapted":
            issue("unverified_template_application")
            return dict(result, passed=False)

        role = decision.get("role")
        target_role = decision.get("templateRole") or role
        requested = "cover" if is_cover else record.get("role", "content")
        if (is_cover and role != "cover" or not is_cover and role == "cover" and requested != "cover"
                or requested in {"closing", "divider", "section", "alternative", "visual"} and
                role != ("divider" if requested == "section" else requested)):
            issue("incorrect_slide_role")
        if target_role != role and (not decision.get("roleFallback") or role in self.roles or target_role != "content"):
            issue("incorrect_layout_fallback")
        layout = output.slide_layout
        actual = _design_key(layout._element, layout.slide_master._element, _theme(layout.slide_master))
        if self.roles.get(target_role) != actual:
            issue("incorrect_template_layout_or_master", expectedRole=target_role)
        if is_cover:
            return dict(result, passed=not errors)
        if source is None:
            issue("source_geometry_unavailable")
            return dict(result, passed=False)

        def region(key):
            box = decision.get(key)
            if (isinstance(box, (list, tuple)) and len(box) == 4 and all(isinstance(v, (int,float)) for v in box)
                    and min(box[2:]) > 0 and _inside(box, canvas_box)):
                return box
            return None
        body = region("contentRegionEmu")
        if body is None:
            issue("invalid_template_content_region")
        else:
            nominal = self.painted_bodies.get(target_role) or _layout_body(layout)
            if nominal and not _inside(body, nominal):
                issue("content_region_outside_template_placeholders")
            elif nominal and body[2]*body[3] < .6*nominal[2]*nominal[3]:
                # Templates can intentionally reserve space for art within their own
                # placeholders. Only flag needless shrinkage in an unobstructed area.
                obstructions = [b for s in _inherited(output) if (b := _box(s)) and min(b[2:]) > _TOL]
                obstructions += [b for b in [region("titleRegionEmu"), region("creditRegionEmu")] if b]
                if sum(_intersection(nominal,b) for b in obstructions) < .20*nominal[2]*nominal[3]:
                    issue("excessive_template_margins")
        missing_credits = _visible_credits(source, output)
        if missing_credits:
            issue("missing_publisher_credit", names=missing_credits)
        placements = {p["shapeId"]:p for p in decision.get("objects", []) if "shapeId" in p}
        originals = {s.shape_id:s for s in source.shapes}
        actual_shapes = {s.shape_id:s for s in output.shapes}
        ignored = permitted_ornaments(source, decision)
        decorations = [s for s in [*_inherited(output), *output.shapes]
                       if s.shape_id not in originals or s.part is not output.part]
        body_boxes = []
        for ident, original in originals.items():
            item = placements.get(ident, {})
            shape = actual_shapes.get(ident)
            if shape is None:
                if ident not in ignored:
                    issue("missing_source_shape", original)
                continue
            if (_is_visual(original) or _has_text(original)) and item.get("role") not in {"title","content","credit"}:
                issue("unmapped_source_object", original)
            if not (_is_visual(original) or _has_text(original) or item.get("boundsEmu")):
                continue
            box = _box(shape)
            role = item.get("role")
            if (role == "credit" and not (original.is_placeholder or
                    _has_text(original) and re.search(r"©|credit|fuente|来源|المصدر|source", original.text, re.I))):
                issue("scientific_object_in_credit_region", shape)
            saved_box = _box(shape, rotated=False)
            reported = item.get("boundsEmu")
            if (not isinstance(reported,(list,tuple)) or len(reported)!=4 or not saved_box
                    or any(not isinstance(v,(int,float)) or abs(v-a)>8 for v,a in zip(reported,saved_box))):
                issue("incorrect_reported_object_bounds", shape)
            if box is None or not _inside(box, canvas_box):
                issue("clipped_source_shape", shape)
                continue
            visible_body = role == "content" and not _empty_prompt(original)
            if visible_body:
                body_boxes.append(box)
            constraint = {"title":region("titleRegionEmu"), "content":body, "credit":region("creditRegionEmu")}.get(role)
            if constraint and not _inside(box, constraint):
                issue("outside_template_content_area", shape, role=role)
            if _is_visual(original):
                before, after = _box(original, rotated=False), _box(shape, rotated=False)
                if before and min(before[2:]) > 0:
                    sw,sh = before[2:]
                    w,h = after[2:]
                    if abs(w*sh-h*sw) > max(8*max(sw,sh), .002*max(w*sh,h*sw)) or shape.rotation != original.rotation:
                        issue("distorted_native_visual", shape)
                if original._element.tag == P+"grpSp" and (shape._element.tag != P+"grpSp" or
                                                                      _group_geometry(shape) != _group_geometry(original)):
                    issue("changed_native_group_geometry", shape)
                if original.has_chart and (not shape.has_chart or chart_palette(source, original.chart) != chart_palette(output, shape.chart)):
                    issue("changed_scientific_chart_colors", shape)
            sizes, original_sizes = _font_sizes(shape), _font_sizes(original)
            minimum = min(7 if role == "credit" else 9, min(original_sizes, default=100))
            if sizes and min(sizes) < minimum-.1:
                issue("unreadable_scaled_text", shape, minimumPt=min(sizes))
            if not visible_body:
                continue
            for deco in decorations:
                art = _box(deco)
                if not art or min(art[2:]) <= _TOL or art[2]*art[3] >= .85*canvas[0]*canvas[1]:
                    continue
                overlap = _intersection(box, art)
                if overlap > .06 * min(box[2]*box[3], art[2]*art[3]) and overlap > _TOL**2:
                    issue("template_decoration_overlap", shape, decoration=deco.name)
        if body and body_boxes:
            x,y,w,h = _union(body_boxes)
            result["contentOccupancy"] = [round(w/body[2], 3), round(h/body[3], 3)]
            if len(body_boxes) > 1 and max(w/body[2], h/body[3]) < .72:
                issue("excessive_unused_space")
        return dict(result, passed=not errors)
