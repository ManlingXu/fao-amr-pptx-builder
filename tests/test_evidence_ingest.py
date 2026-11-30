"""Small, original fixtures for reproducible offline source ingestion."""

import hashlib
import io
import json
import shutil
import tempfile
import unittest
from copy import deepcopy
from unittest.mock import patch
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from lxml import etree as ET
from PIL import Image
from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.enum.chart import XL_CHART_TYPE
from pptx.util import Inches


def test_oversized_image_can_be_identified_without_loading_asset(tmp_path, monkeypatch):
    from presentation_search import evidence_ingest as ingest

    source = tmp_path / "slide.pptx"
    make_pptx(source)
    monkeypatch.setattr(ingest, "MAX_ASSET_BYTES", 1)
    page = ingest.extract_pages(source, "image-size-test")[0]
    picture = next(item for item in page["objects"] if item["kind"] == "image")
    with ZipFile(source) as archive:
        assert picture["asset_sha256"] == hashlib.sha256(archive.read(picture["part"])).hexdigest()
    with unittest.TestCase().assertRaisesRegex(ValueError, "extraction limit"):
        ingest.read_visual_asset(source, page, picture["object_id"])


def rewrite_package(path, changes):
    with ZipFile(path) as archive:
        parts = {name: archive.read(name) for name in archive.namelist()}
    for name, change in changes.items():
        root = ET.fromstring(parts[name])
        change(root)
        parts[name] = ET.tostring(root)
    with ZipFile(path, "w", ZIP_DEFLATED) as archive:
        for name, data in parts.items():
            archive.writestr(name, data)


def make_pptx(path):
    prs = Presentation()
    first = prs.slides.add_slide(prs.slide_layouts[5])
    first.shapes.title.text = "Other slide"
    slide = prs.slides.add_slide(prs.slide_layouts[5])
    slide.shapes.title.text = "Survey results"
    group = slide.shapes.add_group_shape()
    box = group.shapes.add_textbox(0, 0, Inches(2), Inches(1))
    box.text = "Two regions reported."
    slide.notes_slide.notes_text_frame.text = "Reporting was voluntary."
    table = slide.shapes.add_table(2, 2, 0, 0, Inches(4), Inches(2)).table
    for row, values in zip(table.rows, [("Region", "Farms"), ("Alto", "42")]):
        for cell, value in zip(row.cells, values):
            cell.text = value
    data = CategoryChartData()
    data.categories = ["2021", "2022", "2023"]
    data.add_series("Farms", [11, 99, 27])
    chart = slide.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, 0, 0, Inches(6), Inches(4), data).chart
    chart.has_title = True
    chart.chart_title.text_frame.text = "Reporting farms"
    chart.value_axis.has_title = True
    chart.value_axis.axis_title.text_frame.text = "Farms (count)"
    png = io.BytesIO()
    Image.new("RGB", (2, 1), "green").save(png, format="PNG")
    slide.shapes.add_picture(io.BytesIO(png.getvalue()), 0, 0)
    prs.save(path)

    def move_and_section(root):
        slides = root.find("p:sldIdLst", root.nsmap)
        slides.insert(0, slides[1])
        ns = "{http://schemas.microsoft.com/office/powerpoint/2010/main}"
        p = "{" + root.nsmap["p"] + "}"
        ext = ET.SubElement(ET.SubElement(root, p + "extLst"), p + "ext", uri="{fixture}")
        section = ET.SubElement(ET.SubElement(ext, ns + "sectionLst"), ns + "section", name="Findings")
        ET.SubElement(ET.SubElement(section, ns + "sldIdLst"), ns + "sldId", id=slides[0].get("id"))

    def sparse_data(root):
        points = root.xpath(".//c:ser/c:val/c:numRef/c:numCache/c:pt", namespaces=root.nsmap)
        points[1].getparent().remove(points[1])

    rewrite_package(path, {"ppt/presentation.xml": move_and_section, "ppt/charts/chart1.xml": sparse_data})
    return png.getvalue()


def make_pdf(path, extra_content=b""):
    """A one-page PDF with one displayed image and an unused resource."""
    stream = b"BT /F 12 Tf 10 70 Td (A verified sentence.) Tj ET q 4 0 0 4 0 0 cm /Img Do Q" + extra_content
    img = b"\x10\x20\x30"
    def image_bytes(data):
        return b"<< /Type /XObject /Subtype /Image /Width 1 /Height 1 /ColorSpace /DeviceRGB /BitsPerComponent 8 /Length 3 >>\nstream\n" + data + b"\nendstream"
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Count 1 /Kids [3 0 R] >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 100 100] /Resources << /Font << /F 4 0 R >> /XObject << /Img 6 0 R /Unused 7 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        f"<< /Length {len(stream)} >>\nstream\n".encode() + stream + b"\nendstream",
        image_bytes(img), image_bytes(b"abc"),
    ]
    pdf = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for index, obj in enumerate(objects, 1):
        offsets.append(len(pdf))
        pdf.extend(f"{index} 0 obj\n".encode() + obj + b"\nendobj\n")
    startxref = len(pdf)
    pdf.extend(f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode())
    for offset in offsets[1:]:
        pdf.extend(f"{offset:010} 00000 n \n".encode())
    pdf.extend(f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{startxref}\n%%EOF\n".encode())
    path.write_bytes(pdf)
    return img


class IngestTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "private-original-name.pptx"

    def extract(self, path=None, **kwargs):
        from presentation_search.evidence_ingest import extract_pages
        return extract_pages(path or self.path, "sample", **kwargs)

    def test_uses_manifest_order_sections_and_versioned_ids(self):
        make_pptx(self.path)
        pages = self.extract()
        self.assertEqual([(p["page_number"], p["title"]) for p in pages], [(1, "Survey results"), (2, "Other slide")])
        self.assertEqual(pages[0]["section_title"], "Findings")
        self.assertEqual(pages[0]["part"], "ppt/slides/slide2.xml")
        self.assertEqual(pages[0]["source_sha256"], hashlib.sha256(self.path.read_bytes()).hexdigest())
        new_path = self.path.with_name("renamed.pptx")
        shutil.copyfile(self.path, new_path)
        self.assertEqual(self.extract(new_path, page_numbers=[1]), pages[:1])
        self.assertNotIn("private-original-name", json.dumps(pages))
        self.assertNotIn(self.path.parent.name, json.dumps(pages))
        self.assertNotEqual(pages[0]["page_id"], pages[1]["page_id"])
        self.assertEqual(len({o["object_id"] for o in pages[0]["objects"]}), len(pages[0]["objects"]))

    def test_keeps_notes_cells_sparse_chart_values_and_image_identity(self):
        png = make_pptx(self.path)
        objects = self.extract(page_numbers=[1])[0]["objects"]
        self.assertIn("Two regions reported.", [o["text"] for o in objects if o["kind"] == "text"])
        notes, = [o for o in objects if o["kind"] == "notes"]
        self.assertEqual(notes["excerpts"], [{"field": "text", "text": "Reporting was voluntary."}])
        self.assertIn("notesSlides/", notes["part"])
        chart, = [o for o in objects if o["kind"] == "chart"]
        self.assertIn("Reporting farms", chart["text"])
        self.assertIn("Farms (count)", chart["text"])
        self.assertEqual(chart["chart"]["series"][0]["points"], [
            {"index": 0, "category": "2021", "value": "11"},
            {"index": 2, "category": "2023", "value": "27"},
        ])
        table, = [o for o in objects if o["kind"] == "table"]
        self.assertEqual(table["table"]["rows"], [["Region", "Farms"], ["Alto", "42"]])
        image, = [o for o in objects if o["kind"] == "image"]
        self.assertEqual(image["asset_sha256"], hashlib.sha256(png).hexdigest())
        self.assertEqual(image["excerpts"], [])

    def test_hierarchical_categories_keep_original_group_and_leaf(self):
        prs = Presentation()
        slide = prs.slides.add_slide(prs.slide_layouts[6])
        data = CategoryChartData()
        first = data.add_category("North")
        first.add_sub_category("Spring")
        first.add_sub_category("Autumn")
        data.add_category("South").add_sub_category("Spring")
        data.add_series("Sites", [4, 3, 6])
        slide.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, 0, 0, Inches(5), Inches(3), data)
        prs.save(self.path)
        chart, = self.extract()[0]["objects"]
        points = chart["chart"]["series"][0]["points"]
        self.assertEqual([(p["category_path"], p["value"]) for p in points],
                         [(["North", "Spring"], "4"), (["North", "Autumn"], "3"),
                          (["South", "Spring"], "6")])

    def test_rejects_digest_mismatch_selections_private_locators_and_package_limits(self):
        make_pptx(self.path)
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            self.extract(expected_sha256="0" * 64)
        for pages in ([0], [-1], [3], [True], [1.0]):
            with self.subTest(selection=pages), self.assertRaises(ValueError):
                self.extract(page_numbers=pages)
        for uri in ("file:///private", "https://user:pass@host/file", "https://host/file?a=secret"):
            with self.subTest(uri=uri), self.assertRaises(ValueError):
                self.extract(source_uri=uri)
        with ZipFile(self.path, "a") as archive:
            archive.writestr("../outside.xml", "unsupported")
        with self.assertRaisesRegex(ValueError, "package"):
            self.extract()

    def test_pdf_extracts_displayed_text_and_image_with_native_page_location(self):
        path = self.path.with_suffix(".pdf")
        raw_image = make_pdf(path)
        page, = self.extract(path, language="en", source_uri="https://example.org/report.pdf")
        self.assertEqual((page["kind"], page["page_number"], page["language"]), ("pdf", 1, "en"))
        text, = [o for o in page["objects"] if o["kind"] == "text"]
        self.assertEqual(text["text"], "A verified sentence.")
        self.assertEqual(text["excerpts"][0]["text"], text["text"])
        image, = [o for o in page["objects"] if o["kind"] == "image"]
        self.assertEqual(image["asset_sha256"], hashlib.sha256(raw_image).hexdigest())
        self.assertEqual(image["asset_hash_scope"], "pdf_encoded_stream")
        self.assertFalse(any(o["kind"] in {"chart", "table"} for o in page["objects"]))

    def test_pdf_omits_invisible_ocr_and_clipping_only_text(self):
        pdf = self.path.with_suffix(".pdf")
        make_pdf(pdf, b" BT /F 9 Tf 3 Tr 1 2 Td (Hidden OCR) Tj ET BT /F 9 Tf 7 Tr 0 0 Td (clip only) Tj ET")
        page, = self.extract(pdf)
        self.assertEqual([o["text"] for o in page["objects"] if o["kind"] == "text"], ["A verified sentence."])

    def test_rejects_a_source_whose_combined_page_objects_exceed_the_limit(self):
        from presentation_search import evidence_ingest
        make_pptx(self.path)
        first, = self.extract(page_numbers=[1])
        with patch.object(evidence_ingest, "MAX_TOTAL_OBJECTS", len(first["objects"]), create=True):
            self.assertEqual(self.extract(page_numbers=[1]), [first])
            with self.assertRaisesRegex(ValueError, "object limit"):
                self.extract()
        with patch.object(evidence_ingest, "MAX_PAGE_RECORD_BYTES", 500, create=True):
            with self.assertRaisesRegex(ValueError, "record limit"):
                self.extract(page_numbers=[1])

    def test_allows_public_rcgp_numeric_book_locator_only_at_the_trusted_path(self):
        from presentation_search.evidence_metadata import validate_source_uri
        stem = "https://elearning.rcgp.org.uk/mod/book/tool/print/index.php"
        self.assertEqual(validate_source_uri(stem + "?id=12650"), stem + "?id=12650")
        for uri in [stem + "?id=12650&key=secret", stem + "?id=secret",
                    "https://example.org/mod/book/tool/print/index.php?id=12650"]:
            with self.subTest(uri=uri), self.assertRaises(ValueError):
                validate_source_uri(uri)

    def test_shared_category_axis_requires_one_agreed_cache_in_the_same_plot(self):
        make_pptx(self.path)
        def add_series(root):
            original = root.xpath(".//c:ser", namespaces=root.nsmap)[0]
            other = deepcopy(original)
            original.addnext(other)
            other.find("c:idx", root.nsmap).set("val", "1")
            other.find("c:order", root.nsmap).set("val", "1")
            other.remove(other.find("c:cat", root.nsmap))
            other.find("c:tx/c:strRef/c:strCache/c:pt/c:v", root.nsmap).text = "Dairy farms"
        rewrite_package(self.path, {"ppt/charts/chart1.xml": add_series})
        chart = next(o for o in self.extract(page_numbers=[1])[0]["objects"] if o["kind"] == "chart")
        first, inherited = chart["chart"]["series"]
        self.assertEqual(inherited["points"], first["points"])
        self.assertEqual(inherited["category_source"], {"type": "shared_plot_cache", "series_index": 0})
        def conflict(root):
            original = root.xpath(".//c:ser", namespaces=root.nsmap)[0]
            extra = deepcopy(original)
            original.addnext(extra)
            extra.find("c:idx", root.nsmap).set("val", "2")
            extra.find("c:order", root.nsmap).set("val", "2")
            extra.find("c:cat/c:strRef/c:strCache/c:pt/c:v", root.nsmap).text = "Different period"
        rewrite_package(self.path, {"ppt/charts/chart1.xml": conflict})
        chart = next(o for o in self.extract(page_numbers=[1])[0]["objects"] if o["kind"] == "chart")
        self.assertEqual(chart["chart"]["series"][-1]["points"], [])

    def test_read_visual_asset_checks_original_page_relationship_and_both_digests(self):
        from presentation_search.evidence_ingest import read_visual_asset
        png = make_pptx(self.path)
        page, = self.extract(page_numbers=[1])
        picture, = [o for o in page["objects"] if o["kind"] == "image"]
        self.assertEqual(picture["asset_mime_type"], "image/png")
        self.assertEqual(read_visual_asset(self.path, page, picture["object_id"]), png)
        for key, value in [("part", "ppt/media/foreign.png"), ("asset_sha256", "0"*64), ("shape_id", "999")]:
            invalid = deepcopy(page)
            next(o for o in invalid["objects"] if o["kind"] == "image")[key] = value
            with self.subTest(field=key), self.assertRaises(ValueError):
                read_visual_asset(self.path, invalid, picture["object_id"])
        for field, value in [("page_number", 2), ("page_id", "wrong"), ("source_sha256", "0"*64)]:
            with self.subTest(field=field), self.assertRaises(ValueError):
                read_visual_asset(self.path, {**page, field: value}, picture["object_id"])
        with self.assertRaises(ValueError):
            read_visual_asset(self.path, page, page["objects"][0]["object_id"])
        pdf = self.path.with_suffix(".pdf")
        make_pdf(pdf)
        pdf_page, = self.extract(pdf)
        pdf_image, = [o for o in pdf_page["objects"] if o["kind"] == "image"]
        with self.assertRaisesRegex(ValueError, "PPTX"):
            read_visual_asset(pdf, pdf_page, pdf_image["object_id"])
