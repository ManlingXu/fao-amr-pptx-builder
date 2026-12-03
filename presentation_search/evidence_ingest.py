"""Offline, edition-specific evidence from original PPTX and PDF files.

Text and notes are transcribed, while chart/table search text is assembled from
addressable native fields. Image identities are discovery records. PDF text
objects have no inferred reading order, heading, chart, table or OCR semantics.
"""
from __future__ import annotations

import hashlib
import json
import posixpath
import re
from bisect import bisect_right
from contextlib import closing
from io import BytesIO
from pathlib import Path
from urllib.parse import unquote, urlsplit
from zipfile import BadZipFile, ZipFile

from lxml import etree as ET

from .evidence_metadata import validate_source_uri
from .providers.base import read_bounded

NS = {
    "p": "http://schemas.openxmlformats.org/presentationml/2006/main",
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "c": "http://schemas.openxmlformats.org/drawingml/2006/chart",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "rel": "http://schemas.openxmlformats.org/package/2006/relationships",
    "p14": "http://schemas.microsoft.com/office/powerpoint/2010/main",
}
MAX_PAGES = 1_000
MAX_OBJECTS = 12_000
MAX_TOTAL_OBJECTS = 120_000
MAX_PAGE_TEXT = 400_000
MAX_TOTAL_TEXT = 8_000_000
MAX_PAGE_RECORD_BYTES = 8 * 1024**2
MAX_TOTAL_RECORD_BYTES = 64 * 1024**2
MAX_XML_BYTES = 12 * 1024**2
MAX_ASSET_BYTES = 32 * 1024**2


def _selected(count, requested):
    if not 0 <= count <= MAX_PAGES:
        raise ValueError("Source exceeds the page limit")
    if requested is None:
        return range(1, count + 1)
    numbers = set()
    for n in requested:
        if type(n) is not int or not 1 <= n <= count:
            raise ValueError("Page numbers must be integers within the original document")
        numbers.add(n)
    return sorted(numbers)


def _page(context, number, section=0, section_title=None, **fields):
    document_id = context["document_id"]
    return {
        **context, "page_number": number, "page_id": f"{document_id}:p{number}",
        "section_id": f"{document_id}:s{section}", "section_title": section_title,
        "objects": [], **fields,
    }


def _append(page, kind, text, *, excerpts=None, **fields):
    rows = page["objects"]
    page["_text_chars"] = page.get("_text_chars", 0) + len(text)
    if len(rows) >= MAX_OBJECTS or page["_text_chars"] > MAX_PAGE_TEXT:
        raise ValueError("Source page exceeds extraction limits")
    record = {
        "object_id": f'{page["page_id"]}:o{len(rows) + 1}', "kind": kind, "text": text,
        "excerpts": [{"field": "text", "text": text}] if excerpts is None else excerpts,
        **fields,
    }
    size = len(json.dumps(record, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode())
    page["_record_bytes"] = page.get("_record_bytes", 0) + size
    if page["_record_bytes"] > MAX_PAGE_RECORD_BYTES:
        raise ValueError("Source page exceeds the structured record limit")
    rows.append(record)


class _Package:
    def __init__(self, archive):
        self.archive = archive
        self.assets = {}
        entries = archive.infolist()
        self.names = {e.filename for e in entries}
        if (len(entries) > 10_000 or len(entries) != len(self.names)
                or sum(e.file_size for e in entries) > 256 * 1024**2
                or any(e.flag_bits & 1 or e.filename.startswith("/")
                       or "\\" in e.filename or ".." in e.filename.split("/") for e in entries)):
            raise ValueError("Unsafe or oversized PowerPoint package")
        types = self.xml("[Content_Types].xml")
        ns = "{http://schemas.openxmlformats.org/package/2006/content-types}"
        self.type_overrides = {item.get("PartName"): item.get("ContentType") for item in types.findall(ns + "Override")}
        self.type_defaults = {item.get("Extension", "").lower(): item.get("ContentType") for item in types.findall(ns + "Default")}

    def image_metadata(self, part):
        if part not in self.assets:
            mime = self.type_overrides.get("/" + part) or self.type_defaults.get(posixpath.splitext(part)[1][1:].lower())
            # The package's validated total uncompressed size bounds this stream.
            # Identifying an image needs neither decoding nor buffering the part.
            with self.archive.open(part) as stream:
                digest = hashlib.file_digest(stream, "sha256").hexdigest()
            metadata = {"asset_sha256": digest,
                        "asset_hash_scope": "embedded_part"}
            if mime and re.fullmatch(r"image/[a-zA-Z0-9.+-]+", mime):
                metadata["asset_mime_type"] = mime
            self.assets[part] = metadata
        return self.assets[part]

    def data(self, part, limit):
        if part not in self.names:
            raise ValueError("Required PowerPoint package part is missing")
        if self.archive.getinfo(part).file_size > limit:
            raise ValueError("PowerPoint package part exceeds extraction limit")
        return self.archive.read(part)

    def xml(self, part):
        parser = ET.XMLParser(resolve_entities=False, no_network=True, load_dtd=False)
        root = ET.fromstring(self.data(part, MAX_XML_BYTES), parser)
        if root.getroottree().docinfo.doctype or sum(1 for _ in root.iter()) > 175_000:
            raise ValueError("Unsupported or oversized PowerPoint XML part")
        return root

    def relationships(self, part):
        directory, name = posixpath.split(part)
        relpart = posixpath.join(directory, "_rels", name + ".rels")
        if relpart not in self.names:
            return {}
        result = {}
        for rel in self.xml(relpart).findall("rel:Relationship", NS):
            if rel.get("TargetMode", "Internal") != "Internal":
                continue
            target = unquote(rel.get("Target", ""))
            uri = urlsplit(target)
            if (not target or uri.scheme or uri.netloc or uri.fragment or uri.query
                    or "\\" in target):
                continue
            target = posixpath.normpath(posixpath.join(directory, target)).lstrip("/")
            if target == ".." or target.startswith("../"):
                raise ValueError("Invalid internal package relationship")
            rid = rel.get("Id")
            if rid in result:
                raise ValueError("Duplicate internal package relationship")
            result[rid] = (rel.get("Type", ""), target)
        return result


def _related(rels, rel_id, kind):
    relation = rels.get(rel_id)
    if relation and relation[0] == NS["r"] + "/" + kind:
        return relation[1]
    return None


def _of_type(rels, kind):
    return next((target for reltype, target in rels.values() if reltype == NS["r"] + "/" + kind), None)


def _body(body):
    if body is None:
        return ""
    paragraphs = []
    for p in body.findall("a:p", NS):
        pieces = []
        for child in p:
            if child.tag == f'{{{NS["a"]}}}br':
                pieces.append("\n")
            elif child.tag in (f'{{{NS["a"]}}}r', f'{{{NS["a"]}}}fld'):
                pieces.append(child.findtext("a:t", "", NS))
        paragraphs.append("".join(pieces))
    return "\n".join(paragraphs)


def _shapes(tree):
    if tree is None:
        return
    for shape in tree:
        if not isinstance(shape.tag, str):
            continue
        if shape.tag == f'{{{NS["p"]}}}grpSp':
            yield from _shapes(shape)
        elif shape.tag in {f'{{{NS["p"]}}}{name}' for name in ("sp", "pic", "graphicFrame", "cxnSp")}:
            yield shape


def _shape_meta(shape, part):
    nv = shape.find("*/p:cNvPr", NS)
    return {"part": part, "shape_id": nv.get("id")} if nv is not None else {"part": part}


def _title(node):
    if node is None:
        return ""
    rich = node.find("c:tx/c:rich", NS)
    return _body(rich) if rich is not None else node.findtext("c:tx/c:strRef/c:strCache/c:pt/c:v", "", NS)


def _cache_points(container):
    points = {}
    for pt in container.findall("c:pt", NS):
        index, value = pt.get("idx", ""), pt.findtext("c:v", namespaces=NS)
        if not index.isascii() or not index.isdigit() or len(index) > 8 or value is None:
            raise ValueError("Invalid native chart cache point")
        index = int(index)
        if index in points:
            raise ValueError("Duplicate native chart cache point")
        points[index] = value
    return points


def _cache(node):
    """Read an indexed one-level cache without pairing by list position."""
    if node is None:
        return {}
    for path in ("c:strRef/c:strCache", "c:strLit", "c:numRef/c:numCache", "c:numLit"):
        container = node.find(path, NS)
        if container is None:
            continue
        return _cache_points(container)
    return {}


def _category_cache(node):
    levels = node.findall("c:multiLvlStrRef/c:multiLvlStrCache/c:lvl", NS)
    if not levels:
        return _cache(node)
    if len(levels) > 32:
        raise ValueError("Native chart exceeds category hierarchy limit")
    # OOXML stores leaves first. A group label applies from its explicit
    # ordinal up to the next group at that same level.
    leaves, *parents = [_cache_points(level) for level in levels]
    groups = [(sorted(parent), parent) for parent in reversed(parents)]
    paths = {}
    for idx, leaf in leaves.items():
        labels = []
        for starts, parent in groups:
            position = bisect_right(starts, idx) - 1
            labels.append(parent[starts[position]] if position >= 0 else "")
        paths[idx] = tuple([*labels, leaf])
    return paths


def _chart(root):
    chart = root.find("c:chart", NS)
    plot = None if chart is None else chart.find("c:plotArea", NS)
    if plot is None:
        raise ValueError("Native chart has no plot area")
    title = _title(chart.find("c:title", NS))
    series, axes, excerpts, lines = [], {}, [], []

    def record(field, value):
        if value:
            excerpts.append({"field": field, "text": value})

    record("title", title)
    if title:
        lines.append(title)
    for axis in plot:
        if not isinstance(axis.tag, str) or ET.QName(axis).localname not in {"valAx", "catAx", "dateAx", "serAx"}:
            continue
        axis_id = axis.find("c:axId", NS)
        if axis_id is None:
            continue
        key = axis_id.get("val")
        name = _title(axis.find("c:title", NS))
        units = axis.find("c:dispUnits/c:builtInUnit", NS)
        if units is None:
            units = axis.find("c:dispUnits/c:custUnit", NS)
        fmt = axis.find("c:numFmt", NS)
        axes[key] = {"title": name, "display_units": units.get("val") if units is not None else None,
                     "number_format": fmt.get("formatCode") if fmt is not None else None}
        record(f"axes.{key}.title", name)
    for panel in plot:
        if not isinstance(panel.tag, str):
            continue
        native_series = panel.findall("c:ser", NS)
        plot_start = len(series)
        caches = [(plot_start + index, _category_cache(cat))
                  for index, native in enumerate(native_series)
                  if (cat := native.find("c:cat", NS)) is not None]
        shared = None
        if (ET.QName(panel).localname in {"barChart", "bar3DChart", "lineChart", "line3DChart",
                                         "areaChart", "area3DChart", "radarChart", "stockChart"}
                and caches and caches[0][1] and all(c == caches[0][1] for _, c in caches)):
            shared = caches[0]
        explicit = dict(caches)
        for native in native_series:
            name = native.findtext("c:tx/c:v", "", NS) or native.findtext("c:tx/c:strRef/c:strCache/c:pt/c:v", "", NS)
            vals = _cache(native.find("c:val", NS))
            source_index = len(series)
            cats = explicit.get(source_index, {})
            category_source = {"type": "series_cache", "series_index": source_index} if cats else None
            if source_index not in explicit and shared and vals and vals.keys() <= shared[1].keys():
                source_index, cats = shared
                category_source = {"type": "shared_plot_cache", "series_index": source_index}
            axis_ids = [i.get("val") for i in panel.findall("c:axId", NS)]
            number_format = next(iter(native.xpath("./c:val/*/c:numCache/c:formatCode/text() | ./c:val/c:numLit/c:formatCode/text()", namespaces=NS)), None)
            prefix = f"series.{len(series)}"
            record(f"{prefix}.name", name)
            if name:
                lines.append(name)
            for axis_id in axis_ids:
                axis = axes.get(axis_id, {})
                if axis.get("title"):
                    lines.append(axis["title"])
                if axis.get("display_units"):
                    lines.append("Axis display units: " + axis["display_units"])
            if number_format:
                lines.append("Cached value format: " + number_format)
            points = []
            for idx, raw_category in sorted(cats.items()):
                path = raw_category if isinstance(raw_category, tuple) else None
                cat = " / ".join(path) if path and all(path) else ("" if path else raw_category)
                if source_index == len(series):
                    record(f"{prefix}.category.{idx}", cat)
                if name and cat and idx in vals and vals[idx].strip():
                    points.append({"index": idx, "category": cat, "value": vals[idx]})
                    if path:
                        points[-1]["category_path"] = list(path)
                    record(f"{prefix}.value.{idx}", vals[idx])
                    lines.append(f"{cat} | {name} | {vals[idx]}")
                elif cat:
                    lines.append(cat)
            series.append({"name": name, "plot_type": ET.QName(panel).localname, "axis_ids": axis_ids,
                           "category_source": category_source, "number_format": number_format, "points": points})
    return {"title": title, "axes": axes, "series": series}, "\n".join(lines), excerpts


def _ppt_objects(pkg, slide, part, page):
    rels = pkg.relationships(part)
    for shape in _shapes(slide.find("p:cSld/p:spTree", NS)):
        meta = _shape_meta(shape, part)
        text = _body(shape.find("p:txBody", NS))
        if text.strip():
            ph = shape.find("p:nvSpPr/p:nvPr/p:ph", NS)
            if ph is not None and ph.get("type") in ("title", "ctrTitle"):
                page["title"] = text.strip()
            elif ph is None and page["title"] == f"Slide {page['page_number']}":
                # Some publishers detach their title from the master but retain its PowerPoint name.
                prop = shape.find("p:nvSpPr/p:cNvPr", NS)
                if (prop is not None and prop.get("hidden") not in {"1", "true"}
                        and re.fullmatch(r"(?:Title|标题|標題|标题框|العنوان)\s*\d+", prop.get("name", ""), re.I)):
                    page["title"] = text.strip()
            _append(page, "text", text, **meta)
        table = shape.find("a:graphic/a:graphicData/a:tbl", NS)
        if table is not None:
            rows = [[_body(cell.find("a:txBody", NS)) for cell in tr.findall("a:tc", NS)]
                    for tr in table.findall("a:tr", NS)]
            excerpts = [{"field": f"r{r + 1}c{c + 1}", "text": value}
                        for r, row in enumerate(rows) for c, value in enumerate(row) if value.strip()]
            _append(page, "table", "\n".join(" | ".join(row) for row in rows),
                    excerpts=excerpts, table={"rows": rows}, **meta)
        native = shape.find("a:graphic/a:graphicData/c:chart", NS)
        if native is not None:
            chartpart = _related(rels, native.get(f'{{{NS["r"]}}}id'), "chart")
            if chartpart:
                structured, search_text, excerpts = _chart(pkg.xml(chartpart))
                _append(page, "chart", search_text, excerpts=excerpts, chart=structured,
                        **{**meta, "part": chartpart})
        blip = shape.find("p:blipFill/a:blip", NS)
        if blip is not None:
            media = _related(rels, blip.get(f'{{{NS["r"]}}}embed'), "image")
            if media:
                _append(page, "image", "", excerpts=[], **pkg.image_metadata(media),
                        **{**meta, "part": media})
    notespart = _of_type(rels, "notesSlide")
    if notespart:
        for shape in _shapes(pkg.xml(notespart).find("p:cSld/p:spTree", NS)):
            ph = shape.find("p:nvSpPr/p:nvPr/p:ph", NS)
            if ph is not None and ph.get("type") == "body":
                text = _body(shape.find("p:txBody", NS))
                if text.strip():
                    _append(page, "notes", text, **_shape_meta(shape, notespart))


def _ppt_pages(content, context, selection):
    with ZipFile(BytesIO(content)) as archive:
        pkg = _Package(archive)
        manifest_part = _of_type(pkg.relationships(""), "officeDocument")
        if not manifest_part:
            raise ValueError("PowerPoint package is missing its presentation relationship")
        root = pkg.xml(manifest_part)
        if root.tag != f'{{{NS["p"]}}}presentation':
            raise ValueError("Unsupported PowerPoint presentation XML namespace")
        manifest = root.findall("p:sldIdLst/p:sldId", NS)
        rels = pkg.relationships(manifest_part)
        sections = {}
        for i, sec in enumerate(root.findall(".//p14:sectionLst/p14:section", NS), 1):
            for sid in sec.findall("p14:sldIdLst/p14:sldId", NS):
                sections[sid.get("id")] = (i, sec.get("name"))
        for number in _selected(len(manifest), selection):
            ref = manifest[number - 1]
            part = _related(rels, ref.get(f'{{{NS["r"]}}}id'), "slide")
            if part is None:
                raise ValueError("PowerPoint slide relationship is missing")
            section, name = sections.get(ref.get("id"), (0, None))
            page = _page(context, number, section, name, title=f"Slide {number}", part=part)
            _ppt_objects(pkg, pkg.xml(part), part, page)
            yield page


def _pdf_pages(content, context, selection):
    try:
        import pypdfium2 as pdfium
        import pypdfium2.raw as raw
    except ImportError as exc:
        raise RuntimeError("PDF ingestion requires pypdfium2 >= 5.13, < 6") from exc
    with closing(pdfium.PdfDocument(content)) as doc:
        for number in _selected(len(doc), selection):
            page = _page(context, number, title=f"Page {number}")
            with closing(doc[number - 1]) as pdf_page, closing(pdf_page.get_textpage()) as textpage:
                if textpage.count_chars() > MAX_PAGE_TEXT:
                    raise ValueError("PDF page exceeds text limit")
                for slot, obj in enumerate(pdf_page.get_objects(textpage=textpage), 1):
                    if slot > MAX_OBJECTS:
                        raise ValueError("PDF page exceeds object limit")
                    if obj.type not in (raw.FPDF_PAGEOBJ_TEXT, raw.FPDF_PAGEOBJ_IMAGE):
                        continue
                    meta = {"locator": {"page_object": slot, "form_depth": obj.level}}
                    # Nested objects have bounds relative to their containing form.
                    if not obj.level:
                        meta["bounds"] = list(obj.get_bounds())
                    if obj.type == raw.FPDF_PAGEOBJ_TEXT:
                        mode = raw.FPDFTextObj_GetTextRenderMode(obj)
                        if mode in (raw.FPDF_TEXTRENDERMODE_INVISIBLE, raw.FPDF_TEXTRENDERMODE_CLIP,
                                    raw.FPDF_TEXTRENDERMODE_UNKNOWN):
                            continue
                        text = obj.extract()
                        if text.strip():
                            _append(page, "text", text, **meta)
                    else:
                        size = raw.FPDFImageObj_GetImageDataRaw(obj, None, 0)
                        if size > MAX_ASSET_BYTES:
                            raise ValueError("PDF image exceeds encoded stream limit")
                        if size:
                            _append(page, "image", "", excerpts=[], asset_hash_scope="pdf_encoded_stream",
                                    asset_sha256=hashlib.sha256(obj.get_data()).hexdigest(), **meta)
            yield page


def extract_pages(path, source_id, *, expected_sha256=None, page_numbers=None, source_uri=None, language=None):
    """Return versioned page dictionaries in original order, from one bounded read.

    `source_id` is an opaque caller-assigned key. A provided publisher URI
    must be a credential-free HTTP(S) locator. Hash mismatches and unsupported
    selections fail atomically. A missing section is represented by section 0.
    """
    if not isinstance(source_id, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,159}", source_id):
        raise ValueError("Source ID must be a stable, path-free identifier")
    path = Path(path)
    kind = path.suffix.lower().lstrip(".")
    if kind not in {"pdf", "pptx"}:
        raise ValueError("Supported original formats are PPTX and PDF")
    if source_uri is not None:
        validate_source_uri(source_uri)
    if language is not None and not re.fullmatch(r"[A-Za-z]{2,8}(?:-[A-Za-z0-9]{1,8})*", language):
        raise ValueError("Invalid language tag")
    content = read_bounded(path)
    digest = hashlib.sha256(content).hexdigest()
    if expected_sha256 is not None and (not isinstance(expected_sha256, str) or expected_sha256.lower() != digest):
        raise ValueError("Original source SHA-256 mismatch")
    context = _identity(source_id, digest, kind)
    if source_uri:
        context["source_uri"] = source_uri
    if language:
        context["language"] = language
    extractor = _ppt_pages if kind == "pptx" else _pdf_pages
    pages = []
    total_chars = total_objects = total_bytes = 0
    try:
        for page in extractor(content, context, page_numbers):
            total_chars += page.pop("_text_chars", 0)
            total_bytes += page.pop("_record_bytes", 0)
            total_objects += len(page["objects"])
            if total_chars > MAX_TOTAL_TEXT:
                raise ValueError("Original source exceeds extracted text limits")
            if total_objects > MAX_TOTAL_OBJECTS:
                raise ValueError("Original source exceeds the extracted object limit")
            if total_bytes > MAX_TOTAL_RECORD_BYTES:
                raise ValueError("Original source exceeds the structured record limit")
            pages.append(page)
    except (BadZipFile, ET.XMLSyntaxError) as exc:
        raise ValueError("Invalid PowerPoint package") from exc
    return pages


def _identity(source_id, digest, kind):
    key = hashlib.sha256((source_id + "\0" + digest).encode()).hexdigest()
    return {"document_id": f"ev1-{key}", "source_id": source_id, "source_sha256": digest, "kind": kind}


def read_visual_asset(path, page_record, object_id) -> bytes:
    """Resolve an original PPTX picture in a single digest-verified snapshot.

    PDF image identities refer to encoded streams. Decoding PDF masks, color
    spaces and filters into a stand-alone image requires a separate renderer.
    """
    path = Path(path)
    if path.suffix.lower() != ".pptx" or page_record.get("kind") != "pptx":
        raise ValueError("Standalone original image export requires a PPTX embedded picture")
    content = read_bounded(path)
    digest = hashlib.sha256(content).hexdigest()
    if digest != page_record.get("source_sha256"):
        raise ValueError("Original source SHA-256 mismatch")
    source_id = page_record.get("source_id")
    if not isinstance(source_id, str):
        raise ValueError("Missing source identity")
    context = _identity(source_id, digest, "pptx")
    original, = _ppt_pages(content, context, [page_record.get("page_number")])
    if any(page_record.get(k) != original[k] for k in ("page_id", "document_id", "part")):
        raise ValueError("Original slide identity mismatch")
    expected = [o for o in page_record.get("objects", []) if o.get("object_id") == object_id]
    actual = next((o for o in original["objects"] if o["object_id"] == object_id and o["kind"] == "image"), None)
    if len(expected) != 1 or actual is None or any(
            expected[0].get(k) != actual.get(k)
            for k in ("kind", "part", "shape_id", "asset_sha256", "asset_hash_scope", "asset_mime_type")):
        raise ValueError("Original picture relationship or asset identity mismatch")
    with ZipFile(BytesIO(content)) as archive:
        return _Package(archive).data(actual["part"], MAX_ASSET_BYTES)
