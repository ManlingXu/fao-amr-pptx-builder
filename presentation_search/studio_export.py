"""Publish a reviewed Studio outline, source ledger and measured layout checks atomically."""
from __future__ import annotations

import json
import hashlib
from io import BytesIO
import os
import re
import tempfile
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.opc.constants import RELATIONSHIP_TYPE as RT
from pptx.util import Inches, Pt
from PIL import Image

from .assembly import P, assemble_slides
from .brief_export import _add_source_notes, _demo_template, _evidence_deck, _textbox, _verify
from .layout_validation import validate_layout
from .local_brief import _check_template
from .templating import apply_template, inspect_template
from .native_slides import build_native, inventory, verify_native, DEFAULT_SIZE


def _write(path, data):
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _canvas(deck):
    return tuple(tuple(int(deck._element.find(P + tag).get(k)) for k in ("cx", "cy"))
                 for tag in ("sldSz", "notesSz"))


def _fit_rebuilt(path, canvas):
    """Fit rebuilt shapes into an original deck's canvas without stretching images."""
    deck = Presentation(path)
    if _canvas(deck) == canvas:
        return
    (width, height), (note_width, note_height) = canvas
    scale = min(width / deck.slide_width, height / deck.slide_height)
    dx, dy = (width - deck.slide_width * scale) / 2, (height - deck.slide_height * scale) / 2
    for slide in deck.slides:
        for shape in slide.shapes:
            x, y, w, h = shape.left, shape.top, shape.width, shape.height
            shape.left, shape.top = round(dx + x * scale), round(dy + y * scale)
            shape.width, shape.height = round(w * scale), round(h * scale)
            for prop in shape._element.xpath(".//a:rPr | .//a:defRPr | .//a:endParaRPr"):
                if prop.get("sz"):
                    prop.set("sz", str(max(100, round(int(prop.get("sz")) * scale))))
    deck.slide_width, deck.slide_height = width, height
    note = deck._element.find(P + "notesSz")
    note.set("cx", str(note_width))
    note.set("cy", str(note_height))
    deck.save(path)


def _format_digests(path, indices, slides, records):
    """Lay out the author's concise bilingual source digests as editable teaching slides."""
    deck = Presentation(path)
    for page, idx in zip(deck.slides, indices, strict=True):
        card, record = slides[idx], records[idx]
        if not card["digest"]:
            continue
        zh = card["display_language"] == "zh"
        page.background.fill.solid()
        page.background.fill.fore_color.rgb = RGBColor.from_string("F8F8F3")
        title = page.shapes.title
        for shape in list(page.shapes):
            if shape.shape_id != title.shape_id:
                shape._element.getparent().remove(shape._element)
        title.left, title.top, title.width, title.height = map(Inches, (.76, 1.09, 11.75, 1.25))
        title.text = card["title"]
        for para in title.text_frame.paragraphs:
            para.font.name = "Aptos Display"
            para.font.color.rgb = RGBColor.from_string("153F3F")
            para.font.bold, para.font.size = True, Pt(32 if len(card["title"]) > 65 else 39)
        label = ("兽医培训简报" if zh else "VETERINARY TRAINING BRIEF") + "    /    " + card["country"].upper()
        _textbox(page, label, .77, .42, 9.8, .33, 13, "24685D", bold=True)
        _textbox(page, f"{idx+1:02d} / {len(slides):02d}", 11.50, .42, 1.20, .33, 13, "37615A", bold=True)
        _textbox(page, card["body"], .78, 2.49, 8.0, 1.91, 22 if len(card["body"]) > 220 else 25, "243B38")
        _textbox(page, "原始资料页码" if zh else "PUBLISHER SLIDE", 9.35, 2.51, 3.04, .34, 13, "24685D", bold=True)
        _textbox(page, str(card["page"]), 9.30, 2.94, 2.7, 1.03, 49, "24685D", bold=True)
        _textbox(page, str(card["issued"] or ""), 9.36, 4.05, 2.93, .4, 15, "3C5750")
        _textbox(page, "讨论" if zh else "DISCUSSION", .78, 4.74, 8.0, .35, 13, "24685D", bold=True)
        _textbox(page, card["discussion"], .78, 5.21, 11.60, .89, 19, "243B38")
        label = ("资料来源  ·  " if zh else "Source   ·   ") + record["deckTitle"].removeprefix("Evidence digest — ")
        credit = _textbox(page, label, .78, 6.64, 11.80, .62, 12, "37615A")
        credit.text_frame.paragraphs[0].runs[0].hyperlink.address = record["sourcePage"]
    deck.save(path)


def _assemble(corpus, stage, work, topic, rows, slides, warnings):
    paths, records, parsed = _verify(corpus, rows, work)
    for record, card in zip(records, slides):
        if card["digest"]:
            record["digestSlideNumber"] = record["slideNumber"]
            record["originalPublisherSlide"] = card["page"]
            record["evidenceKind"] = "Bilingual editorial digest of the cited publisher slide"
            record["hashScope"] = "Local digest PowerPoint file"
            record["digestSHA256"] = record["sourceHash"]
    methods = [slide["method"] for slide in slides]
    canvas, dims = None, {}
    for i, (path, _) in enumerate(paths):
        if methods[i] == "compilation":
            if path not in dims:
                dims[path] = _canvas(Presentation(path))
            canvas = canvas or dims[path]
            if canvas != dims[path]:
                methods[i] = "reconstruction"
                warnings.append(f"Slide {i+1} was rebuilt to fit the presentation canvas.")
    adapted = {row["slide_id"]: {"title": slide["title"], "body": slide["body"]}
               for row, slide in zip(rows, slides)}
    draft = work / "content.pptx"

    def rebuild(indices):
        path = work / "excerpts.pptx"
        _evidence_deck([paths[i] for i in indices], [records[i] for i in indices],
                       parsed, topic, path, adaptations=adapted)
        if any(slides[i]["digest"] for i in indices):
            _format_digests(path, indices, slides, records)
        return path

    native = [i for i, mode in enumerate(methods) if mode == "compilation"]
    rebuilt = [i for i, mode in enumerate(methods) if mode == "reconstruction"]
    if native:
        picks = list(paths)
        if rebuilt:
            excerpts = rebuild(rebuilt)
            _fit_rebuilt(excerpts, canvas)
            for n, idx in enumerate(rebuilt, 1):
                picks[idx] = excerpts, n
        try:
            warnings.extend(assemble_slides(picks, draft)["warnings"])
        except ValueError:
            warnings.append("The original Office objects could not be combined. Verified editable excerpts were used.")
            methods = ["reconstruction"] * len(rows)
            draft = rebuild(list(range(len(rows))))
    else:
        draft = rebuild(rebuilt)
    deck = Presentation(draft)
    deck.core_properties.title = topic
    for number, (slide, record, card, mode) in enumerate(zip(deck.slides, records, slides, methods), 1):
        if mode == "compilation":
            _add_source_notes(slide, record)
        notes = slide.notes_slide.notes_text_frame
        notes.add_paragraph().text = card["notes"]
        if card["digest"]:
            notes.add_paragraph().text = f"Evidence digest page {card['local_page']} · Original publisher slide {card['page']}"
        record.update(outputSlide=number, assemblyMode=mode, presenterNote=card["notes"])
        if card["digest"]:
            record["slideNumber"] = card["page"]
    deck.save(stage / "brief.pptx")
    return records


def _direction(shape, *, right=False):
    for p in shape.text_frame.paragraphs:
        rtl = bool(re.search(r"[\u0600-\u06ff]", p.text))
        props = p._p.get_or_add_pPr()
        props.set("rtl", "1" if rtl else "0")
        props.set("algn", "r" if right or rtl else "l")
    return shape


def _assemble_evidence(evidence, stage, topic, rows, slides):
    deck = Presentation()
    deck.slide_width, deck.slide_height = Inches(13.333), Inches(7.5)
    deck.core_properties.title = topic
    records = []
    for pos, (row, card, picture) in enumerate(zip(rows, slides, evidence.verify(rows), strict=True), 1):
        slide = deck.slides.add_slide(deck.slide_layouts[5])
        ar = card["display_language"].casefold().split("-")[0] == "ar"
        if ar:
            label, credit = "مقتطفات من المصدر", f"{card['source']} · الصفحة {card['page']}"
        else:
            label, credit = "Source excerpts", f"{card['source']} · Original page {card['page']}"
        _direction(_textbox(slide, label, .8, .36, 11.7, .42, 14, "16665D", bold=True), right=ar)
        title = slide.shapes.title
        title.left, title.top, title.width, title.height = map(Inches, (.8, .98, 11.7, 1.28))
        title.text = card["title"]
        for p in title.text_frame.paragraphs:
            p.font.size, p.font.name, p.font.bold = Pt(26 if len(card["title"]) > 76 else 34), "Aptos", True
            p.font.color.rgb = RGBColor.from_string("163B3A")
        _direction(title)
        width = 7.55 if picture else 11.7
        _direction(_textbox(slide, card["body"], .8, 2.47, width, 3.52,
                            18 if len(card["body"]) > 260 else 22, "203A37"))
        if picture:
            with Image.open(BytesIO(picture)) as img:
                ratio = img.width / img.height
            w = min(3.63, 2.77 * ratio)
            h = w / ratio
            slide.shapes.add_picture(BytesIO(picture), Inches(8.73+(3.63-w)/2), Inches(2.49+(2.77-h)/2),
                                     Inches(w), Inches(h))
            _direction(_textbox(slide, card["visual"]["credit"], 8.73, 5.42, 3.63, .50, 11, "46605D"))
        source = _direction(_textbox(slide, credit, .8, 6.48, 11.7, .60, 13, "16665D"), right=ar)
        if card["url"]:
            source.text_frame.paragraphs[0].runs[0].hyperlink.address = card["url"]
        frame = slide.notes_slide.notes_text_frame
        frame.text = card["notes"]
        for value in (credit, card["url"], card["id"], "SHA-256 " + card["source_sha256"]):
            if value:
                p = frame.add_paragraph()
                p.text = value
                if value == card["url"]:
                    p.runs[0].hyperlink.address = value
        for claim in card["claims"]:
            frame.add_paragraph().text = claim["text"]
            for ref in claim["references"]:
                frame.add_paragraph().text = f"{ref['object_id']} · {ref['kind']} · {ref['field']} [{ref['start']}:{ref['end']}] · {ref['excerpt']}"
        if picture:
            vis = card["visual"]
            frame.add_paragraph().text = f"{vis['object_id']} · {vis['asset_sha256']} · {vis['credit']} · {vis['license']}"
        for p in frame.paragraphs:
            if re.search(r"[\u0600-\u06ff]", p.text):
                props = p._p.get_or_add_pPr()
                props.set("rtl", "1")
                props.set("algn", "r")
        records.append({"outputSlide": pos, "page_id": card["id"], "original_page": card["page"],
                        "source_id": card["source_id"], "source_sha256": card["source_sha256"], "claims": card["claims"],
                        "visual": card["visual"], "sourcePage": card["url"], "sourceHash": card["source_sha256"],
                        "slideId": card["id"], "deckTitle": card["source"], "slideNumber": card["page"],
                        "sourceLanguage": card["source_language"], "issued": card["issued"], "sourceFormat": card["format"],
                        "assemblyMode": card["method"], "presenterNote": card["notes"], "evidence": card["evidence"]})
    deck.save(stage / "brief.pptx")
    return records


def _has_publisher_link(location, url):
    # Publisher notes can contain a slideshow action with an empty relationship ID.
    relationships = location.part.rels
    return any(rid in relationships and relationships[rid].reltype == RT.HYPERLINK
               and relationships[rid].is_external and relationships[rid].target_ref == url
               for rid in location._element.xpath(".//a:hlinkClick/@r:id"))


def _verify_evidence_export(deck, records):
    for slide, record in zip(deck.slides, records, strict=True):
        text = "\n".join(slide._element.xpath(".//a:t/text()"))
        notes = slide.notes_slide.notes_text_frame.text
        if record["source_sha256"] not in notes or record["page_id"] not in notes:
            raise ValueError("Original source identity was lost during export.")
        if record["sourcePage"]:
            for location in (slide, slide.notes_slide):
                if not _has_publisher_link(location, record["sourcePage"]):
                    raise ValueError("A required publisher hyperlink was lost during export.")
        for claim in record["claims"]:
            if not all(line in text for line in claim["text"].splitlines()) or not all(
                    r["object_id"] in notes and r["field"] in notes for r in claim["references"]):
                raise ValueError("An original passage or field reference was lost during export.")
        visual = record["visual"]
        if visual and not any(hashlib.sha256(rel.target_part.blob).hexdigest() == visual["asset_sha256"]
                              for rel in slide.part.rels.values() if not rel.is_external and rel.reltype.endswith("/image")):
            raise ValueError("An approved picture was lost during export.")


def native_design_path(design, template_path, work):
    if design == "field":
        template_path = work / "field.pptx"
        _demo_template(template_path)
    elif design == "nsa":
        template_path = Path(os.environ.get("PPT_STUDIO_NSA_TEMPLATE") or
                             Path(__file__).resolve().parents[1]/"deploy/render/vendor/studio/dist/templates/nsa.pptx")
        if not template_path.is_file() or hashlib.sha256(template_path.read_bytes()).hexdigest() != "685e6cfee7f400af831b696724706af20159804275ee5c29f74210a9606048eb":
            raise ValueError("Configure the verified NSA template on this host.")
    elif design == "custom" and not template_path:
        raise ValueError("Upload a PowerPoint template for the custom theme.")
    return template_path


def _require_template_geometry(slide):
    checked=slide["templateValidation"]
    if not checked["passed"]:
        problems=", ".join(dict.fromkeys(error["code"] for error in checked["errors"]))
        raise ValueError(f"Saved slide {slide['slideNumber']} geometry: {problems}")


def _publish_native(evidence,output,topic,rows,cards,settings,template_path,warnings,signature):
    design=settings["template"]
    version_id="v-"+uuid4().hex[:14]
    with tempfile.TemporaryDirectory(dir=output,prefix=".studio-") as temp:
        work=Path(temp)
        stage=work/"release"
        stage.mkdir()
        template_path = native_design_path(design, template_path, work)
        target=inspect_template(template_path) if design!="original" else None
        size=(target["slideWidth"],target["slideHeight"]) if target else DEFAULT_SIZE
        draft=stage/"brief.pptx"
        layout_sources = {}
        records, messages, fingerprints=build_native(evidence,rows,cards,topic,settings,work,draft,size,
                                                     target_canvas=bool(target),layout_sources=layout_sources)
        warnings.extend(messages)
        content=[r for r in records if r["kind"]=="source_slide"]
        designs=[]
        layout=None
        if target:
            roles={}
            for record in records:
                role=record["role"]
                integrity=record.get("native_integrity",{})
                if role not in {"cover","divider","section","closing","alternative","visual"}:
                    role="visual" if integrity.get("charts") or integrity.get("tables") else "content"
                roles[record["outputSlide"]]=role
            styled=work/"styled.pptx"
            try:
                source_pages={r["outputSlide"]:r for r in content}
                for attempt in range(2):
                    result=apply_template(draft,Path(template_path),styled,slide_roles=roles,presentation_title=topic,
                                          source_pages=source_pages,language=settings["language"])
                    slide_designs=result["template"]["slideDesigns"]
                    checked_records=[dict(r,template_decision=d) for r,d in zip(records,slide_designs,strict=True)]
                    geometry=validate_layout(styled,native_sources=layout_sources,template_path=Path(template_path),
                                             records=checked_records)
                    if len(geometry["slides"])!=len(records):
                        raise ValueError("The template changed the approved slide count.")
                    for slide,record in zip(geometry["slides"],records,strict=True):
                        if record["kind"]!="source_slide":
                            _require_template_geometry(slide)
                    retry=False
                    for original,record in zip(fingerprints,content,strict=True):
                        pos=record["outputSlide"]
                        decision=slide_designs[pos-1]
                        if decision["status"]=="adapted":
                            original=inventory(*layout_sources[pos],design=decision)
                        try:
                            integrity=verify_native(original,styled,pos,design=decision,
                                                    anchor_scale=record["canvas_fit"]["scale"])
                            _require_template_geometry(geometry["slides"][pos-1])
                            record["native_integrity"]=integrity
                        except ValueError as exc:
                            if attempt or decision["status"]!="adapted":
                                raise
                            # Keep independently verified pages on their chosen target layouts.
                            record["canvas_fit"]["frame_limit"]="Native integrity verification: "+str(exc)
                            retry=True
                    if not retry:
                        layout=geometry
                        break
                inspected=Presentation(styled)
                if len(inspected.slides)!=len(records) or (records[0]["kind"]=="cover" and
                       topic not in inspected.slides[0]._element.xpath(".//a:t/text()")):
                    raise ValueError("The template changed the approved cover title or slide count.")
                os.replace(styled,draft)
                warnings.extend(result["warnings"])
                designs=result["template"].get("slideDesigns",[])
            except ValueError as exc:
                layout=None
                warnings.append("The original slide designs were retained because template integrity could not be verified. "+str(exc))
                designs=[{"slide":r["outputSlide"],"role":r["role"],"status":"source-preserved","reason":str(exc)}
                         for r in records]
            for record, design_decision in zip(records, designs, strict=True):
                record["template_decision"] = design_decision
        deck=Presentation(draft)
        if target and len(deck.slides)!=len(records):
            raise ValueError("The final template export changed the approved slide count.")
        links=0
        for rec in content:
            page=deck.slides[rec["outputSlide"]-1]
            notes=page.notes_slide.notes_text_frame.text
            if rec["source_sha256"] not in notes or rec["page_id"] not in notes:
                raise ValueError("A native slide lost its original-page identity in the speaker notes.")
            if rec["sourcePage"]:
                if not _has_publisher_link(page.notes_slide, rec["sourcePage"]):
                    raise ValueError("A native slide lost its publisher link in the notes.")
                links+=1
        if layout is None:
            layout=validate_layout(draft,native_sources=layout_sources,
                                   template_path=Path(template_path) if target else None,records=records)
            if target:
                for slide in layout["slides"]:
                    _require_template_geometry(slide)
                for original,record in zip(fingerprints,content,strict=True):
                    record["native_integrity"]=verify_native(original,draft,record["outputSlide"],
                                                             anchor_scale=record["canvas_fit"]["scale"])
        source_count=len({r["source_sha256"] for r in content})
        qa={"requested_slides":settings["count"],"actual_slides":len(records),"coverage_gap":max(0,settings["count"]-len(records)),
            "source_hashes_and_excerpts_verified":True,"claim_verification":"original-field equality",
            "semantic_entailment":"not assessed","native_slides_verified":len(content),"speaker_notes_present":True,
            "source_links_and_speaker_notes_present":links==len(content),"publisher_links_verified":links,
            "slides_without_publisher_url":[r["outputSlide"] for r in content if not r["sourcePage"]],
            "distinct_sources":source_count,"model_used_for_draft":False,"template_designs":designs,
            "method_counts":dict(Counter(r["assemblyMode"] for r in records)),"layout":layout,
            "warnings":list(dict.fromkeys(warnings))}
        files={"pptx":"brief.pptx","sources":"source-report.json","qa":"qa-report.json"}
        _write(stage/files["sources"],records)
        _write(stage/files["qa"],qa)
        version={"id":version_id,"slide_count":len(records),"files":files,"mode":settings["mode"],
                 "template":design,"language":settings["language"],"topic":topic,"created_at":datetime.now(timezone.utc).isoformat(),
                 "source_count":source_count,"qa_summary":layout["summary"],"signature":signature}
        stage.rename(output/version_id)
        return version


def publish(corpus, output, topic, rows, slides, settings, template_path, warnings, signature, model_used, *, evidence=None):
    output.mkdir(parents=True, exist_ok=True)
    if output.resolve().is_relative_to(corpus.resolve()):
        raise ValueError("Session outputs must be outside the corpus.")
    if settings["template"] == "custom":
        if not template_path:
            raise ValueError("Upload a PowerPoint template for the custom theme.")
        _check_template(template_path)
    if evidence and settings["mode"] in ("hybrid","compilation"):
        return _publish_native(evidence,output,topic,rows,slides,settings,template_path,warnings,signature)
    version_id = "v-" + uuid4().hex[:14]
    with tempfile.TemporaryDirectory(dir=output, prefix=".studio-") as temp:
        root = Path(temp)
        stage, work = root / "release", root / "work"
        stage.mkdir()
        work.mkdir()
        records = (_assemble_evidence(evidence, stage, topic, rows, slides) if evidence else
                   _assemble(corpus, stage, work, topic, rows, slides, warnings))
        deck_path = stage / "brief.pptx"
        if settings["template"] != "original":
            if settings["template"] == "field":
                template_path = work / "field.pptx"
                _demo_template(template_path)
            styled = work / "styled.pptx"
            warnings.extend(apply_template(deck_path, Path(template_path), styled)["warnings"])
            os.replace(styled, deck_path)
        deck = Presentation(deck_path)
        if evidence:
            _verify_evidence_export(deck, records)
        notes_verified = all(
            record["sourcePage"] in slide.notes_slide.notes_text_frame.text
            and " ".join(record["presenterNote"].split()) in " ".join(slide.notes_slide.notes_text_frame.text.split())
            for slide, record in zip(deck.slides, records, strict=True))
        if not notes_verified:
            raise ValueError("A source citation or presenter note was lost during generation.")
        layout = validate_layout(deck_path)
        source_count = len({r["sourceHash"] for r in records})
        numeric_review = []
        if model_used:
            for i, (row, card) in enumerate(zip(rows, slides, strict=True), 1):
                def numbers(value):
                    return set(re.findall(r"\d+(?:[.,]\d+)*", value))
                source_numbers = numbers(row["title"] + " " + row["evidence"])
                new_numbers = numbers(card["title"] + " " + card["body"] + " " + card["notes"]) - source_numbers
                if new_numbers:
                    numeric_review.append({"slide": i, "figures_to_check": sorted(new_numbers)})
            if numeric_review:
                warnings.append("Some generated figures do not match the source excerpt verbatim. Review the numeric checks.")

        qa = {"topic": topic, "requested_slides": settings["count"], "actual_slides": len(deck.slides),
              "coverage_gap": max(0, settings["count"] - len(deck.slides)),
              "distinct_sources": source_count, "source_hashes_and_excerpts_verified": True,
              "verified_material": "Locally generated editorial digest files and their embedded excerpts"
                  if all(s["digest"] for s in slides) else "Locally indexed presentation files and their embedded excerpts",
              "source_links_and_speaker_notes_present": notes_verified,
              "method_counts": dict(Counter(record["assemblyMode"] for record in records)),
              "requested_language": settings["language"], "model_used_for_draft": model_used,
              "generated_figures_needing_review": numeric_review,
              "warnings": list(dict.fromkeys(warnings)), "layout": layout,
              "manual_review": ["Check projected text and chart legibility in PowerPoint.",
                                "Review source licence exceptions and any third-party visuals.",
                                "Review translated or rewritten claims before presentation."]}
        if evidence:
            missing_urls = [r["outputSlide"] for r in records if not r["sourcePage"]]
            qa.update(verified_material="Pinned original file bytes and the selected native fields",
                      claim_verification="original-field equality", semantic_entailment="not assessed",
                      original_picture_count=sum(r["visual"] is not None for r in records),
                      source_links_and_speaker_notes_present=notes_verified and not missing_urls,
                      speaker_notes_present=notes_verified, publisher_links_verified=len(records)-len(missing_urls),
                      slides_without_publisher_url=missing_urls)
        files = {"pptx": deck_path.name, "sources": "source-report.json", "qa": "qa-report.json"}
        _write(stage / files["sources"], records)
        _write(stage / files["qa"], qa)
        version = {"id": version_id, "slide_count": len(records), "files": files, "mode": settings["mode"],
                   "template": settings["template"], "language": settings["language"], "topic": topic,
                   "created_at": datetime.now(timezone.utc).isoformat(), "source_count": source_count,
                   "qa_summary": layout["summary"], "signature": signature}
        stage.rename(output / version_id)
    return version
