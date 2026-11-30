"""Compare original-slide planning with top-ranked native pages on frozen event briefs."""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if __package__ in (None, ""):
    sys.path.insert(0, str(ROOT))

from presentation_search.evidence_search import EvidenceIndex
from presentation_search.slide_curation import curate_slides


def pageset(groups):
    return {(src, n) for src, numbers in groups.items() for n in numbers}


def measure(rows, case, front, sources):
    keys = [(r["source_id"], r["page_number"]) for r in rows]
    chosen = set(keys)
    required = [pageset(group) for group in case["targets"]]
    covered = sum(bool(target & chosen) for target in required)
    publishers = {sources.get(s, {}).get("publisher") for s, _ in keys} - {None, ""}
    by_source = {}
    for s, n in keys:
        by_source.setdefault(s, []).append(n)
    scope = set(case["scope"]) if "scope" in case else None
    editions = set(case["allowed_editions"]) if "allowed_editions" in case else None
    result = {
        "slides": keys, "count": len(keys), "requested": case["limit"],
        "target_groups": len(required), "covered_target_groups": covered,
        "routine_pages": sorted(chosen & front), "publishers": sorted(publishers),
        "source_order_inversions": sum(a>b for seq in by_source.values() for i,a in enumerate(seq) for b in seq[i+1:]),
        "scope_violations": [k for k in keys if scope is not None and k[0] not in scope],
        "version_violations": [k for k in keys if editions is not None and k[0] not in editions],
    }
    result["covers_all_targets"] = covered == len(required) if required else not keys
    result["meets_publisher_target"] = len(publishers) >= case.get("min_publishers",0)
    return result


def raw_rank(index, brief, limit, scope=None):
    allowed = None if scope is None else {r["page_id"] for r in index.locations() if r["source_id"] in scope}
    return index.search(brief, kind="pptx", limit=limit, eligible_page_ids=allowed)["results"]


def structural_checks():
    """Synthetic sequence checks cover section structure absent in the public 100-page sample."""
    def item(number, title, text, section):
        return {"source_id":"survey","source_sha256":"a"*64,"page_number":number,
                "page_id":f"p{number}","kind":"pptx","title":title,"section_id":section,
                "objects":[{"object_id":f"p{number}:o1","kind":"text","text":text}]}
    intro = item(3, "Survey denominator", "Twelve councils submitted data.", "results")
    continued = item(4, "Coverage (continued)", "Coverage achieved by eight councils.", "results")
    duplicate = item(5, "Coverage", "The council coverage bulletin records submissions across twelve districts.", "results")
    repeat = item(6, "Coverage update", duplicate["objects"][0]["text"]+" See appendix.", "results")
    bundles = [
        ("required_predecessor","coverage",[intro,continued], [3,4]),
        ("missing_predecessor","coverage",[continued], []),
        ("wrong_section","coverage",[{**intro,"section_id":"other"},continued], []),
        ("repeated_finding","council coverage bulletin",[duplicate,repeat], [5]),
    ]
    output = {}
    for name, query, records, expected in bundles:
        index = EvidenceIndex(records)
        baseline = raw_rank(index, query, 2)
        selected = curate_slides(index, query, limit=2)["slides"]
        row = {"expected": expected}
        for method, data in (("raw_rank",baseline),("curation",selected)):
            order = [r["page_number"] for r in data]
            success = (len(order)==1 and order[0] in (5,6)) if name=="repeated_finding" else order==expected
            row[method] = {"pages":order,"pass":success}
        output[name] = row
    return output


def run(pages, sources, suite):
    index = EvidenceIndex(pages)
    front = pageset(suite["excluded_front_back"])
    out = []
    available = {(p["source_id"],p["page_number"]) for p in pages}
    for case in suite["cases"]:
        targets = [pageset(group) for group in case["targets"]]
        if any(not group & available for group in targets):
            raise ValueError("No eligible page for a frozen target group")
        row = {"id":case["id"],"out_of_pilot_alternatives":sorted(set().union(*targets)-available)}
        for name in ("raw_rank","curation"):
            start = time.perf_counter()
            if name=="raw_rank":
                data = raw_rank(index, case["brief"], case["limit"], case.get("scope"))
            else:
                plan = curate_slides(index, case["brief"], limit=case["limit"], source_ids=case.get("scope"),
                                     purpose=case.get("purpose",""),audience=case.get("audience",""),sources=sources)
                data = plan["slides"]
                row["warnings"] = plan["warnings"]
            elapsed = (time.perf_counter()-start)*1000
            row[name] = measure(data,case,front,sources)
            row[name]["plan_ms"] = round(elapsed,3)
        out.append(row)
    summary = {}
    for name in ("raw_rank","curation"):
        m = [r[name] for r in out]
        positives = [r for r in m if r["target_groups"]]
        summary[name] = {
            "covered_groups":sum(r["covered_target_groups"] for r in positives),
            "target_groups":sum(r["target_groups"] for r in positives),
            "answerable_briefs_with_all_groups":sum(r["covers_all_targets"] for r in positives),
            "answerable_briefs":len(positives),
            "routine_pages":sum(len(r["routine_pages"]) for r in m),
            "source_order_inversions":sum(r["source_order_inversions"] for r in m),
            "version_violations":sum(len(r["version_violations"]) for r in m),
            "scope_violations":sum(len(r["scope_violations"]) for r in m),
            "planned_ms_median":round(statistics.median(r["plan_ms"] for r in m),3),
        }
    return {"summary":summary,"cases":out,"synthetic_structure":structural_checks()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--index",required=True,type=Path)
    parser.add_argument("--catalogue",default=ROOT/"examples/public_corpus/amr/catalog.csv",type=Path)
    parser.add_argument("--out",required=True,type=Path)
    args = parser.parse_args()
    raw = args.index.read_bytes()
    path = ROOT/"examples/evidence_pilot/curation-cases.json"
    content = path.read_text(encoding="utf-8")
    case_digest = hashlib.sha256(content.encode()).hexdigest()
    if case_digest != "fd72fd56e259f53befbbb538ffa9ce9255199d392c523a463268105de636c88c":
        raise ValueError("Frozen curation cases changed")
    if args.catalogue.suffix.lower()==".csv":
        with args.catalogue.open(encoding="utf-8-sig",newline="") as stream:
            records=list(csv.DictReader(stream))
    else:
        records=json.loads(args.catalogue.read_bytes())
    sources = {r.get("source_id") or r["id"]:r for r in records}
    pages = json.loads(raw)["pages"]
    if any(sources.get(p["source_id"],{}).get("sha256") != p["source_sha256"] for p in pages):
        raise ValueError("Trusted catalogue and indexed source edition disagree")
    result = run(pages,sources,json.loads(content))
    result.update(index_sha256=hashlib.sha256(raw).hexdigest(),cases_sha256_lf=case_digest,
                  source_editions=len({(p["source_id"],p["source_sha256"]) for p in pages}),pages=len(pages))
    args.out.write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")


if __name__=="__main__":
    main()
