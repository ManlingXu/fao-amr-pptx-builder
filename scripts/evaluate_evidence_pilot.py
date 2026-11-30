"""Evaluate versioned evidence pages using original PPTX files and a frozen question bank."""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from io import BytesIO
from pathlib import Path
from statistics import mean
from zipfile import BadZipFile

from pptx import Presentation
from pptx.enum.shapes import PP_PLACEHOLDER
from pptx.exc import PackageNotFoundError

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from presentation_search.evidence_search import EvidenceIndex, STRATEGY


def terms(text):
    normalized = "".join(c for c in unicodedata.normalize("NFKD", text.casefold())
                         if not unicodedata.combining(c))
    return set(re.findall(r"[^\W_]+", normalized))


class TermOverlap:
    """Unweighted unique word overlap on the same page metadata and object text."""
    def __init__(self, pages):
        self.features = []
        for page in pages:
            fields = [page.get(k) or "" for k in ("title", "section_title", "source_id", "language", "kind")]
            for obj in page["objects"]:
                fields.extend((obj["text"], obj["kind"]))
            self.features.append(((page["source_id"], page["page_number"]), terms(" ".join(fields))))

    def search(self, query, allowed):
        query_terms = terms(query)
        ranked = [(len(query_terms & features), key) for key, features in self.features if key in allowed]
        return [key for score, key in sorted(ranked, key=lambda hit: (-hit[0], hit[1])) if score][:5]


def ranking_metrics(gold, hits):
    ranks = [i for i, hit in enumerate(hits[:5], 1) if hit in gold]
    return {"recall@1": len(gold.intersection(hits[:1])) / len(gold),
            "recall@5": len(gold.intersection(hits[:5])) / len(gold),
            "hit@1": int(1 in ranks), "hit@5": int(bool(ranks)),
            "MRR@5": 1 / ranks[0] if ranks else 0.0}


def aggregate(cases):
    summary = {}
    for model in ("term_overlap", STRATEGY):
        metrics = {}
        for kind in ("positive", "partial", "negative"):
            scored = [c["models"][model]["metrics"] for c in cases if c["kind"] == kind and "models" in c]
            result = {"cases": len(scored)}
            if kind == "negative":
                empty = sum(r["empty"] for r in scored)
                result.update(empty_results=empty, empty_result_rate=empty / len(scored) if scored else None)
            else:
                for name in ("recall@1", "recall@5", "hit@1", "hit@5", "MRR@5"):
                    result[name] = round(mean(r[name] for r in scored), 6) if scored else None
            metrics[kind] = result
        summary[model] = metrics
    return summary


def benchmark(pages, questions):
    index = EvidenceIndex(pages)
    baseline = TermOverlap(pages)
    available = {(p["source_id"], p["page_number"]) for p in pages}
    if len(available) != len(pages):
        raise ValueError("Question bank identifies one edition per source/page; duplicate locator in pilot")
    # Derive baseline eligibility independently, from publication metadata only.
    publication_years = {}
    for page in pages:
        match = re.fullmatch(r"(\d{4})(?:-\d{2}(?:-\d{2})?)?", str(page.get("issued", "")))
        if match:
            publication_years[page["source_id"], page["page_number"]] = int(match.group(1))
    cases = []
    for row in questions:
        kind = row["kind"]
        if kind not in ("positive", "partial", "negative"):
            raise ValueError(f"Unsupported question kind {kind}")
        gold = {(s, n) for s, nums in json.loads(row["accepted_source_pages"]).items() for n in nums}
        min_year = int(row["min_year"]) if row.get("min_year") else None
        allowed = (available if min_year is None else
                   {key for key, year in publication_years.items() if year >= min_year})
        eligible = gold & allowed
        case = {k: row[k] for k in ("case", "kind", "language", "partition")}
        case.update(gold_in_pilot=[list(k) for k in sorted(eligible)], gold_outside_pilot=len(gold - available))
        cases.append(case)
        if min_year is not None:
            case.update(requested_min_year=min_year, gold_below_or_unknown_year=len((gold & available) - allowed))
        if kind != "negative" and not eligible:
            case["exclusion"] = "no_eligible_gold_in_year_range" if gold & available else "no_gold_in_pilot"
            continue
        if kind == "negative" and gold:
            raise ValueError("Negative case contains accepted source pages")
        filters = {"min_year": min_year} if min_year is not None else {}
        candidates = index.search(row["prompt"], limit=5, **filters)["results"]
        ranks = {STRATEGY: [(p["source_id"], p["page_number"]) for p in candidates],
                 "term_overlap": baseline.search(row["prompt"], allowed)}
        case["models"] = {name: {"top5": hits, "year_filter_violations": sorted(set(hits) - allowed),
                                 "metrics": {"empty": not hits} if kind == "negative" else
                                 ranking_metrics(eligible, hits)}
                          for name, hits in ranks.items()}
    return {"strategy": STRATEGY, "case_count": len(cases), "pilot_pages": len(pages),
            "excluded": dict(Counter(c["exclusion"] for c in cases if "exclusion" in c)),
            "overall": aggregate(cases),
            "by_language": {lang: aggregate([c for c in cases if c["language"] == lang])
                            for lang in sorted({c["language"] for c in cases})},
            "cases": cases}


OUTCOMES = ("passed", "failed", "missing", "extra", "skipped")


class Audit:
    def __init__(self):
        self.counts = defaultdict(Counter)
        self.issues = []
        self.source = self.page = None

    def record(self, field, outcome, shape=None, reason=None):
        self.counts[field][outcome] += 1
        if outcome != "passed":
            self.issues.append({"source_id": self.source, "page_number": self.page,
                                "field": field, "shape_id": shape, "outcome": outcome, "reason": reason})

    def compare(self, field, expected, actual, shape=None):
        self.record(field, "passed" if expected == actual else "failed", shape)

    @staticmethod
    def summary(counts):
        return {"checked": counts["passed"] + counts["failed"],
                **{key: counts[key] for key in OUTCOMES}}

    def result(self):
        totals = sum(self.counts.values(), Counter())
        return {"totals": self.summary(totals),
                "by_field": {f: self.summary(c) for f, c in sorted(self.counts.items())},
                "issues": self.issues}


def shape_leaves(shapes):
    for shape in shapes:
        if shape.element.tag.endswith("}grpSp"):
            yield from shape_leaves(shape.shapes)
        else:
            yield shape


def native_text(value):
    return value.replace("\v", "\n").replace("\r\n", "\n")


def chart_content(audit, shape, extracted):
    chart = shape.chart
    sid = str(shape.shape_id)
    actual = extracted.get("chart", {})
    if chart.has_title and chart.chart_title.has_text_frame:
        audit.compare("chart_title", native_text(chart.chart_title.text_frame.text), actual.get("title"), sid)
    series_rows = actual.get("series", [])
    series_index = 0
    for plot in chart.plots:
        for series in plot.series:
            if series_index >= len(series_rows):
                audit.record("chart_series", "missing", sid)
                series_index += 1
                continue
            row = series_rows[series_index]
            series_index += 1
            name = series.name
            audit.compare("chart_series_name", name, row.get("name"), sid)
            if not name or not hasattr(plot, "categories") or not plot.categories.depth:
                audit.record("chart_values", "skipped", sid, "Values require a named category series")
                continue
            categories = plot.categories.flattened_labels
            values = series.values
            expected = [(i, categories[i], value) for i, value in enumerate(values)
                        if i < len(categories) and value is not None and categories[i]]
            points = row.get("points", [])
            try:
                same = len(expected) == len(points) and all(
                    i == point["index"] and " / ".join(label) == point["category"] and
                    (len(label) == 1 or list(label) == point.get("category_path")) and
                    math.isclose(float(value), float(point["value"]), rel_tol=1e-13, abs_tol=0.0)
                    for (i, label, value), point in zip(expected, points))
            except (TypeError, ValueError, KeyError):
                same = False
            audit.record("chart_values", "passed" if same else "failed", sid)
    for _ in series_rows[series_index:]:
        audit.record("chart_series", "extra", sid)


def audit_page(audit, slide, record):
    slide_part = str(slide.part.partname).lstrip("/")
    audit.compare("page_part_at_original_ordinal", slide_part, record.get("part"))
    # Multiple malformed or duplicate IDs must remain visible to the comparison.
    objects = defaultdict(list)
    for obj in record["objects"]:
        objects[obj["kind"], str(obj.get("shape_id"))].append(obj)

    def take(kind, shape, expected_part):
        sid = str(shape.shape_id)
        bucket = objects[kind, sid]
        if not bucket:
            audit.record(kind, "missing", sid)
            return None
        obj = bucket.pop(0)
        audit.compare(kind + "_part", expected_part, obj.get("part"), sid)
        return obj

    def check_text(kind, shape, part):
        value = native_text(shape.text_frame.text)
        if value.strip():
            obj = take(kind, shape, part)
            if obj is not None:
                audit.compare(kind, value, obj.get("text"), str(shape.shape_id))

    for shape in shape_leaves(slide.shapes):
        sid = str(shape.shape_id)
        if shape.has_text_frame:
            check_text("text", shape, slide_part)
            if shape.is_placeholder and shape.placeholder_format.type in (PP_PLACEHOLDER.TITLE, PP_PLACEHOLDER.CENTER_TITLE):
                title = native_text(shape.text_frame.text).strip()
                if title:
                    audit.compare("native_slide_title", title, record["title"], sid)
        if shape.has_table:
            obj = take("table", shape, slide_part)
            if obj is not None:
                rows = [[native_text(cell.text) for cell in row.cells] for row in shape.table.rows]
                audit.compare("table_rows_and_cells", rows, obj.get("table", {}).get("rows"), sid)
        if shape.has_chart:
            obj = take("chart", shape, str(shape.chart.part.partname).lstrip("/"))
            if obj is not None:
                try:
                    chart_content(audit, shape, obj)
                except (AttributeError, ValueError, IndexError, KeyError, NotImplementedError) as exc:
                    audit.record("chart_read", "skipped", sid, "python-pptx chart reader: " + type(exc).__name__)
        if shape.element.tag.endswith("}pic"):
            rid = shape.element.blip_rId
            if rid is None:
                audit.record("image", "skipped", sid, "Linked or unavailable embedded picture")
                continue
            media = slide.part.related_part(rid)
            obj = take("image", shape, str(media.partname).lstrip("/"))
            if obj is not None:
                audit.compare("image_sha256", hashlib.sha256(media.blob).hexdigest(), obj.get("asset_sha256"), sid)
    if slide.has_notes_slide:
        notes = slide.notes_slide
        for ph in notes.placeholders:
            if ph.placeholder_format.type == PP_PLACEHOLDER.BODY and ph.has_text_frame:
                check_text("notes", ph, str(notes.part.partname).lstrip("/"))
    for (kind, sid), rest in objects.items():
        for _ in rest:
            audit.record(kind, "extra", sid)


def audit_originals(pages, originals):
    docs = defaultdict(list)
    for page in pages:
        docs[page["source_id"]].append(page)
    audit = Audit()
    sources = []
    for source_id, records in sorted(docs.items()):
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,159}", source_id):
            raise ValueError("Invalid source ID")
        audit.source, audit.page = source_id, None
        source = {"source_id": source_id, "selected_pages": len(records), "compared_pages": 0}
        sources.append(source)
        if any(p["kind"] != "pptx" for p in records):
            audit.record("original_file", "skipped", reason="PPTX oracle only")
            continue
        path = originals / (source_id + ".pptx")
        if not path.is_file():
            audit.record("original_file", "missing")
            continue
        try:
            data = path.read_bytes()
        except OSError as exc:
            audit.record("original_file", "failed", reason=type(exc).__name__)
            continue
        digest = hashlib.sha256(data).hexdigest()
        source["original_sha256"] = digest
        if any(p["source_sha256"] != digest for p in records):
            audit.record("original_sha256", "failed", reason="Different original version; page checks withheld")
            continue
        audit.record("original_sha256", "passed")
        try:
            prs = Presentation(BytesIO(data))
        except (BadZipFile, ValueError, PackageNotFoundError, KeyError) as exc:
            audit.record("original_parse", "failed", reason=type(exc).__name__)
            continue
        # Presentation.slides can rename slide parts. Resolve original rIds via the
        # package relationship graph before any convenience accessor renumbers them.
        slides = [prs.part.related_slide(entry.rId) for entry in prs.part._element.sldIdLst]
        source["original_slide_count"] = len(slides)
        for record in records:
            ordinal = record["page_number"]
            audit.page = ordinal
            if not 1 <= ordinal <= len(slides):
                audit.record("original_slide", "missing")
                continue
            audit_page(audit, slides[ordinal - 1], record)
            source["compared_pages"] += 1
    return {**audit.result(), "sources": sources}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("originals", "index", "questions", "out"):
        parser.add_argument("--" + key, type=Path, required=True)
    args = parser.parse_args()
    manifest = json.loads(args.index.read_text(encoding="utf-8"))
    if manifest.get("schema_version") != 1 or not isinstance(manifest.get("pages"), list):
        raise ValueError("Expected schema_version 1 and pages array")
    with args.questions.open(encoding="utf-8-sig", newline="") as stream:
        results = benchmark(manifest["pages"], csv.DictReader(stream))
    report = {
        "index_sha256": hashlib.sha256(args.index.read_bytes()).hexdigest(),
        "questions_sha256_lf": hashlib.sha256(args.questions.read_bytes().replace(b"\r\n", b"\n")).hexdigest(),
        "retrieval": results, "originals": audit_originals(manifest["pages"], args.originals),
        "interpretation": [
            "Page-level macro recall uses accepted pages present in this pilot. Hit@k measures any accepted page.",
            "MRR@5 is zero without a relevant top-five hit. Partial cases score only their supported component.",
            "Negative cases measure an empty search result, not downstream answer abstention.",
            "min_year denotes inclusive publication year; pages with unknown publication year are ineligible when filtered.",
            "Scores compare plain word overlap with the actual versioned EvidenceIndex strategy. No embeddings or paid models.",
            "The PPTX oracle compares selected slide parts, nonblank native text, notes bodies, tables, embedded pictures "
            "and supported named category chart series, including hierarchical labels. It does not render slides, OCR pictures or verify PDF content.",
            "Chart values use python-pptx numeric values and plot categories; no claims about chart axes or visual semantics.",
            "Checked counts mean compared values. Missing, extra and skipped entries are reported separately.",
        ],
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"{results['pilot_pages']} pages; {results['case_count']} questions; exclusions {results['excluded']}")
    for name, group in results["overall"].items():
        print(name, json.dumps(group["positive"]), "negative", json.dumps(group["negative"]))
    print("Original checks", json.dumps(report["originals"]["totals"]))


if __name__ == "__main__":
    main()
