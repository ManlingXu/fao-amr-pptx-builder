"""Publish the obtainable corpus as a versioned local release, accounting for per-page failures."""
import argparse
import csv
from dataclasses import replace
import hashlib
import json
import os
from pathlib import Path
import tempfile

from scripts.build_evidence_index import build_index, public_inputs, EXTRACTION_REVISION


def prepare(corpus, destination):
    inputs = public_inputs(corpus / "verified.csv", corpus / "presentations")
    with (corpus / "verified.csv").open(encoding="utf-8-sig", newline="") as stream:
        counts = {r["id"]: int(r["slide_count"]) for r in csv.DictReader(stream)}
    destination.mkdir(parents=True, exist_ok=True)
    cache = destination / "shards.sqlite"
    report = {"extraction_revision": EXTRACTION_REVISION, "documents": {}, "indexed_pages": 0}
    with tempfile.TemporaryDirectory(dir=destination) as temp:
        root = Path(temp)
        part, target = root / "part.json", root / "index.json"
        with target.open("w", encoding="utf-8", newline="\n") as output:
            output.write('{"schema_version":1,"pages":[')
            for source in inputs:
                count = counts[source.source_id]
                info = {"expected": count, "indexed": 0, "failures": []}
                report["documents"][source.source_id] = info

                def append(unit):
                    result = build_index([unit], part, cache)
                    if not result["published"]:
                        raise ValueError("Incomplete source snapshot")
                    records = json.loads(part.read_bytes())["pages"]
                    expected = list(unit.pages or range(1, count + 1))
                    if [r["page_number"] for r in records] != expected:
                        raise ValueError("Page count differs from verification receipt")
                    for page in records:
                        if report["indexed_pages"]:
                            output.write(",")
                        json.dump(page, output, ensure_ascii=False, separators=(",", ":"))
                        report["indexed_pages"] += 1
                        info["indexed"] += 1

                try:
                    append(source)
                except (ValueError, OSError, KeyError, RuntimeError) as exc:
                    # A chart or relation on one page need not hide the rest of a
                    # verified presentation. Preserve original page ordinals.
                    info["whole_file_error"] = type(exc).__name__ + ": " + str(exc)
                    for n in range(1, count + 1):
                        try:
                            append(replace(source, pages=(n,)))
                        except (ValueError, OSError, KeyError, RuntimeError) as error:
                            info["failures"].append({"page": n, "reason": type(error).__name__ + ": " + str(error)})
            output.write("]}\n")
        with target.open("rb") as stream:
            report["index_sha256"] = hashlib.file_digest(stream, "sha256").hexdigest()
        summary = root / "ingestion.json"
        summary.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(target, destination / target.name)
        os.replace(summary, destination / summary.name)
    return report


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--corpus", required=True, type=Path)
    cli.add_argument("--out", required=True, type=Path)
    args = cli.parse_args()
    result = prepare(args.corpus, args.out)
    print(len(result["documents"]), "verified sources,", result["indexed_pages"], "indexed pages")
