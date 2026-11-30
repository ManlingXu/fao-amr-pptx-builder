"""Build an editable PPTX from the dependency graph of explicitly selected slides."""
from __future__ import annotations

import hashlib
import io
import json
import os
import posixpath
import re
import struct
import tempfile
from collections import defaultdict
from contextlib import ExitStack
from copy import deepcopy
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit
from zipfile import BadZipFile, ZIP_DEFLATED, ZipFile

from lxml import etree as ET

P = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
CT = "{http://schemas.openxmlformats.org/package/2006/content-types}"
REL = "{http://schemas.openxmlformats.org/package/2006/relationships}"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
RID = "{" + R + "}id"
PRES = "ppt/presentation.xml"
MAIN = "application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"
SLIDE = "application/vnd.openxmlformats-officedocument.presentationml.slide+xml"
COMMENTS = "application/vnd.openxmlformats-officedocument.presentationml.comments+xml"
COMMENT_AUTHORS = "application/vnd.openxmlformats-officedocument.presentationml.commentAuthors+xml"
XSHEET = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
MAX_PART = 128 * 1024**2
MAX_TOTAL = 512 * 1024**2
CHART = "{http://schemas.openxmlformats.org/drawingml/2006/chart}"
INK = "{http://www.w3.org/2003/InkML}"
SHEET = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
XLSM = "application/vnd.ms-excel.sheet.macroenabled.12"
DRAWING_EXTENSIONS = {"chartUserShapes", "customXml", "hdphoto", "tags", "model3d"}

# Other selected-slide dependencies fail explicitly. A catch-all copy could import
# embedded decks, comments, custom XML, or active content into a shared draft.
NATIVE = {
    "slide", "slideLayout", "slideMaster", "notesSlide", "notesMaster", "theme",
    "themeOverride", "image", "chart", "chartStyle", "chartColorStyle", "package",
    "diagramData", "diagramLayout", "diagramQuickStyle", "diagramColors", "diagramDrawing",
    "audio", "video", "media", "font", "hyperlink",
}


def _parse(blob):
    parser = ET.XMLParser(resolve_entities=False, load_dtd=False, no_network=True, huge_tree=False)
    node = ET.fromstring(blob, parser)
    if node.getroottree().docinfo.doctype:
        raise ValueError("DTDs are unsupported in Office XML.")
    return node


def _xml(node):
    return ET.tostring(node, encoding="UTF-8", xml_declaration=True, standalone=True)


def _uint(value):
    return bool(re.fullmatch(r"0|[1-9][0-9]{0,9}", value or "") and int(value) <= 4294967295)


def _classic_comments(data):
    root = _parse(data)
    if root.tag != P+"cmLst" or root.attrib or not len(root):
        raise ValueError("Unsupported slide comment list.")
    for comment in root:
        if (comment.tag != P+"cm" or set(comment.attrib) - {"authorId", "idx", "dt"}
                or not _uint(comment.get("authorId")) or not _uint(comment.get("idx"))
                or len(comment) not in {2, 3}):
            raise ValueError("Unsupported slide comment.")
        pos, text = comment[:2]
        if (pos.tag != P+"pos" or set(pos.attrib) != {"x", "y"} or len(pos)
                or not all(re.fullmatch(r"-?[0-9]{1,10}", v) for v in pos.attrib.values())
                or text.tag != P+"text" or text.attrib or len(text)):
            raise ValueError("Unsupported comment position or text.")
        if len(comment) == 3:
            extensions = comment[2]
            if extensions.tag != P+"extLst" or extensions.attrib or len(extensions) != 1:
                raise ValueError("Unsupported slide comment extension list.")
            ext = extensions[0]
            if (ext.tag != P+"ext" or ext.attrib != {"uri": "{C676402C-5697-4E1C-873F-D02D1690AC5C}"}
                    or len(ext) != 1):
                raise ValueError("Unsupported slide comment extension.")
            info = ext[0]
            if (info.tag != "{http://schemas.microsoft.com/office/powerpoint/2012/main}threadingInfo"
                    or set(info.attrib) != {"timeZoneBias"} or len(info)
                    or not re.fullmatch(r"-?[0-9]{1,4}", info.get("timeZoneBias"))):
                raise ValueError("Unsupported comment threading data.")
    return root


def _validate_drawing_extension(source, owner, owner_type, rid, kind, target, external):
    """Recognize specific embedded publisher drawing formats and reject unknown payloads."""
    name = kind.rsplit("/", 1)[-1]
    drawing = "application/vnd.openxmlformats-officedocument.drawingml."
    expected = {
        "chartUserShapes": (R+"/chartUserShapes", drawing+"chart+xml", drawing+"chartshapes+xml"),
        "customXml": (R+"/customXml", SLIDE, "application/inkml+xml"),
        "hdphoto": ("http://schemas.microsoft.com/office/2007/relationships/hdphoto", SLIDE, "image/vnd.ms-photo"),
        "tags": (R+"/tags", SLIDE, "application/vnd.openxmlformats-officedocument.presentationml.tags+xml"),
        "model3d": ("http://schemas.microsoft.com/office/2017/06/relationships/model3d", SLIDE, "model/gltf.binary"),
    }
    # Office uses the same HD Photo edit layer on inherited layout pictures.
    expected_owner = SLIDE if name == "hdphoto" and owner_type.endswith(".slideLayout+xml") else owner_type
    if external or (kind,expected_owner,source.mime(target)) != expected[name]:
        raise ValueError(f"Unsupported owner, source or content type for {name}.")
    element,attribute={
        "chartUserShapes":(CHART+"userShapes",RID),"customXml":(P+"contentPart",RID),
        "hdphoto":("{http://schemas.microsoft.com/office/drawing/2010/main}imgLayer","{"+R+"}embed"),
        "tags":(P+"tags",RID),
        "model3d":("{http://schemas.microsoft.com/office/drawing/2017/model3d}model3d","{"+R+"}embed"),
    }[name]
    if owner is None or not any(e.get(attribute)==rid for e in owner.iter(element)):
        raise ValueError(f"Missing original {name} drawing reference.")
    nested = source.rels(target)
    if nested and (name!="chartUserShapes" or any(k!=R+"/image" or ext for k,_,ext in nested.values())):
        raise ValueError(f"Unsupported nested {name} dependency.")
    data = source.zip.read(target)
    if name == "model3d":
        _validate_static_model(data)
        return
    if name=="hdphoto":
        if len(data)<20 or not data.startswith(b"II\xbc\x01"):
            raise ValueError("Invalid embedded HD Photo image.")
        ifd=struct.unpack_from("<I",data,4)[0]
        if not 8<=ifd<=len(data)-6:
            raise ValueError("Invalid embedded HD Photo directory.")
        count=struct.unpack_from("<H",data,ifd)[0]
        if ifd+6+count*12>len(data):
            raise ValueError("Invalid embedded HD Photo directory length.")
        fields={}
        for i in range(count):
            tag,dtype,num,value=struct.unpack_from("<HHII",data,ifd+2+12*i)
            if dtype==4 and num==1:
                fields[tag]=value
        start,length=fields.get(0xbcc0,0),fields.get(0xbcc1,0)
        if (not fields.get(0xbc80) or not fields.get(0xbc81) or not 8<=start<=len(data)-8
                or not 8<=length<=len(data)-start or data[start:start+8]!=b"WMPHOTO\x00"):
            raise ValueError("Invalid embedded HD Photo codestream.")
        return
    root = _parse(data)
    if name=="tags":
        if (root.tag!=P+"tagLst" or root.attrib or (root.text or "").strip() or len(root)>1024 or any(
                tag.tag!=P+"tag" or len(tag) or set(tag.attrib)!={"name","val"}
                or (tag.text or "").strip() or (tag.tail or "").strip()
                or len(tag.get("name"))>256 or len(tag.get("val"))>4096 for tag in root)):
            raise ValueError("Unsupported slide tag metadata.")
    elif name=="customXml":
        names={"ink","definitions","context","inkSource","traceFormat","channel","channelProperties",
               "channelProperty","timestamp","brush","brushProperty","trace","traceGroup"}
        attributes={"name","type","min","max","units","channel","value","timeString","contextRef","brushRef",
                    "{http://www.w3.org/XML/1998/namespace}id"}
        valid_tags={INK+n for n in names}
        if root.tag!=INK+"ink" or any(
                not isinstance(e.tag,str) or e.tag not in valid_tags or not set(e.attrib)<=attributes
                or any(not re.fullmatch(r"#[\w.-]+",v) for k,v in e.attrib.items() if k.endswith("Ref"))
                for e in root.iter()):
            raise ValueError("Unsupported InkML elements, attributes or nonlocal references.")
    else:
        _validate_chart_shapes(root)


def _validate_chart_shapes(root):
    namespaces = {CHART[1:-1], A[1:-1], "http://schemas.openxmlformats.org/drawingml/2006/chartDrawing",
                  "http://schemas.microsoft.com/office/drawing/2014/main"}
    hidden = {"{http://schemas.microsoft.com/office/drawing/2010/main}" + tag for tag in ("hiddenFill", "hiddenLine")}
    decorative = "{http://schemas.microsoft.com/office/drawing/2017/decorative}decorative"
    if root.tag != CHART+"userShapes" or any(
            not isinstance(e.tag, str) or (ET.QName(e).namespace not in namespaces and e.tag not in hidden
                and not (e.tag == decorative and not len(e) and set(e.attrib) == {"val"}
                         and e.get("val") in {"0","1","true","false"}))
            or e.get("macro") or e.get("textlink") or e.get("action") for e in root.iter()):
        raise ValueError("Unsupported chart drawing, macro or linked text.")


def _validate_static_model(data):
    """Keep the original single-buffer GLB. No external resources or custom extensions."""
    if len(data) < 28:
        raise ValueError("Invalid binary 3D model.")
    magic, version, length, size, kind = struct.unpack_from("<4sIII4s", data)
    end = 20 + size
    if (magic != b"glTF" or version != 2 or length != len(data) or kind != b"JSON"
            or size % 4 or size > 1_048_576 or end + 8 > length):
        raise ValueError("Invalid binary 3D model header.")
    binary_size, kind = struct.unpack_from("<I4s", data, end)
    if kind != b"BIN\0" or binary_size % 4 or end + 8 + binary_size != length:
        raise ValueError("Invalid binary 3D geometry chunk.")
    model = json.loads(data[20:end].decode("utf-8"))
    sections = {"asset","scene","scenes","nodes","meshes","materials","buffers","bufferViews","accessors",
                "images","textures","samplers","extensionsUsed","extensionsRequired"}
    extension = "KHR_materials_pbrSpecularGlossiness"
    if (not isinstance(model, dict) or set(model) - sections or model["asset"]["version"] != "2.0"
            or any(set(model.get(k, [])) - {extension} for k in ("extensionsUsed","extensionsRequired"))):
        raise ValueError("Unsupported 3D model extension or scene type.")
    pending = [model]
    while pending:
        obj = pending.pop()
        if isinstance(obj, dict):
            if "uri" in obj or "extras" in obj or set(obj.get("extensions", {})) - {extension}:
                raise ValueError("3D model contains external resources or unsupported extensions.")
            pending.extend(obj.values())
        elif isinstance(obj, list):
            pending.extend(obj)
    buffers = model["buffers"]
    if (len(buffers) != 1 or set(buffers[0]) != {"byteLength"}
            or not 0 <= binary_size - buffers[0]["byteLength"] <= 3):
        raise ValueError("The 3D model needs one embedded geometry buffer.")
    views = model["bufferViews"]
    for view in views:
        offset, size = view.get("byteOffset", 0), view["byteLength"]
        if view["buffer"] != 0 or offset < 0 or size <= 0 or offset + size > buffers[0]["byteLength"]:
            raise ValueError("3D geometry points outside the embedded buffer.")
    for image in model.get("images", []):
        if image.get("mimeType") not in {"image/png", "image/jpeg"} or not 0 <= image["bufferView"] < len(views):
            raise ValueError("A 3D texture does not reference an embedded picture.")


def _rels_name(part):
    directory, name = posixpath.split(part)
    return posixpath.join(directory, "_rels", name + ".rels")


def _check_zip(z, *, selectable_presentation=False):
    entries, seen, total = z.infolist(), set(), 0
    if len(entries) > 20000:
        raise ValueError("Office ZIP contains too many entries.")
    for item in entries:
        name = item.filename.rstrip("/")
        components = name.split("/")
        if (any(c in ("", ".", "..") for c in components) or "\\" in name or ":" in name
                or "%" in unquote(name) or any(c in (".", "..") for c in unquote(name).split("/"))
                or any(ord(c) < 32 for c in name) or name.casefold() in seen):
            raise ValueError("Invalid or duplicate Office ZIP part path.")
        seen.add(name.casefold())
        if item.flag_bits & 1:
            raise ValueError("Encrypted Office packages are unsupported.")
        if any(token in name.casefold() for token in ("vbaproject", "activex/", "vbadata", "macrosheets/")):
            raise ValueError("Macro-enabled or active Office content is unsupported.")
        total += item.file_size
        if item.file_size > MAX_PART or total > MAX_TOTAL:
            raise ValueError("Office package exceeds supported uncompressed size.")
    types = _parse(z.read("[Content_Types].xml"))
    if types.tag != CT + "Types":
        raise ValueError("Invalid Office content type manifest.")
    for entry in types:
        mime = entry.get("ContentType", "").lower()
        if (selectable_presentation and mime == XLSM and entry.tag == CT+"Default"
                and entry.get("Extension", "").lower() == "xlsm"):
            # A different slide may own this attachment. copy() refuses it on
            # every reachable path; output MIME declarations are built afresh.
            continue
        if any(word in mime for word in ("macroenabled", "vba", "activex")):
            raise ValueError("Macro-enabled or active Office content is unsupported.")
    return types


def _resolve(part, target, names):
    uri = urlsplit(target)
    decoded = unquote(uri.path)
    if (uri.scheme or uri.netloc or uri.query or uri.fragment or not decoded
            or "\\" in decoded or ":" in decoded or any(ord(c) < 32 for c in decoded)):
        raise ValueError("Unsupported internal Office relationship URI.")
    name = (posixpath.normpath(decoded[1:]) if decoded.startswith("/") else
            posixpath.normpath(posixpath.join(posixpath.dirname(part), decoded)))
    if name.startswith("../") or name not in names:
        raise ValueError("Office relationship resolves outside the package or to a missing part.")
    return name


def _read_rels(z, names, part):
    name = _rels_name(part)
    if name not in names:
        return {}
    node = _parse(z.read(name))
    if node.tag != REL+"Relationships":
        raise ValueError("Invalid relationship file.")
    result = {}
    for rel in node:
        rid, kind, target = (rel.attrib[key] for key in ("Id", "Type", "Target"))
        if rid in result or rel.tag != REL+"Relationship" or not rid:
            raise ValueError("Invalid or duplicate Office relationship.")
        mode = rel.get("TargetMode", "Internal")
        if mode not in {"Internal", "External"}:
            raise ValueError("Invalid relationship target mode.")
        external = mode == "External"
        result[rid] = kind, target if external else _resolve(part, target, names), external
    return result


def _validate_workbook(z):
    """Accept self-contained worksheet data only. The whole embedded ZIP is copied."""
    types = _check_zip(z)
    names = {item.filename for item in z.infolist() if not item.is_dir()}
    overrides = {unquote(n.attrib["PartName"]).lstrip("/"): n.attrib["ContentType"]
                 for n in types if n.tag == CT+"Override"}
    defaults = {n.attrib["Extension"].lower(): n.attrib["ContentType"]
                for n in types if n.tag == CT+"Default"}
    office = "application/vnd.openxmlformats-officedocument."
    sheet = office + "spreadsheetml."
    core = "http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties"
    allowed = {
        R+"/officeDocument": XSHEET+".main+xml",
        R+"/worksheet": sheet+"worksheet+xml",
        R+"/styles": sheet+"styles+xml",
        R+"/sharedStrings": sheet+"sharedStrings+xml",
        R+"/table": sheet+"table+xml",
        R+"/calcChain": sheet+"calcChain+xml",
        R+"/theme": office+"theme+xml",
        R+"/extended-properties": office+"extended-properties+xml",
        R+"/custom-properties": office+"custom-properties+xml",
        core: "application/vnd.openxmlformats-package.core-properties+xml",
    }
    nested_types={
        R+"/pivotCacheDefinition":((XSHEET+".main+xml",sheet+"pivotTable+xml"),
                                    sheet+"pivotCacheDefinition+xml",SHEET+"pivotCacheDefinition"),
        R+"/pivotTable":((sheet+"worksheet+xml",),sheet+"pivotTable+xml",SHEET+"pivotTableDefinition"),
        R+"/pivotCacheRecords":((sheet+"pivotCacheDefinition+xml",),sheet+"pivotCacheRecords+xml",SHEET+"pivotCacheRecords"),
        R+"/chartsheet":((XSHEET+".main+xml",),sheet+"chartsheet+xml",SHEET+"chartsheet"),
        R+"/drawing":((sheet+"worksheet+xml",sheet+"chartsheet+xml"),office+"drawing+xml",
                      "{http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing}wsDr"),
        R+"/chart":((office+"drawing+xml",),office+"drawingml.chart+xml",CHART+"chartSpace"),
        R+"/chartUserShapes":((office+"drawingml.chart+xml",),office+"drawingml.chartshapes+xml",CHART+"userShapes"),
        R+"/themeOverride":((office+"drawingml.chart+xml",),office+"themeOverride+xml",A+"themeOverride"),
        "http://schemas.microsoft.com/office/2011/relationships/chartStyle":(
            (office+"drawingml.chart+xml",),"application/vnd.ms-office.chartstyle+xml",
            "{http://schemas.microsoft.com/office/drawing/2012/chartStyle}chartStyle"),
        "http://schemas.microsoft.com/office/2011/relationships/chartColorStyle":(
            (office+"drawingml.chart+xml",),"application/vnd.ms-office.chartcolorstyle+xml",
            "{http://schemas.microsoft.com/office/drawing/2012/chartStyle}colorStyle"),
    }
    def content_type(path):
        return overrides.get(path,defaults.get(path.rsplit(".",1)[-1].lower()))
    forbidden = {"externalReference", "externalBook", "ddeLink", "oleLink", "oleObject",
                 "connections", "queryTable", "webPublishObject"}
    pending = [""]
    processed = set()
    local_worksheets = set()
    retained = {"[Content_Types].xml"}
    while pending:
        part = pending.pop()
        if part in processed:
            continue
        processed.add(part)
        rels = _read_rels(z, names, part)
        relfile = _rels_name(part)
        if relfile in names:
            retained.add(relfile)
        if not part:
            main = [t for k, t, ext in rels.values() if k == R+"/officeDocument" and not ext]
            if main != ["xl/workbook.xml"]:
                raise ValueError("Expected a standard embedded XLSX workbook.")
        else:
            retained.add(part)
            node = _parse(z.read(part))
            if part == "xl/workbook.xml":
                local_worksheets = {tab.get("name") for tab in node.findall(SHEET+"sheets/"+SHEET+"sheet")
                                    if rels.get(tab.get(RID), (None,))[0] == R+"/worksheet"}
            if node.tag == SHEET+"pivotCacheDefinition":
                sources = node.findall(SHEET+"cacheSource")
                if len(sources) != 1 or sources[0].attrib != {"type":"worksheet"} or len(sources[0]) != 1:
                    raise ValueError("Pivot data requires one source worksheet in the embedded workbook.")
                reference = sources[0][0]
                cell = r"\$?[A-Z]{1,3}\$?[1-9][0-9]{0,6}"
                if (reference.tag != SHEET+"worksheetSource" or set(reference.attrib) != {"sheet","ref"}
                        or reference.get("sheet") not in local_worksheets
                        or not re.fullmatch(rf"{cell}(?::{cell})?", reference.get("ref", ""))):
                    raise ValueError("Pivot data points outside a local worksheet range.")
            for el in node.iter():
                if not isinstance(el.tag, str):
                    continue
                if ET.QName(el).localname in forbidden or el.get("macro") or el.get("textlink") or el.get("action"):
                    raise ValueError("External data and embedded objects in chart workbooks are unsupported.")
                for key, value in el.attrib.items():
                    if key.startswith("{"+R+"}") and value and value not in rels:
                        raise ValueError("An embedded worksheet part references a missing relationship.")
        for rid, (kind, target, external) in rels.items():
            if not external and kind == R+"/image":
                from PIL import Image
                if (content_type(part) not in {office+"drawing+xml",office+"drawingml.chartshapes+xml"}
                        or content_type(target) not in {"image/png","image/jpeg"}
                        or not any(e.get("{"+R+"}embed") == rid for e in node.iter(A+"blip"))
                        or _read_rels(z,names,target)):
                    raise ValueError("Unsupported worksheet drawing image.")
                with z.open(target) as part_file, Image.open(part_file) as picture:
                    if Image.MIME.get(picture.format) != content_type(target) or picture.width*picture.height > 16_000_000:
                        raise ValueError("Unsupported worksheet picture format or dimensions.")
                    picture.verify()
                retained.add(target)
                continue
            if not external and kind == R+"/printerSettings":
                if (content_type(part) not in {sheet+"worksheet+xml", sheet+"chartsheet+xml"}
                        or content_type(target) != sheet+"printerSettings" or _read_rels(z,names,target)
                        or not any(e.get(RID) == rid for e in node.iter(SHEET+"pageSetup"))):
                    raise ValueError("Invalid worksheet printer settings relationship.")
                data = z.read(target)
                # DEVMODEW has a 220-byte public header followed immediately
                # by the declared printer-specific data. Never load a driver.
                if len(data) < 220:
                    raise ValueError("Invalid worksheet print settings header.")
                version, _, size, extra = struct.unpack_from("<HHHH",data,64)
                if version != 0x401 or size != 220 or len(data) != size + extra:
                    raise ValueError("Invalid worksheet print settings size.")
                retained.add(target)
                continue
            if not part and not external and kind=="http://schemas.openxmlformats.org/package/2006/relationships/metadata/thumbnail":
                from PIL import Image
                if (not target.startswith("docProps/") or content_type(target) not in {"image/jpeg","image/png"}
                        or _read_rels(z,names,target)):
                    raise ValueError("Unsupported chart workbook thumbnail.")
                with z.open(target) as part_file, Image.open(part_file) as preview:
                    if Image.MIME.get(preview.format)!=content_type(target) or preview.width*preview.height>16_000_000:
                        raise ValueError("Unsupported chart workbook thumbnail format or dimensions.")
                    preview.verify()
                retained.add(target)
                continue
            if not external and kind in nested_types:
                owners,mime,tag=nested_types[kind]
                drawing = _parse(z.read(target))
                if content_type(part) not in owners or content_type(target)!=mime or drawing.tag!=tag:
                    raise ValueError("Invalid nested chart or worksheet drawing in workbook.")
                if kind == R+"/chartUserShapes":
                    _validate_chart_shapes(drawing)
                pending.append(target)
                continue
            if external or kind not in allowed:
                raise ValueError("External links, connections and attachments in chart workbooks are unsupported.")
            if content_type(target) != allowed[kind]:
                raise ValueError("Embedded workbook relationship has an incompatible part type.")
            pending.append(target)
    if retained != names:
        raise ValueError("Embedded chart workbook contains an unsupported unreferenced part.")


def _relations():
    return ET.Element(REL + "Relationships", nsmap={None: REL[1:-1]})


def _rel(root, rid, kind, target, external=False):
    node = ET.SubElement(root, REL + "Relationship", Id=rid, Type=kind, Target=target)
    if external:
        node.set("TargetMode", "External")


def _dims(node):
    if node is None:
        raise ValueError("Presentation is missing its slide or notes dimensions.")
    result = tuple(int(node.attrib[k]) for k in ("cx", "cy"))
    if min(result) <= 0:
        raise ValueError("Invalid PowerPoint page dimensions.")
    return result


class _Source:
    def __init__(self, z):
        self.zip = z
        self.names = set(z.namelist())
        types = _check_zip(z, selectable_presentation=True)
        self.defaults = {n.get("Extension", "").lower(): n.get("ContentType") for n in types if n.tag == CT+"Default"}
        self.overrides = {unquote(n.get("PartName", "")).lstrip("/"): n.get("ContentType")
                          for n in types if n.tag == CT+"Override"}
        documents = [target for kind, target, external in self.rels("").values()
                     if kind == R+"/officeDocument" and not external]
        if documents != [PRES] or self.mime(PRES) != MAIN:
            raise ValueError("Expected a standard .pptx presentation.")
        self.root = _parse(z.read(PRES))
        if self.root.tag != P+"presentation":
            raise ValueError("Only transitional PowerPoint OOXML is supported.")
        self.manifest = self.rels(PRES)
        self.slides = []
        for entry in self.root.findall(P+"sldIdLst/"+P+"sldId"):
            kind, target, external = self.manifest[entry.attrib[RID]]
            if external or kind != R+"/slide" or self.mime(target) != SLIDE:
                raise ValueError("Invalid source slide relationship.")
            self.slides.append(target)
        self.selected = set()
        self.layouts = set()
        self.faces = set()
        self.table_ids = set()
        self.default_table = False
        self.graph_hashes = {}

    def mime(self, name):
        mime = self.overrides.get(name) or self.defaults.get(name.rsplit(".", 1)[-1].lower())
        if not mime:
            raise ValueError("Office part is missing its content type.")
        return mime

    def rels(self, part):
        return _read_rels(self.zip, self.names, part)

    def comment_authors(self):
        parts = [(t, ext) for k, t, ext in self.manifest.values() if k == R+"/commentAuthors"]
        if len(parts) != 1 or parts[0][1]:
            raise ValueError("Classic comments require one embedded author list.")
        part = parts[0][0]
        if self.mime(part) != COMMENT_AUTHORS or self.rels(part):
            raise ValueError("Unsupported comment author part.")
        root = _parse(self.zip.read(part))
        if root.tag != P+"cmAuthorLst" or root.attrib:
            raise ValueError("Unsupported comment author list.")
        by_id = {}
        for author in root:
            key = author.get("id")
            if author.tag != P+"cmAuthor" or not _uint(key) or key in by_id:
                raise ValueError("Invalid or duplicate comment author.")
            by_id[key] = author
        return by_id

    def select(self, number):
        if type(number) is not int or not 1 <= number <= len(self.slides):
            raise ValueError("Slide number must be a valid 1-based integer.")
        name = self.slides[number-1]
        if name in self.selected:
            raise ValueError("Duplicate slide selection.")
        self.selected.add(name)
        layouts = [t for k, t, ext in self.rels(name).values() if k == R+"/slideLayout" and not ext]
        if len(layouts) != 1:
            raise ValueError("A selected slide needs exactly one layout.")
        self.layouts.update(layouts)
        return name

    def dependency_hash(self, part, path=()):
        """Notes masters are presentation-wide. Coalesce only identical source graphs."""
        if part not in self.graph_hashes:
            if part in path or len(path) > 32:
                raise ValueError("Unexpected cycle in notes master dependencies.")
            h = hashlib.sha256(self.zip.read(part))
            for rid, (kind, target, external) in sorted(self.rels(part).items()):
                h.update(repr((rid, kind, external)).encode())
                h.update(target.encode() if external else self.dependency_hash(target, (*path, part)))
            self.graph_hashes[part] = h.digest()
        return self.graph_hashes[part]

    def collect_styles(self, root):
        self.faces.update(n.get("typeface").casefold() for n in root.iter() if n.get("typeface"))
        for table in root.iter(A+"tbl"):
            style = table.find(A+"tblPr/"+A+"tableStyleId")
            if style is not None and style.text:
                self.table_ids.add(style.text)
            else:
                self.default_table = True


class _Draft:
    def __init__(self, archive, *, native_reuse=False):
        self.z = archive
        self.native_reuse = native_reuse
        self.types = ET.Element(CT+"Types", nsmap={None: CT[1:-1]})
        ET.SubElement(self.types, CT+"Default", Extension="rels",
                      ContentType="application/vnd.openxmlformats-package.relationships+xml")
        self.parts = {}
        self.taken = {PRES}
        self.counts = defaultdict(int)
        self.masters = []
        self.notes = None
        self.notes_hash = None
        self.next_master_id = 2147483648
        self.warnings = set()
        self.total = 0
        self.root_rels = _relations()
        self.comment_authors = ET.Element(P+"cmAuthorLst", nsmap={"p": P[1:-1]})
        self.author_ids = {}
        self.used_author_ids = set()
        self.comment_indices = set()

    def write(self, name, data, mime=None):
        self.total += len(data)
        if self.total > MAX_TOTAL:
            raise ValueError("Draft exceeds the supported uncompressed size.")
        self.z.writestr(name, data)
        if mime:
            ET.SubElement(self.types, CT+"Override", PartName="/" + quote(name, safe="/"), ContentType=mime)

    def allocate(self, old):
        prefix, ext = posixpath.splitext(old)
        stem = re.sub(r"[0-9]+$", "", prefix)
        while True:
            key = stem.casefold(), ext.casefold()
            self.counts[key] += 1
            candidate = f"{stem}{self.counts[key]}{ext}"
            if candidate.casefold() not in self.taken:
                self.taken.add(candidate.casefold())
                return candidate

    def global_rel(self, kind, part):
        rid = f"rId{len(self.root_rels)+1}"
        _rel(self.root_rels, rid, R+"/"+kind, quote(posixpath.relpath(part, "ppt"), safe="/"))
        return rid

    def master_id(self):
        value = self.next_master_id
        self.next_master_id += 1
        return str(value)

    def copy_comments(self, source, part):
        if source.mime(part) != COMMENTS or source.rels(part):
            raise ValueError("Unsupported slide comment dependency.")
        data = source.zip.read(part)
        comments = _classic_comments(data)
        authors = source.comment_authors()
        changed = False
        for comment in comments:
            original = comment.attrib["authorId"]
            author = authors.get(original)
            index = comment.attrib["idx"]
            if (author is None or len(author) or set(author.attrib) != {"id", "name", "initials", "lastIdx", "clrIdx"}
                    or not _uint(author.get("lastIdx")) or not _uint(author.get("clrIdx"))
                    or int(index) > int(author.get("lastIdx"))):
                raise ValueError("Missing or unsupported selected comment author.")
            key = source, original
            if key not in self.author_ids:
                out_id = original
                if out_id in self.used_author_ids:
                    candidate = len(self.used_author_ids)
                    while str(candidate) in self.used_author_ids:
                        candidate += 1
                    out_id = str(candidate)
                self.author_ids[key] = out_id
                self.used_author_ids.add(out_id)
                ET.SubElement(self.comment_authors, P+"cmAuthor", {**author.attrib, "id": out_id})
            out_id = self.author_ids[key]
            if (out_id, index) in self.comment_indices:
                raise ValueError("Duplicate selected comment index for one author.")
            self.comment_indices.add((out_id, index))
            if out_id != original:
                comment.set("authorId", out_id)
                changed = True
        dest = self.allocate(part)
        self.write(dest, _xml(comments) if changed else data, COMMENTS)
        return dest

    def copy(self, source, part, depth=0):
        if (source, part) in self.parts:
            return self.parts[source, part]
        if depth > 48:
            raise ValueError("Office part dependencies are too deeply nested.")
        mime = source.mime(part)
        if mime.lower() == XLSM or part.lower().endswith(".xlsm"):
            raise ValueError("Macro-enabled chart workbooks are unsupported.")
        if mime == SLIDE and part not in source.selected:
            raise ValueError("An unexpected dependency references an unselected slide.")
        if mime.endswith("notesMaster+xml"):
            digest = source.dependency_hash(part)
            if self.notes:
                if digest != self.notes_hash and not self.native_reuse:
                    raise ValueError("Different notes master designs cannot be combined without changing notes formatting.")
                if digest != self.notes_hash:
                    self.warnings.add("The presentation uses one notes master. The original speaker notes and their content are retained.")
                self.parts[source, part] = self.notes
                return self.notes
            self.notes_hash = digest
        dest = self.parts[source, part] = self.allocate(part)
        if mime.endswith("slideMaster+xml"):
            self.masters.append(dest)
        if mime.endswith("notesMaster+xml"):
            self.notes = dest
        raw = source.zip.read(part)
        is_xml = mime.endswith("+xml") or mime.endswith("/xml") or part.endswith((".xml", ".svg"))
        node = _parse(raw) if is_xml else None
        changed = False
        if node is not None:
            source.collect_styles(node)
        rels = _relations()
        original_rels = source.rels(part)
        for rid, (kind, target, external) in original_rels.items():
            short = kind.rsplit("/", 1)[-1]
            if short == "comments":
                if (kind != R+"/comments" or external or mime != SLIDE or part not in source.selected
                        or sum(k == kind for k, _, _ in original_rels.values()) != 1):
                    raise ValueError("Unsupported slide comment relationship.")
                dependency = self.copy_comments(source, target)
                _rel(rels, rid, kind, quote(posixpath.relpath(dependency, posixpath.dirname(dest)), safe="/"))
                continue
            # These two UK-VARSS editions contain this exact 1,536-byte empty
            # compound file: only a zero-size Root Entry, with no data streams.
            # Preserve it as-is, without broadening support to arbitrary OLE.
            empty_chart_link = (short == "oleObject" and not external and mime.endswith("drawingml.chart+xml")
                                and source.mime(target) == "application/vnd.openxmlformats-officedocument.oleObject"
                                and hashlib.sha256(source.zip.read(target)).hexdigest() ==
                                "1dc0c8d7304c177ad0e74d3d2f1002eb773f4b180685a7df6bbe75ccc24b0164")
            if empty_chart_link:
                self.warnings.add("An original chart includes cached values and an empty data container. The source has no embedded workbook.")
            if short in DRAWING_EXTENSIONS:
                _validate_drawing_extension(source,node,mime,rid,kind,target,external)
            elif short not in NATIVE and not empty_chart_link:
                raise ValueError(f"Unsupported selected-slide dependency: {short}.")
            if external:
                supported = short == "hyperlink" and urlsplit(target).scheme.lower() in {"http", "https", "mailto"}
                if kind == R+"/image" and re.fullmatch(r"cid:[\w.+-]+@[\w.-]+", target, re.ASCII | re.I):
                    # Preserve the email content ID only when each use has a
                    # separate original image physically present in this part.
                    uses = [e for e in node.iter() if rid in e.attrib.values()] if node is not None else []
                    def has_embedded_picture(e):
                        embedded = original_rels.get(e.get("{"+R+"}embed"))
                        return (e.tag == A+"blip" and e.get("{"+R+"}link") == rid and embedded
                                and embedded[0] == R+"/image" and not embedded[2]
                                and source.mime(embedded[1]).startswith("image/"))
                    supported = uses and all(has_embedded_picture(e) for e in uses)
                if not supported:
                    raise ValueError("Linked media, external data and non-web hyperlink targets are unsupported.")
                _rel(rels, rid, kind, target, True)
                continue
            target_mime = source.mime(target)
            if short == "image" and not target_mime.startswith("image/"):
                raise ValueError("Image relationship has an incompatible target content type.")
            if short in {"slide", "slideLayout", "slideMaster", "notesSlide", "notesMaster"}:
                if target_mime != f"application/vnd.openxmlformats-officedocument.presentationml.{short}+xml":
                    raise ValueError(f"{short} relationship has an incompatible target content type.")
            if short == "slideLayout" and mime.endswith("slideMaster+xml") and target not in source.layouts:
                for entry in node.findall(P+"sldLayoutIdLst/"+P+"sldLayoutId"):
                    if entry.get(RID) == rid:
                        entry.getparent().remove(entry)
                        changed = True
                continue
            if (short == "slide" or source.mime(target) == SLIDE) and target not in source.selected:
                references = [e for e in node.iter() if rid in e.attrib.values()] if node is not None else []
                if any(e.tag not in {A+"hlinkClick", A+"hlinkHover", A+"hlinkMouseOver"} for e in references):
                    raise ValueError("An unsupported object links to an unselected slide.")
                if mime.endswith("notesSlide+xml"):
                    raise ValueError("A notes page points to an unexpected slide.")
                for ref in references:
                    ref.getparent().remove(ref)
                self.warnings.add("Removed a link to a slide outside the selection.")
                changed |= bool(references)
                continue
            if short == "package":
                if not mime.endswith("drawingml.chart+xml") or source.mime(target) != XSHEET:
                    raise ValueError("Only embedded XLSX chart workbooks are supported as attached packages.")
                with ZipFile(io.BytesIO(source.zip.read(target))) as workbook:
                    _validate_workbook(workbook)
            dependency = self.copy(source, target, depth+1)
            rel_target = posixpath.relpath(dependency, posixpath.dirname(dest))
            _rel(rels, rid, kind, quote(rel_target, safe="/"))
        if node is not None:
            if node.tag == P+"sldMaster":
                for layout in node.findall(P+"sldLayoutIdLst/"+P+"sldLayoutId"):
                    layout.set("id", self.master_id())
                changed = True
            valid_ids = {entry.get("Id") for entry in rels}
            for element in node.iter():
                for key, value in element.attrib.items():
                    if key.startswith("{"+R+"}") and value and value not in valid_ids:
                        raise ValueError("An XML element references a missing relationship.")
        self.write(dest, _xml(node) if changed else raw, mime)
        if len(rels):
            self.write(_rels_name(dest), _xml(rels))
        return dest

    def embed_fonts(self, sources, root):
        fonts = ET.Element(P+"embeddedFontLst")
        faces = {}
        for source in sources:
            for entry in source.root.findall(P+"embeddedFontLst/"+P+"embeddedFont"):
                descriptor = entry.find(P+"font")
                face = descriptor.attrib["typeface"].casefold()
                if face not in source.faces:
                    continue
                if face not in faces:
                    group = ET.SubElement(fonts, P+"embeddedFont")
                    group.append(deepcopy(descriptor))
                    faces[face] = group, {}
                group, variants = faces[face]
                for variant in entry:
                    if variant.tag == P+"font":
                        continue
                    kind, target, external = source.manifest[variant.attrib[RID]]
                    if external or kind != R+"/font":
                        raise ValueError("Invalid embedded font relationship.")
                    digest = hashlib.sha256(source.zip.read(target)).digest()
                    if variant.tag in variants:
                        if variants[variant.tag] != digest:
                            raise ValueError("Source files contain conflicting embedded fonts with the same face and style.")
                        continue
                    variants[variant.tag] = digest
                    el = deepcopy(variant)
                    el.set(RID, self.global_rel("font", self.copy(source, target)))
                    group.append(el)
        if len(fonts):
            order = {P+k: i for i, k in enumerate(("font", "regular", "bold", "italic", "boldItalic"))}
            for group in fonts:
                group[:] = sorted(group, key=lambda n: order[n.tag])
            root.set("embedTrueTypeFonts", "1")
            root.append(fonts)

    def table_styles(self, sources):
        table = None
        styles = {}
        default = None
        for source in sources:
            if not source.table_ids and not source.default_table:
                continue
            for kind, target, ext in source.manifest.values():
                if kind != R+"/tableStyles" or ext:
                    continue
                node = _parse(source.zip.read(target))
                if source.rels(target):
                    raise ValueError("Custom table styles with external part dependencies are unsupported.")
                if table is None:
                    table = ET.Element(A+"tblStyleLst", nsmap={"a": A[1:-1]}, attrib=dict(node.attrib))
                used = set(source.table_ids)
                if source.default_table:
                    current = node.attrib["def"]
                    if default is not None and default != current:
                        raise ValueError("Selected tables use incompatible presentation-wide default styles.")
                    default = current
                    used.add(current)
                for style in node:
                    key = style.get("styleId")
                    if key not in used:
                        continue
                    signature = ET.tostring(style, method="c14n", exclusive=True)
                    if key in styles and styles[key] != signature:
                        raise ValueError("Conflicting custom table style definitions.")
                    if key not in styles:
                        table.append(deepcopy(style))
                        source.collect_styles(style)
                        styles[key] = signature
        if table is not None:
            if default:
                table.set("def", default)
            self.global_rel("tableStyles", "ppt/tableStyles.xml")
            self.write("ppt/tableStyles.xml", _xml(table),
                       "application/vnd.openxmlformats-officedocument.presentationml.tableStyles+xml")

    def finish(self, picks, sources):
        first = picks[0][0].root
        root = ET.Element(P+"presentation", nsmap={"p": P[1:-1], "a": A[1:-1], "r": R})
        for attr in ("saveSubsetFonts", "autoCompressPictures", "strictFirstAndLastChars"):
            if attr in first.attrib:
                root.set(attr, first.attrib[attr])
        for source, part in picks:
            self.copy(source, part)
        if len(self.comment_authors):
            authors_part = "ppt/commentAuthors.xml"
            self.global_rel("commentAuthors", authors_part)
            self.write(authors_part, _xml(self.comment_authors), COMMENT_AUTHORS)
        masters = ET.SubElement(root, P+"sldMasterIdLst")
        for name in self.masters:
            ET.SubElement(masters, P+"sldMasterId", id=self.master_id(),
                          attrib={RID: self.global_rel("slideMaster", name)})
        if self.notes:
            notes = ET.SubElement(root, P+"notesMasterIdLst")
            ET.SubElement(notes, P+"notesMasterId", {RID: self.global_rel("notesMaster", self.notes)})
        slides = ET.SubElement(root, P+"sldIdLst")
        for index, pair in enumerate(picks, 256):
            ET.SubElement(slides, P+"sldId", id=str(index), attrib={RID: self.global_rel("slide", self.parts[pair])})
        for tag in ("sldSz", "notesSz"):
            root.append(deepcopy(first.find(P+tag)))
        self.table_styles(sources)
        default = first.find(P+"defaultTextStyle")
        for source in sources:
            style = source.root.find(P+"defaultTextStyle")
            if style is not None:
                source.collect_styles(style)
            if _style_key(style) != _style_key(default) and not self.native_reuse:
                raise ValueError("Incompatible presentation-wide default text styles.")
            if _style_key(style) != _style_key(default):
                self.warnings.add("Original slide masters are retained. The combined presentation has one default text style.")
        self.embed_fonts(sources, root)
        if default is not None:
            root.append(deepcopy(default))
        self.write(PRES, _xml(root), MAIN)
        self.write(_rels_name(PRES), _xml(self.root_rels))
        package = _relations()
        _rel(package, "rId1", R+"/officeDocument", PRES)
        self.write("_rels/.rels", _xml(package))
        self.write("[Content_Types].xml", _xml(self.types))


def _style_key(node):
    if node is None:
        return None
    return ET.tostring(node, method="c14n", exclusive=True)


def assemble_slides(selections: list[tuple[Path, int]], output_path: Path, *, native_reuse=False) -> dict:
    """Copy 1-based source slides in request order. Publish the file atomically."""
    if not selections:
        raise ValueError("Select at least one slide.")
    tmp = None
    try:
        output = Path(output_path)
        with ExitStack() as stack:
            sources = {}
            picks = []
            canvas = None
            for path, number in selections:
                path = Path(path).resolve()
                if path == output.resolve():
                    raise ValueError("Draft destination cannot replace a source presentation.")
                if path.suffix.lower() != ".pptx":
                    raise ValueError("Only .pptx input is supported. Macro-enabled and legacy PowerPoint files are unsupported.")
                if path not in sources:
                    file = stack.enter_context(path.open("rb"))
                    if file.read(8) == bytes.fromhex("d0cf11e0a1b11ae1"):
                        raise ValueError("Encrypted or legacy binary PowerPoint input is unsupported.")
                    source = sources[path] = _Source(stack.enter_context(ZipFile(file)))
                    dims = tuple(_dims(source.root.find(P+tag)) for tag in ("sldSz", "notesSz"))
                    if canvas and dims != canvas:
                        raise ValueError("Source slide or notes canvas dimensions differ.")
                    canvas = dims
                source = sources[path]
                picks.append((source, source.select(number)))
            with tempfile.NamedTemporaryFile(dir=output.parent, prefix=".draft-", suffix=".pptx", delete=False) as f:
                tmp = Path(f.name)
            with ZipFile(tmp, "w", compression=ZIP_DEFLATED) as archive:
                draft = _Draft(archive, native_reuse=native_reuse)
                draft.finish(picks, sources.values())
            os.replace(tmp, output)
            return {"slide_count": len(picks), "warnings": sorted(draft.warnings)}
    except (BadZipFile, ET.XMLSyntaxError, KeyError, TypeError, AttributeError, NotImplementedError,
            RuntimeError, EOFError, OSError) as exc:
        raise ValueError(f"Could not assemble the PowerPoint package: {exc}") from exc
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)
