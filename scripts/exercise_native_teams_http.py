"""Verify offline native Teams exports through the local Node front door."""
import argparse
from collections import Counter
import hashlib
import io
import json
import os
from pathlib import Path
import re
from urllib.parse import urlsplit
from zipfile import ZipFile, is_zipfile

import httpx
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.util import Inches


CASES = {
    "arabic-ten": ("حوكمة استخدام المضادات الحيوية في الماشية وتنسيق جمع البيانات والتوعية البيطرية في نهج الصحة الواحدة", "ar", 10),
    "animal-five": ("Improving antibiotic stewardship in animal health and livestock farming", "en", 5),
    "chinese-five": ("英国 UK-VARSS 2022 畜牧业兽用抗菌药物销售和使用监测简报", "zh", 5),
    "leadership-four": ("Harmonising data collection on antimicrobial use in livestock", "en", 4),
    "analysts-four": ("Harmonising data collection on antimicrobial use in livestock", "en", 4),
}


def save(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def shape_evidence(slide):
    items = Counter()
    def collect(shapes):
        for shape in shapes:
            local_tag = shape._element.tag.rsplit("}", 1)[-1]
            if local_tag == "grpSp":
                items[("group",)] += 1
                collect(shape.shapes)
            if shape.has_text_frame and shape.text.strip():
                items[("text", shape.text)] += 1
            if shape.has_table:
                cells = tuple(tuple(cell.text for cell in row.cells) for row in shape.table.rows)
                items[("table", cells)] += 1
            if shape.has_chart:
                chart = shape.chart
                items[("chart", chart.part.blob)] += 1
                book = chart.part.chart_workbook.xlsx_part
                if book:
                    blob = book.blob
                    data = io.BytesIO(blob)
                    kind = "chart_data_container"
                    if is_zipfile(data):
                        with ZipFile(data) as package:
                            if "xl/workbook.xml" in package.namelist():
                                kind = "workbook"
                    items[(kind, hashlib.sha256(blob).hexdigest())] += 1
            if local_tag == "pic":
                items[("picture", hashlib.sha256(shape.image.blob).hexdigest(),
                       shape.crop_left, shape.crop_right, shape.crop_top, shape.crop_bottom)] += 1
    collect(slide.shapes)
    return items


def source_file(folders, rec):
    for folder in folders:
        try:
            data = (folder / (rec["source_id"] + ".pptx")).read_bytes()
        except (FileNotFoundError, PermissionError):
            continue
        if hashlib.sha256(data).hexdigest() == rec["source_sha256"]:
            return data
    raise ValueError(f"No byte-verified local original for {rec['source_id']}")


def verify(folder, plan, originals):
    deck = Presentation(folder / "brief.pptx")
    ledger = json.loads((folder / "source-report.json").read_bytes())
    qa = json.loads((folder / "qa-report.json").read_bytes())
    assert len(deck.slides) == len(ledger) == len(plan["slides"]) + 1 and ledger[0]["kind"] == "cover"
    assert (plan.get("cover") or {}).get("title", plan["topic"]) == deck.slides[0].shapes.title.text
    rtl = bool(deck.slides[0]._element.xpath('.//a:pPr[@rtl="1"]'))
    if plan["settings"]["language"] == "ar":
        assert rtl and re.search(r"[\u0600-\u06ff]", deck.slides[0].shapes.title.text)
    if plan["settings"]["language"] == "zh":
        assert re.search(r"[\u3400-\u9fff]", deck.slides[0].shapes.title.text)
    totals = Counter()
    for pos, (card, rec) in enumerate(zip(plan["slides"], ledger[1:], strict=True), 2):
        assert rec["outputSlide"] == pos and rec["source_id"] == card["source_id"]
        assert rec["page_id"] == card["id"] and rec["original_page"] == card["page"]
        assert rec["reuse_eligibility"]["nativeReuse"] and rec["assemblyMode"] == "complete original slide"
        original = Presentation(io.BytesIO(source_file(originals, rec))).slides[card["page"] - 1]
        slide = deck.slides[pos - 1]
        expected, actual = shape_evidence(original), shape_evidence(slide)
        missing = Counter({k[0]: n for k, n in (expected - actual).items()})
        assert not missing, (card["source_id"], card["page"], missing)
        for key, n in expected.items():
            totals[key[0]] += n
        notes = slide.notes_slide.notes_text_frame.text
        if original.has_notes_slide:
            original_note = original.notes_slide.notes_text_frame.text
            if original_note.strip():
                assert original_note in notes
                totals["original_page_with_notes"] += 1
        assert rec["source_sha256"] in notes and rec["page_id"] in notes and rec["sourcePage"] in notes
    return {"slides": len(deck.slides), "native_pages": len(ledger) - 1, "source_editions": len({r["source_sha256"] for r in ledger[1:]}),
            "cover_rtl": rtl, "source_content_verified": dict(totals), "bytes": (folder / "brief.pptx").stat().st_size,
            "layout": qa["layout"]["summary"], "warnings": qa["warnings"], "template_designs": qa["template_designs"],
            "model_used": qa["model_used_for_draft"]}


def template_bytes():
    template = Presentation()
    template.slide_width, template.slide_height = Inches(13.333), Inches(7.5)
    for layout, title in ((0, "Forum cover"), (1, "Forum discussion")):
        page = template.slides.add_slide(template.slide_layouts[layout])
        page.shapes.title.text = title
        band = page.shapes.add_shape(MSO_SHAPE.RECTANGLE, 0, Inches(7.18), Inches(13.333), Inches(.32))
        band.fill.solid()
        band.fill.fore_color.rgb = RGBColor.from_string("145568")
        band.line.fill.background()
    stream = io.BytesIO()
    template.save(stream)
    return stream.getvalue()


def run_case(args, key):
    topic, language, count = CASES[key]
    root = args.out / key
    root.mkdir(parents=True, exist_ok=True)
    def ids(plan):
        return [s["id"] for s in plan["slides"]]
    def post(path, **data):
        res = client.post(path, json=data)
        res.raise_for_status()
        return res.json()
    with httpx.Client(base_url=args.url, headers={"Origin":args.url}, trust_env=False, timeout=180) as client:
        session = client.get("/api/session").raise_for_status().json()
        if not session["authenticated"]:
            assert client.get("/api/history").status_code == 401
            session = post("/api/login",role="user",password=os.environ["PPT_STUDIO_USER_PASSWORD"])
            assert session["authenticated"] and session["role"] == "user"
        history = client.get("/api/history").raise_for_status().json()
        audience = {"ar":"مسؤولو الصحة العامة والبيطرية", "zh":"农业政策与监测团队", "en":"Animal health policy teams"}[language]
        audience={"leadership-four":"Senior policy decision makers","analysts-four":"Survey enumerators and research analysts"}.get(key,audience)
        settings = {"count":count, "language":language, "audience":audience, "model":"offline", "mode":"compilation"}
        plan = post("/api/chat", message=topic, settings=settings)
        save(root / "plan.json", plan)
        result = {"corpus":history["stats"], "model_available":session.get("modelAvailable"),
                  "requested_slides":count, "planned_slides":1 + len(ids(plan)),
                  "ranking_strategy":plan["ranking_strategy"],
                  "primary_plan":[[r["sourceId"],r["page"],r["reuseStatus"]] for r in plan["storyline"]],
                  "editable_alternatives":sum(s["selection_type"]=="editable alternative" for s in plan["slides"]),
                  "pages":[[s["source_id"],s["page"]] for s in plan["slides"]], "exports":{}}
        save(root / "results.json", result)
        assert len(ids(plan)) >= 2 and not plan["model_used"]
        moved = post("/api/chat", message="move slide 3 to slide 2")
        save(root / "revision.json", moved)
        expected = ids(plan)
        expected[0], expected[1] = expected[1], expected[0]
        assert ids(moved) == expected
        result["revision_reply"] = moved["reply"]
        result["revised_order_verified"] = True
        preview = client.get(moved["preview_pptx_url"]).raise_for_status()
        (root / "native-preview.pptx").write_bytes(preview.content)
        assert len(Presentation(io.BytesIO(preview.content)).slides) == len(expected) + 1
        for theme in ("original", "nsa", "custom"):
            if theme == "custom":
                sample = template_bytes()
                (root / "custom-template.pptx").write_bytes(sample)
                client.post("/api/template",content=sample,headers={"content-type":"application/octet-stream"}).raise_for_status()
            version = post("/api/export", template=theme)["versions"][-1]
            assert version["template"] == theme
            folder = root / theme
            folder.mkdir(exist_ok=True)
            for url in version["files"].values():
                assert url.startswith("/api/files/")
                (folder / url.rsplit("/", 1)[-1]).write_bytes(client.get(url).raise_for_status().content)
            result["exports"][theme] = verify(folder, moved, args.originals)
            save(root / "results.json", result)
        result["met_requested_count"] = result["planned_slides"] == count
        save(root / "results.json", result)
        print(f"{key}: {result['planned_slides']}/{count} slides; verified {len(result['exports'])} templates", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:17144")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--originals", type=Path, nargs="+", required=True, help="Local presentation directories")
    parser.add_argument("--case", choices=CASES, action="append")
    options = parser.parse_args()
    if urlsplit(options.url).hostname not in ("localhost", "127.0.0.1", "::1"):
        parser.error("Use a loopback staging server")
    for case in options.case or CASES:
        run_case(options, case)
