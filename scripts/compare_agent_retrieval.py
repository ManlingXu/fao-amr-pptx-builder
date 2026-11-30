"""Offline full-corpus routing experiments on the existing public curation development labels."""
import argparse
from collections import Counter
from contextlib import nullcontext
import csv
import hashlib
import json
from pathlib import Path
import re
import statistics
import time
from unittest.mock import patch

from presentation_search.evidence_disk import open_evidence_index
from presentation_search.knowledge_cards import load_pilot
from presentation_search.slide_curation import curate_slides
from scripts.compare_leadership_curation import RoutingExperiment, baseline


ROOT = Path(__file__).resolve().parents[1]
LABELS = ROOT / "examples" / "corpus_release" / "curation-briefs.json"


def subqueries(query):
    """Split coordinated clauses using only the actual query; keep a short shared subject."""
    parts = [s.strip() for s in re.split(r"\s*(?:,|\band\b)\s*", query, flags=re.I) if s.strip()]
    if len(parts) < 2:
        return []
    anchor = " ".join(parts[0].split()[:3])
    return list(dict.fromkeys([parts[0], *(f"{anchor} {p}" for p in parts[1:])]))[:3]


class Experiment(RoutingExperiment):
    def __init__(self, index, mode, topic):
        super().__init__(index, mode)
        # Preserve current optional deck corroboration in every arm.
        self.search_decks = index.search_decks
        self.topic = topic
        self.page_searches = 0

    def search(self, query, **args):
        self.page_searches += 1
        result = super().search(query, **args)
        if self.mode != "clauses-rrf" or query != self.topic:
            return result
        clauses = subqueries(query)
        if not clauses:
            return result
        ranks = [result["results"]]
        for clause in clauses:
            self.page_searches += 1
            ranks.append(self.index.search(clause, **args)["results"])
        scores, hits = Counter(), {}
        for ranking in ranks:
            for rank, hit in enumerate(ranking, 1):
                pid = hit["page_id"]
                scores[pid] += 1 / (60 + rank)
                hits.setdefault(pid, hit)
        if scores:
            ordered = sorted(scores, key=lambda pid: (-scores[pid], pid))
            peak = max((hit["score"] for hit in ranks[0]), default=1.0)
            result["results"] = [{**hits[pid], "score": peak * scores[pid] / scores[ordered[0]]}
                                 for pid in ordered[:args["limit"]]]
        return result


def run_case(method, mode, index, case, labels, catalogue):
    engine = Experiment(index, mode, case["topic"])
    scope = [labels["sources"][name] for name in case["scope"]]
    start = time.perf_counter()
    context = patch("presentation_search.slide_curation._similarity", return_value=0.0) if mode == "no-dedup" else nullcontext()
    with context:
        slides = method(engine, case["topic"], audience=case["audience"], limit=case["limit"],
                        source_ids=scope or None, sources=catalogue)["slides"]
    elapsed = round(1000 * (time.perf_counter() - start), 1)
    aliases = {sid: name for name, sid in labels["sources"].items()}
    pages = [f"{aliases.get(s['source_id'], s['source_id'])}:{s['page_number']}" for s in slides]
    groups = case["groups"]
    return {"id": case["id"], "pages": pages, "groups": [g for g, ids in groups.items() if set(ids) & set(pages)],
            "relevant": len(set(pages).intersection(p for ids in groups.values() for p in ids)),
            "required": len(groups), "scopeViolations": sum(bool(scope) and s["source_id"] not in scope for s in slides),
            "pageSearches": engine.page_searches, "ms": elapsed}


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def benchmark(index_path, catalogue_path):
    labels = json.loads(LABELS.read_bytes())
    with catalogue_path.open(encoding="utf-8-sig", newline="") as stream:
        catalogue = {r["id"]: r for r in csv.DictReader(stream)}
    index = open_evidence_index(index_path)
    locations = list(index.locations())
    if any(catalogue[p["source_id"]]["sha256"] != p["source_sha256"] for p in locations):
        raise ValueError("Catalogue contains an edition mismatch.")
    frozen, revision = baseline("9157558")
    methods = {"frozen": frozen, **dict.fromkeys(("current", "deck-first", "neighbors", "clauses-rrf", "no-dedup"), curate_slides)}
    report = {"scope": "public full planning corpus", "pages": len(locations), "sources": len({p["source_id"] for p in locations}),
              "indexSha256": digest(index_path), "catalogueSha256": digest(catalogue_path),
              "normalizedLabelSha256": hashlib.sha256(LABELS.read_bytes().replace(b"\r\n", b"\n")).hexdigest(),
              "baselineCommit": revision, "cases": len(labels["cases"]), "modelsCalled": 0, "methods": {}}
    for mode, method in methods.items():
        rows = [run_case(method, mode, index, case, labels, catalogue) for case in labels["cases"]]
        report["methods"][mode] = {
            "groups": sum(len(r["groups"]) for r in rows), "possible": sum(r["required"] for r in rows),
            "fullyCovered": sum(bool(r["required"]) and len(r["groups"]) == r["required"] for r in rows),
            "labelledSelected": sum(r["relevant"] for r in rows), "selected": sum(len(r["pages"]) for r in rows),
            "unsupportedSelected": sum(len(r["pages"]) for r in rows if not r["required"]),
            "scopeViolations": sum(r["scopeViolations"] for r in rows),
            "pageSearches": sum(r["pageSearches"] for r in rows), "medianMs": statistics.median(r["ms"] for r in rows),
            "cases": rows}
    # Count the opportunity for a supplemental pilot card to reach a *labelled* group.
    # This is an upper bound on this development set, not an image-retrieval score.
    aliases = {sid: name for name, sid in labels["sources"].items()}
    pilot = {f"{aliases.get(s['sourceId'], s['sourceId'])}:{s['originalSlide']}" for s in load_pilot()}
    pilot_groups = {c["id"]: {g: sorted(set(ids) & pilot) for g, ids in c["groups"].items() if set(ids) & pilot}
                    for c in labels["cases"]}
    report["pilotOverlap"] = {name: groups for name, groups in pilot_groups.items() if groups}
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--index", required=True, type=Path)
    parser.add_argument("--catalogue", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    report = benchmark(args.index, args.catalogue)
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    for name, row in report["methods"].items():
        print(name, row["groups"], row["possible"], row["labelledSelected"], row["selected"], row["unsupportedSelected"])
