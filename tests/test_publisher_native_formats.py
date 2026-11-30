"""Regression coverage for passive publisher pictures and chart editing data."""
import csv
import hashlib
import json
import os
import struct
from pathlib import Path
from zipfile import ZipFile

from lxml import etree as ET
from PIL import Image
import pytest
import xlsxwriter
from pptx import Presentation

from presentation_search.assembly import assemble_slides
from presentation_search.native_slides import inventory, verify_native
from scripts.verify_native_export import _fingerprint
from test_assembly import A, CT, P, R, REL, modify_zip, source_deck
from test_native_drawing_parts import A14, CHART, extra_part


def append_xml(data, tag, **attrs):
    root = ET.fromstring(data)
    ET.SubElement(root, tag, attrs)
    return ET.tostring(root)


@pytest.mark.parametrize("linked_only", [False, True])
def test_email_picture_needs_a_complete_embedded_original(tmp_path, linked_only):
    src, dest = tmp_path / "source.pptx", tmp_path / "selected.pptx"
    source_deck(src, "Original chart attribution")
    cid = "cid:image001.jpg@01D9F6A4.3DC88080"
    def attach(data):
        root = ET.fromstring(data)
        blip = next(root.iter(f"{{{A}}}blip"))
        blip.set(f"{{{R}}}link", "email")
        if linked_only:
            del blip.attrib[f"{{{R}}}embed"]
        return ET.tostring(root)
    modify_zip(src, {
        "ppt/slides/slide2.xml": attach,
        "ppt/slides/_rels/slide2.xml.rels": lambda b: append_xml(
            b, f"{{{REL}}}Relationship", Id="email", Type=R+"/image", Target=cid, TargetMode="External"),
    })
    if linked_only:
        with pytest.raises(ValueError):
            assemble_slides([(src, 2)], dest)
        assert not dest.exists()
        return
    assemble_slides([(src, 2)], dest)
    with ZipFile(dest) as z:
        assert cid.encode() in z.read("ppt/slides/_rels/slide1.xml.rels")
    assert any(k[:2] == ("embedded_email_picture", cid) for k in _fingerprint(Presentation(dest).slides[0])[0])
    assert verify_native(inventory(src, 2), dest, 1)["verified"]


def test_chart_hidden_fill_and_hidden_line_are_editable(tmp_path):
    src, dest = tmp_path / "source.pptx", tmp_path / "selected.pptx"
    source_deck(src, "Chart annotations")
    blob = f'<c:userShapes xmlns:c="{CHART}" xmlns:a14="{A14}"><a14:hiddenFill/><a14:hiddenLine w="123"/></c:userShapes>'.encode()
    extra_part(src, "chartUserShapes", blob=blob)
    assemble_slides([(src, 2)], dest)
    assert verify_native(inventory(src, 2), dest, 1)["verified"]


@pytest.mark.parametrize("bad_header", [False, True])
def test_chartsheet_retains_underlying_cells_and_print_settings(tmp_path, bad_header):
    src, dest, book = (tmp_path / n for n in ("source.pptx", "selected.pptx", "editor.xlsx"))
    source_deck(src, "Chart with print setup")
    with xlsxwriter.Workbook(book) as wb:
        sheet = wb.add_worksheet()
        sheet.write_column("A1", [12, 5, 21])
        chart = wb.add_chart({"type": "column"})
        chart.add_series({"values": "=Sheet1!$A$1:$A$3"})
        wb.add_chartsheet().set_chart(chart)
    ps = bytearray(220)
    struct.pack_into("<HHHH", ps, 64, 0x401, 3, 220, 4 if bad_header else 0)
    modify_zip(book, {
        "xl/worksheets/sheet1.xml": lambda b: append_xml(b,
            "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}pageSetup", **{f"{{{R}}}id": "ps"}),
        "xl/worksheets/_rels/sheet1.xml.rels": (
            f'<Relationships xmlns="{REL}"><Relationship Id="ps" Type="{R}/printerSettings" '
            'Target="../printerSettings/printerSettings1.bin"/></Relationships>').encode(),
        "[Content_Types].xml": lambda b: append_xml(b, f"{{{CT}}}Override",
            PartName="/xl/printerSettings/printerSettings1.bin",
            ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.printerSettings"),
        "xl/printerSettings/printerSettings1.bin": bytes(ps),
    })
    with ZipFile(src) as z:
        part = next(n for n in z.namelist() if n.endswith(".xlsx"))
    modify_zip(src, {part: book.read_bytes()})
    if bad_header:
        with pytest.raises(ValueError):
            assemble_slides([(src, 2)], dest)
        assert not dest.exists()
        return
    assemble_slides([(src, 2)], dest)
    with ZipFile(dest) as z:
        assert z.read(next(n for n in z.namelist() if n.endswith(".xlsx"))) == book.read_bytes()


def test_macro_enabled_attachment_confined_to_unselected_page(tmp_path):
    src, dest = tmp_path / "source.pptx", tmp_path / "selected.pptx"
    source_deck(src, "Independent selected page")
    modify_zip(src, {
        "ppt/slides/_rels/slide1.xml.rels": lambda b: append_xml(b, f"{{{REL}}}Relationship",
            Id="macroBook", Type=R+"/package", Target="../embeddings/companion.xlsm"),
        "[Content_Types].xml": lambda b: append_xml(b, f"{{{CT}}}Default", Extension="xlsm",
            ContentType="application/vnd.ms-excel.sheet.macroEnabled.12"),
        "ppt/embeddings/companion.xlsm": b"unopened workbook",
    })
    assemble_slides([(src, 2)], dest)
    with ZipFile(dest) as z:
        assert all(not n.endswith(".xlsm") for n in z.namelist())
        assert b"macroEnabled" not in z.read("[Content_Types].xml")
    with pytest.raises(ValueError):
        assemble_slides([(src, 1)], tmp_path / "active.pptx")


def test_worksheet_picture_keeps_the_complete_editor_workbook(tmp_path):
    src, dest, book = (tmp_path / n for n in ("source.pptx", "selected.pptx", "editor.xlsx"))
    source_deck(src, "Chart with embedded figure")
    picture = tmp_path / "figure.png"
    Image.new("RGB", (4, 3), "red").save(picture)
    with xlsxwriter.Workbook(book) as wb:
        sheet = wb.add_worksheet()
        sheet.insert_image("A1", str(picture))
    with ZipFile(src) as z:
        part = next(n for n in z.namelist() if n.endswith(".xlsx"))
    modify_zip(src, {part: book.read_bytes()})
    assemble_slides([(src, 2)], dest)
    with ZipFile(dest) as z:
        assert z.read(next(n for n in z.namelist() if n.endswith(".xlsx"))) == book.read_bytes()


@pytest.mark.skipif(not os.environ.get("NATIVE_TEST_ORIGINALS"), reason="requires pinned publisher originals")
@pytest.mark.parametrize("edition,page", [
    ("amr-additional-legislation-and-guidance-for-veterinarians-and-fa-03a19930", 1),
    ("royal-college-of-g-clinical-scenario-4-otitis-media-v4-3-d88a3", 7),
    ("amr-national-roll-out-of-the-target-toolkit-for-community-pharma-9496887d", 34),
    ("ireland-ears-net-2024-81812d", 1),
    ("wi-nh-1-2", 1),
    ("swedres-svarm-2013-2d4006", 46),
    ("amr-general-introduction-to-the-impact-of-amr-and-country-level-2b99104b", 21),
    ("amr-a-vacinacao-para-mastites-uma-ferramenta-para-reduzir-os-tra-50469c38", 11),
    ("amr-the-iaims-project-at-lira-regional-referral-hospital-5b20c444", 16),
    ("amr-the-iaims-project-at-lira-regional-referral-hospital-5b20c444", 17),
    ("amr-the-iaims-project-at-lira-regional-referral-hospital-5b20c444", 18),
])
def test_publisher_page_graph_survives_selection(tmp_path, edition, page):
    src = Path(os.environ["NATIVE_TEST_ORIGINALS"]) / (edition + ".pptx")
    catalog = Path(__file__).resolve().parents[1] / "examples/public_corpus/amr/catalog.csv"
    with catalog.open(encoding="utf-8-sig", newline="") as stream:
        expected = next(row["sha256"] for row in csv.DictReader(stream) if row["id"] == edition)
    with src.open("rb") as stream:
        assert hashlib.file_digest(stream, "sha256").hexdigest() == expected
    dest = tmp_path / "selected.pptx"
    original = inventory(src, page)
    assemble_slides([(src, page)], dest, native_reuse=True)
    assert verify_native(original, dest, 1)["verified"]


@pytest.mark.parametrize("linked", [False, True])
def test_embedded_model_preserves_original_and_rejects_external_resources(tmp_path, linked):
    src, dest = tmp_path / "source.pptx", tmp_path / "selected.pptx"
    source_deck(src, "Native model")
    gltf = {"asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes":[0]}],
            "nodes": [{"mesh": 0}], "buffers":[{"byteLength": 36}],
            "bufferViews":[{"buffer":0, "byteLength":36}],
            "accessors":[{"bufferView":0, "componentType":5126, "type":"VEC3", "count":3,
                          "min":[0,0,0], "max":[1,1,0]}],
            "meshes":[{"primitives":[{"attributes":{"POSITION":0}}]}]}
    if linked:
        gltf["buffers"][0]["uri"] = "https://example.invalid/geometry.bin"
    descriptor = json.dumps(gltf).encode()
    descriptor += b" " * (-len(descriptor) % 4)
    vertices = struct.pack("<9f", 0,0,0, 1,0,0, 0,1,0)
    chunks = struct.pack("<I4s",len(descriptor),b"JSON") + descriptor + struct.pack("<I4s",len(vertices),b"BIN\0") + vertices
    model = struct.pack("<4sII",b"glTF",2,12+len(chunks)) + chunks
    kind = "http://schemas.microsoft.com/office/2017/06/relationships/model3d"
    modify_zip(src, {
        "ppt/slides/_rels/slide2.xml.rels": lambda b: append_xml(b, f"{{{REL}}}Relationship", Id="model",
            Type=kind, Target="../media/model3d1.glb"),
        "ppt/slides/slide2.xml": lambda b: append_xml(b,
            "{http://schemas.microsoft.com/office/drawing/2017/model3d}model3d", **{f"{{{R}}}embed": "model"}),
        "[Content_Types].xml": lambda b: append_xml(b, f"{{{CT}}}Default", Extension="glb",
            ContentType="model/gltf.binary"),
        "ppt/media/model3d1.glb": model,
    })
    if linked:
        with pytest.raises(ValueError):
            assemble_slides([(src,2)],dest)
        assert not dest.exists()
        return
    assemble_slides([(src,2)],dest)
    with ZipFile(dest) as z:
        assert z.read(next(n for n in z.namelist() if n.endswith(".glb"))) == model
    assert ("embedded_3d_model", hashlib.sha256(model).hexdigest()) in _fingerprint(Presentation(dest).slides[0])[0]

def test_recovery_audit_detects_changed_inherited_graph(tmp_path):
    from scripts.verify_native_recovery import compare_graph
    src, dest = tmp_path / "source.pptx", tmp_path / "selected.pptx"
    source_deck(src, "Chart with original inherited styling")
    assemble_slides([(src,2)],dest,native_reuse=True)
    with ZipFile(src) as original, ZipFile(dest) as selected:
        assert compare_graph(original,2,selected)["matchedParts"] > 5
    with ZipFile(dest) as selected:
        theme = next(n for n in selected.namelist() if n.startswith("ppt/theme/") and n.endswith(".xml"))
    modify_zip(dest, {theme: lambda data: data.replace(b'name="Office Theme"',b'name="Changed Theme"')})
    with ZipFile(src) as original, ZipFile(dest) as selected, pytest.raises(ValueError,match="changed part"):
        compare_graph(original,2,selected)


@pytest.mark.parametrize("cache_kind,sheet_name,selection", [
    ("worksheet", "Sheet1", "A1:B3"), ("external", "Sheet1", "A1:B3"),
    ("worksheet", "Missing sheet", "A1:B3"), ("worksheet", "Sheet1", "[Book]Sheet1!A1:B3")])
def test_local_pivot_cache_retains_cells_and_rejects_foreign_sources(tmp_path, cache_kind, sheet_name, selection):
    src, dest, book = (tmp_path / n for n in ("source.pptx", "selected.pptx", "editor.xlsx"))
    source_deck(src, "Native pivot chart")
    with ZipFile(src) as z:
        part = next(n for n in z.namelist() if n.endswith(".xlsx"))
        book.write_bytes(z.read(part))
    sheet = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    pivot = ET.Element(sheet+"pivotCacheDefinition")
    source = ET.SubElement(pivot, sheet+"cacheSource", type=cache_kind)
    ET.SubElement(source, sheet+"worksheetSource", sheet=sheet_name, ref=selection)
    def add_cache(data):
        node = ET.fromstring(data)
        caches = ET.SubElement(node, sheet+"pivotCaches")
        ET.SubElement(caches, sheet+"pivotCache", cacheId="1", **{f"{{{R}}}id":"pivot"})
        return ET.tostring(node)
    modify_zip(book, {
        "xl/workbook.xml": add_cache,
        "xl/_rels/workbook.xml.rels": lambda b: append_xml(b, f"{{{REL}}}Relationship", Id="pivot",
            Type=R+"/pivotCacheDefinition", Target="pivotCache/pivotCacheDefinition1.xml"),
        "[Content_Types].xml": lambda b: append_xml(b, f"{{{CT}}}Override",
            PartName="/xl/pivotCache/pivotCacheDefinition1.xml",
            ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.pivotCacheDefinition+xml"),
        "xl/pivotCache/pivotCacheDefinition1.xml": ET.tostring(pivot),
    })
    modify_zip(src, {part:book.read_bytes()})
    if (cache_kind, sheet_name, selection) != ("worksheet", "Sheet1", "A1:B3"):
        with pytest.raises(ValueError):
            assemble_slides([(src,2)],dest)
        assert not dest.exists()
        return
    assemble_slides([(src,2)],dest)
    with ZipFile(dest) as z:
        assert z.read(next(n for n in z.namelist() if n.endswith(".xlsx"))) == book.read_bytes()
