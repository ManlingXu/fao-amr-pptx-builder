"""Offline comparison against the frozen, original-page retrieval holdout. Requires NumPy."""
from __future__ import annotations

import argparse
import csv
import gc
import hashlib
import json
import os
import platform
import re
import sys
import time
import tracemalloc
from collections import Counter
from pathlib import Path
from statistics import mean

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if __package__ in (None, ""):
    sys.path.insert(0, str(ROOT))
from presentation_search.evidence_search import EvidenceIndex, STRATEGY, _aliases, _CJK_START, _fold, _RUN, _STOP
from scripts.evaluate_evidence_pilot import benchmark

FROZEN = "a1c00c130cd31d4c23b2e94f64e1713b7e6b3ad59c86a4d5764fc311645575af"
PILOT = ROOT / "examples/evidence_pilot"
METHODS = (STRATEGY, "tfidf", "lsa24", "rrf60", "split_rrf60")
CANDIDATES = 50


def read_holdout(path):
    rows = json.loads(path.read_text(encoding="utf-8"))
    canonical = json.dumps(rows, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    if hashlib.sha256(canonical).hexdigest() != FROZEN:
        raise ValueError("Frozen holdout changed")
    return rows


def key(page):
    return page["source_id"], page["page_number"]


def check_labels(holdout, pages):
    by_key = {key(p): p for p in pages}
    if len(by_key) != len(pages):
        raise ValueError("Pilot requires one edition per source and page")
    checked = 0
    for row in holdout["cases"]:
        for target in row["targets"]:
            objects = by_key.get(key(target), {}).get("objects", [])
            if not any(_fold(target["witness"]) in _fold(o["text"]) for o in objects):
                raise ValueError(f"Missing original-page witness for {row['id']}")
            checked += 1
    return checked


def tokens(text):
    folded = _fold(text)
    result = []
    for word in _RUN.findall(folded):
        if _CJK_START.match(word) and len(word) > 1:
            result.extend(word[n:n+2] for n in range(len(word)-1))
        elif word not in _STOP:
            result.append(word)
    result.extend("@" + label for label, _ in _aliases(folded))
    return result


def unit_rows(matrix):
    norm = np.linalg.norm(matrix, axis=1, keepdims=True)
    return matrix / np.where(norm > 0, norm, 1)


class CorpusVectors:
    """Local log-TF/smoothed-IDF page vectors or their rank-24 SVD projection."""
    def __init__(self, pages, latent):
        self.keys = [key(p) for p in pages]
        bags = []
        frequency = Counter()
        for page in pages:
            values = [page.get(k) or "" for k in ("source_id", "title", "section_title", "language", "kind")]
            for obj in page["objects"]:
                values.extend((obj["kind"], obj["text"]))
            bag = Counter(tokens(" ".join(values)))
            bags.append(bag)
            frequency.update(bag.keys())
        self.vocabulary = {term: i for i, term in enumerate(sorted(frequency))}
        self.idf = np.array([1 + np.log((1 + len(pages)) / (1 + frequency[t])) for t in self.vocabulary])
        x = unit_rows(np.stack([self.vector(bag) for bag in bags]))
        self.basis = None
        if latent:
            # For this small catalogue X X^T is much smaller than the term covariance matrix.
            eigenvalues, u = np.linalg.eigh(x @ x.T)
            take = np.flatnonzero(eigenvalues > 1e-9)[-24:][::-1]
            self.basis = (u[:, take].T @ x) / np.sqrt(eigenvalues[take, None])
            x = unit_rows(x @ self.basis.T)
        self.documents = x

    def vector(self, bag):
        vector = np.zeros(len(self.idf))
        for term, count in bag.items():
            i = self.vocabulary.get(term)
            if i is not None:
                vector[i] = (1 + np.log(count)) * self.idf[i]
        return vector

    def search(self, query, limit=CANDIDATES):
        q = self.vector(Counter(tokens(query)))
        if self.basis is not None:
            q = self.basis @ q
        norm = np.linalg.norm(q)
        if norm <= 1e-10:
            return []
        scores = self.documents @ (q / norm)
        ranked = sorted(((-float(s), k) for s, k in zip(scores, self.keys) if s > 1e-10))
        return [k for _, k in ranked[:limit]]


def fuse(rankings):
    totals = Counter()
    for ranks in rankings:
        for position, target in enumerate(dict.fromkeys(ranks), 1):
            totals[target] += 1 / (60 + position)
    return sorted(totals, key=lambda k: (-totals[k], k))[:CANDIDATES]


def split_query(query):
    clauses = re.split(r"\s+(?:and|et|y)\s+|以及|并且", query, maxsplit=1, flags=re.I)
    return clauses if len(clauses) == 2 and all(len(tokens(s)) >= 2 for s in clauses) else []


class Run:
    def __init__(self, pages, method):
        self.method = method
        self.lexical = EvidenceIndex(pages) if method in (STRATEGY, "rrf60", "split_rrf60") else None
        self.vector = CorpusVectors(pages, latent=method != "tfidf") if method != STRATEGY else None

    def rank(self, query, limit):
        lexical = [key(h) for h in self.lexical.search(query, limit=limit)["results"]] if self.lexical else []
        vector = self.vector.search(query, limit) if self.vector else []
        if self.lexical and self.vector:
            return fuse([lexical, vector])
        return lexical or vector

    def search(self, query):
        if self.method == "split_rrf60":
            clauses = split_query(query)
            if clauses:
                return fuse([self.rank(q, CANDIDATES) for q in [query, *clauses]])[:5]
        limit = CANDIDATES if self.method == "rrf60" or self.method == "split_rrf60" else 5
        return self.rank(query, limit)[:5]


def metrics(gold, hits):
    if not gold:
        return {"empty": int(not hits)}
    ranks = [i for i, h in enumerate(hits[:5], 1) if h in gold]
    return {"hit_at_1": int(1 in ranks), "hit_at_5": int(bool(ranks)), "recall_at_5": len(ranks) / len(gold),
            "mrr_at_5": 1 / ranks[0] if ranks else 0, "all_at_5": int(len(ranks) == len(gold))}


def aggregate(rows):
    return {metric: round(mean(r[metric] for r in rows if metric in r), 4)
            for metric in sorted({k for r in rows for k in r})}


def compare(pages, cases, repeats):
    outputs = {}
    for name in METHODS:
        start = time.perf_counter()
        model = Run(pages, name)
        build_ms = (time.perf_counter() - start) * 1000
        scored = []
        for row in cases:
            hits = model.search(row["query"])
            gold = set(map(key, row["targets"]))
            scored.append({"id": row["id"], "top5": hits, "metrics": metrics(gold, hits)})
        latencies = []
        cpu_start = time.process_time()
        for repeat in range(repeats):
            for i in range(len(cases)):
                case = cases[(i + repeat) % len(cases)]
                start = time.perf_counter()
                model.search(case["query"])
                latencies.append((time.perf_counter() - start) * 1000)
        cpu_ms = (time.process_time() - cpu_start) * 1000 / len(latencies)
        del model
        gc.collect()
        tracemalloc.start()
        memory_model = Run(pages, name)
        held, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        del memory_model
        output = {"macro": aggregate([r["metrics"] for r in scored]),
                  "multi_target": aggregate([r["metrics"] for r, c in zip(scored, cases) if len(c["targets"]) > 1]),
                  "build_ms": round(build_ms, 2), "traced_index_bytes": held, "traced_build_peak_bytes": peak,
                  "warm_query_ms_p50": round(float(np.percentile(latencies, 50)), 3),
                  "warm_query_ms_p95": round(float(np.percentile(latencies, 95)), 3),
                  "warm_query_process_cpu_ms_mean": round(cpu_ms, 3), "cases": scored}
        outputs[name] = output
    return outputs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--index", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--repeats", type=int, default=5)
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error("--repeats must be positive")
    raw = args.index.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    pages = json.loads(raw)["pages"]
    rows = read_holdout(PILOT / "holdout-v1.json")
    checked = check_labels(rows, pages)
    previous = json.loads((PILOT / "benchmark.json").read_text(encoding="utf-8"))
    if previous["index_sha256"] != digest:
        parser.error("This frozen comparison requires the same index edition as the original-file audit")
    questions = ROOT / "docs/studio/evaluation-questions.csv"
    with questions.open(encoding="utf-8-sig", newline="") as stream:
        development = list(csv.DictReader(stream))
    if {r["query"].casefold() for r in rows["cases"]} & {r["prompt"].casefold() for r in development}:
        raise ValueError("An exact holdout prompt already occurs in the earlier suite")
    old_targets = {(source, n) for r in development for source, numbers in
                   json.loads(r["accepted_source_pages"]).items() for n in numbers}
    targets = {key(t) for r in rows["cases"] for t in r["targets"]}
    digests = {}
    for filename in ("presentation_search/evidence_search.py", "presentation_search/brief_index.py",
                     "scripts/compare_evidence_retrieval.py", "scripts/evaluate_evidence_pilot.py"):
        content = (ROOT / filename).read_text(encoding="utf-8").encode()
        digests[filename] = hashlib.sha256(content).hexdigest()
    base = benchmark(pages, development)
    result = {"index_sha256": digest, "holdout_sha256_canonical": FROZEN,
              "pages": len(pages), "sources": len({p["source_id"] for p in pages}),
              "cases": len(rows["cases"]), "source_object_witnesses": checked, "code_sha256_lf": digests,
              "distinct_known_target_pages": len(targets), "known_pages_shared_with_earlier_suite": len(targets & old_targets),
              "prior_independent_original_comparison": previous["originals"]["totals"],
              "prior_suite_before": previous["retrieval"]["overall"][STRATEGY],
              "prior_suite_after": base["overall"][STRATEGY],
              "runtime": {"python": platform.python_version(), "numpy": np.__version__, "os": platform.system(),
                          "architecture": platform.machine(), "warm_repeats": args.repeats,
                          "blas_thread_env": {n: os.environ.get(n) for n in
                                              ("OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "OMP_NUM_THREADS")}},
              "methods": compare(pages, rows["cases"], args.repeats)}
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
