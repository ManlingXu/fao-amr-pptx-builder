"""Read role and artwork evidence from a guarded PresentationML design package."""
from __future__ import annotations

import re
from hashlib import sha256
from collections import Counter
from dataclasses import dataclass
from lxml import etree as ET

from .assembly import A, P, R, _dims, _parse


ROLES = ("cover", "content", "alternative", "divider", "visual", "closing")
NAMES = {
    "closing": r"thank\s*you|closing|acknowledg[e]?ments|questions\s*[?？]?$|gracias|merci|谢谢|致谢|شكرا|شكرًا",
    "divider": r"section|divider|chapter|章节|分节|قسم|فصل",
    "alternative": r"two content|comparison|two.column|comparaci[oó]n|两栏|比较|مقارنة",
    "visual": r"full.width|full.bleed|image.only|picture.only|大图|全幅|صورة كاملة",
    "content": r"standard content|title and content|content slide|标题和内容|内容页|شريحة محتوى",
    "cover": r"presentation title|title slide|cover|portada|封面|演示文稿标题|غلاف|عنوان العرض",
}
TITLE = {"title", "ctrTitle"}


def tree(element):
    return element.find(P + "cSld/" + P + "spTree")


def ph_role(shape):
    ph = shape.find(".//" + P + "ph")
    return ph.get("type", "obj") if ph is not None else None


def shape_name(shape):
    nv = shape.find(".//" + P + "cNvPr")
    return nv.get("name", "") if nv is not None else ""


def shape_text(shape):
    return " ".join((node.text or "").strip() for node in shape.iter(A + "t")).strip()


def direct_bounds(shape):
    transform = shape.find(P + "spPr/" + A + "xfrm")
    if transform is None:
        return None
    off, ext = transform.find(A + "off"), transform.find(A + "ext")
    if off is None or ext is None:
        return None
    return int(off.get("x")), int(off.get("y")), int(ext.get("cx")), int(ext.get("cy"))


def title_shape(element):
    shapes = [s for s in tree(element) if s.tag == P + "sp"]
    for shape in shapes:
        if ph_role(shape) in TITLE:
            return shape
    named = [s for s in shapes if re.search(r"(?<!sub)\btitle\b|标题|العنوان", shape_name(s), re.I)
             and not re.search(r"sub.?title|副标|فرعي", shape_name(s), re.I)]
    if len(named) == 1:
        return named[0]
    labels = [s for s in shapes if re.fullmatch(r"(presentation )?title|演示文稿标题|عنوان العرض", shape_text(s), re.I)]
    if len(labels) == 1:
        return labels[0]
    large = [s for s in shapes if shape_text(s) and direct_bounds(s) and
             any(int(n.get("sz", 0)) >= 2800 for n in s.iter(A+"rPr"))]
    return large[0] if len(large) == 1 else None


def _named_role(value):
    return next((r for r, pattern in NAMES.items() if re.search(pattern, value, re.I)), None)


def _layout_role(layout, width=None, height=None):
    _, node, _, _ = layout
    name = node.find(P + "cSld").get("name", "")
    role = _named_role(name)
    if role:
        return role, 65
    if width and height:
        for shape in tree(node):
            bounds = direct_bounds(shape)
            if ph_role(shape) == "pic" and bounds and bounds[2] >= width*.82 and bounds[3] >= height*.5:
                return "visual", 63
    kind = node.get("type")
    types = {"title":"cover", "secHead":"divider", "twoObj":"alternative", "twoTxTwoObj":"alternative",
             "obj":"content", "tx":"content"}
    if kind in types:
        return types[kind], 60
    placeholders = [ph_role(s) for s in tree(node)]
    if "ctrTitle" in placeholders and "subTitle" in placeholders:
        return "cover", 50
    if placeholders.count("obj") >= 2:
        return "alternative", 50
    if "obj" in placeholders or ("body" in placeholders and "title" in placeholders):
        return "content", 45
    return None, 0


def _example_role(node, layout, ordinal, width, height):
    title = title_shape(node)
    text = shape_text(title) if title is not None else ""
    marked = _named_role(text)
    if marked:
        return marked, 96
    role, score = _layout_role(layout, width, height)
    if ordinal == 1 and title is not None and role == "cover":
        return "cover", 91
    labels = [s for s in tree(node) if s.tag == P + "sp" and shape_text(s)]
    if ordinal == 1 and title is not None and len(labels) <= 4 and not any(s.tag == P + "graphicFrame" for s in tree(node)):
        if re.search(NAMES["cover"], shape_name(title), re.I):
            return "cover", 88
        bounds = direct_bounds(title)
        if not role and bounds and bounds[2] >= width*.55 and bounds[1] < height*.65 and len(labels) <= 2 and any(
                int(n.get("sz", 0)) >= 2800 for n in title.iter(A+"rPr")):
            return "cover", 78
    if not role and len(labels) <= 2 and not any(s.tag == P+"graphicFrame" for s in tree(node)):
        for shape in tree(node):
            bounds = direct_bounds(shape)
            if shape.tag == P+"pic" and bounds and bounds[2] >= width*.82 and bounds[3] >= height*.5:
                return "visual", 75
    if role:
        return role, score + 10
    return None, 0


def _inside_margin(bounds, width, height):
    if not bounds:
        return False
    x, y, w, h = bounds
    return (w > 0 and h > 0 and x >= -width * .01 and y >= -height * .01
            and x + w <= width * 1.01 and y + h <= height * 1.01
            and (x+w <= width*.20 or x >= width*.80 or y+h <= height*.20 or y >= height*.80))


def _image(shape, relations, source):
    blip = shape.find(P + "blipFill/" + A + "blip")
    if blip is None:
        return None
    rel = relations.get(blip.get("{" + R + "}embed"))
    if rel and rel[0] == R + "/image" and not rel[2] and source.mime(rel[1]) in {"image/png", "image/jpeg"}:
        return rel[1]
    return None


def _safe_art(shape, bounds, width, height, image, repeats):
    if not _inside_margin(bounds, width, height) or ph_role(shape) or shape_text(shape):
        return False
    if any(n.tag in {A+"hlinkClick", A+"hlinkHover", P+"extLst"} for n in shape.iter()):
        return False
    for ext in shape.iter(A+"extLst"):
        if any(tag.tag not in {A+"ext", "{http://schemas.microsoft.com/office/drawing/2010/main}useLocalDpi",
                              "{http://schemas.microsoft.com/office/drawing/2014/main}creationId"}
               for tag in ext.iterdescendants()):
            return False
    refs = [name for n in shape.iter() for name in n.attrib if name.startswith("{"+R+"}")]
    if shape.tag == P + "pic":
        # Repetition alone could identify a source publisher logo or a map key.
        label = shape_name(shape)
        nv = shape.find(".//" + P + "cNvPr")
        label += " " + nv.get("descr", "")
        return bool(image and refs == ["{"+R+"}embed"] and
                    re.search(r"\blogo\b|wordmark|标识|徽标|شعار", label, re.I) and
                    (repeats[image] > 1 or re.search("institution|brand|机构|مؤسس", label, re.I)))
    geometry = shape.find(P + "spPr/" + A + "prstGeom")
    return bool(shape.tag == P+"sp" and not refs and geometry is not None and geometry.get("prst") == "rect"
                and re.search(r"\b(brand|banner|footer band|header band)\b|品牌|页眉色带|页脚色带", shape_name(shape), re.I))


def _band_key(shape, width, height):
    """Match ordinary reference decks whose repeated footer is named Rectangle 3."""
    bounds = direct_bounds(shape)
    if not bounds or shape.tag != P+"sp" or ph_role(shape) or shape_text(shape):
        return None
    x, y, w, h = bounds
    geom = shape.find(P+"spPr/"+A+"prstGeom")
    color = shape.find(P+"spPr/"+A+"solidFill/"+A+"srgbClr")
    if (geom is None or geom.get("prst") != "rect" or color is None or len(color)
            or not re.fullmatch(r"[a-fA-F0-9]{6}", color.get("val", ""))
            or not _inside_margin(bounds, width, height)
            or w < width*.75 or h > height*.08 or not (y+h <= height*.12 or y >= height*.88)):
        return None
    if any(n.tag in {A+"hlinkClick", A+"hlinkHover", P+"extLst"} or
           any(k.startswith("{"+R+"}") for k in n.attrib) for n in shape.iter()):
        return None
    return (bounds, color.get("val").upper())


def marginal_artwork(choice, source, width, height):
    result = [(shape, choice.part) for shape in choice.artwork] + list(choice.shared_artwork)
    # This image was inspected in the pinned NSA template. It is a patterned
    # brand strip without text. A filename or common layout name proves neither.
    nsa_strip = "09f9ce994205f9f697ce11e8e5b6809a78225cc2859c45277f927e69d6c9c122"
    for part, node in ((choice.layout[0], choice.layout[1]), (choice.layout[2], choice.layout[3])):
        relations = source.rels(part)
        for shape in tree(node):
            image = _image(shape, relations, source)
            # Master/layout pictures repeat by inheritance even in an empty POTX.
            if _safe_art(shape, direct_bounds(shape), width, height, image, Counter({image:2})) or _band_key(shape, width, height):
                result.append((shape, part))
                continue
            if shape.tag != P+"pic":
                continue
            bounds = direct_bounds(shape)
            path = _image(shape, relations, source)
            if not path or not _inside_margin(bounds, width, height):
                continue
            if bounds[2] < width*.9 or bounds[3] > height*.08:
                continue
            if sha256(source.zip.read(path)).hexdigest() == nsa_strip:
                if all(n.tag not in {A+"hlinkClick", A+"hlinkHover"} and
                       all(not k.startswith("{"+R+"}") or (n.tag == A+"blip" and k == "{"+R+"}embed") for k in n.attrib)
                       for n in shape.iter()):
                    result.append((shape, part))
    return result


@dataclass
class Choice:
    layout: tuple
    score: int
    ordinal: int | None = None
    part: str | None = None
    node: object = None
    artwork: tuple = ()
    background: object = None
    ambiguous: bool = False
    shared_artwork: tuple = ()

    def public(self):
        name = self.layout[1].find(P + "cSld").get("name", self.layout[1].get("type", "Layout"))
        return {"status": "ambiguous" if self.ambiguous else "matched", "layout": name,
                "designSource": "example-slide" if self.ordinal is not None else "master-layout",
                "layoutPart": self.layout[0], "masterPart": self.layout[2], "exampleSlide": self.ordinal,
                "artworkCount": len(self.artwork), "sharedArtworkCount":len(self.shared_artwork),
                "directBackground": self.background is not None}


def profile_design(source, layouts):
    width, height = _dims(source.root.find(P + "sldSz"))
    by_part = {l[0]: l for l in layouts}
    choices = {}
    def offer(role, choice):
        if not role:
            return
        current = choices.get(role)
        if current is None or choice.score > current.score:
            choices[role] = choice
        elif choice.score == current.score and (choice.layout[0], choice.part) != (current.layout[0], current.part):
            current.ambiguous = True

    for layout in layouts:
        role, score = _layout_role(layout, width, height)
        offer(role, Choice(layout, score))
    examples, repeated, bands = [], Counter(), Counter()
    for ordinal, part in enumerate(source.slides, 1):
        relations = source.rels(part)
        linked = [target for kind, target, ext in relations.values() if kind == R+"/slideLayout" and not ext]
        if len(linked) != 1 or linked[0] not in by_part:
            continue
        node = _parse(source.zip.read(part))
        shapes = [(s, _image(s, relations, source)) for s in tree(node)]
        repeated.update({image for _, image in shapes if image})
        bands.update({key for s, _ in shapes if (key := _band_key(s, width, height))})
        examples.append((ordinal, part, by_part[linked[0]], node, shapes))
    recurring = {}
    for ordinal, part, layout, node, shapes in examples:
        role, score = _example_role(node, layout, ordinal, width, height)
        art = tuple(s for s, image in shapes if _safe_art(s, direct_bounds(s), width, height, image, repeated)
                    or bands[_band_key(s, width, height)] >= 2)
        present = {}
        for shape in art:
            if shape.tag == P+"pic":
                # Cropped pictures can pair identical bytes with different artwork.
                fill = shape.find(P+"blipFill")
                key = (_image(shape,source.rels(part),source),direct_bounds(shape),
                       tuple(ET.tostring(n,method="c14n",exclusive=True) for n in fill if n.tag!=A+"blip"))
            else:
                key = tuple(ET.tostring(n,method="c14n",exclusive=True) for n in shape if n.tag in {P+"spPr",P+"style"})
            present[key] = (shape,part)
        recurring.setdefault(layout[2],[]).append(present)
        bg = node.find(P+"cSld/"+P+"bg")
        if bg is not None:
            # A full-slide photograph can be scientific material; import only simple painted fills.
            allowed = {P+"bg", P+"bgPr", A+"solidFill", A+"srgbClr", A+"schemeClr", A+"effectLst"}
            if not all(n.tag in allowed for n in bg.iter()):
                bg = None
        offer(role, Choice(layout, score, ordinal, part, node, art, bg))
    for choice in choices.values():
        # A master-only content role can borrow a footer that appears on every
        # example using that master, including templates with no content sample.
        sets = recurring.get(choice.layout[2],[])
        if choice.ordinal is None and len(sets)>=2:
            choice.shared_artwork = tuple(art for key,art in sets[0].items() if all(key in s for s in sets[1:]))
    return choices


def public_profile(choices):
    return {"version": 1, "roles": {r: choices[r].public() if r in choices else {"status": "unavailable"} for r in ROLES}}
