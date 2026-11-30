"""Prepare a small real publisher release for a disposable container load test."""
import argparse
import csv
import gzip
import json
from pathlib import Path
import shutil

from presentation_search.evidence_disk import build_search_db
from scripts.build_corpus_release import prepare
from scripts.build_reuse_coverage import build
from scripts.fetch_public_corpus import fetch_catalog, read_catalog

CATALOG = Path("examples/public_corpus/amr/catalog.csv")
SOURCE = "vmd-uk-varss-2022"


def main(root, coverage_path=None):
    root.mkdir(exist_ok=True, parents=True)
    corpus = root / "corpus"
    release = root / "release"
    frozen = json.loads(gzip.decompress(coverage_path.read_bytes())) if coverage_path else None
    ids = {sid for sid, doc in frozen["sources"].items() if doc["byteVerified"]} if frozen else {SOURCE}
    selection = {row["id"]: row for row in read_catalog(CATALOG) if row["id"] in ids}
    if frozen and any(row["sha256"] != frozen["sources"][sid]["sourceSha256"] for sid, row in selection.items()):
        raise RuntimeError("The audit does not match the publisher catalogue")
    result = fetch_catalog(CATALOG, corpus, selection=selection, workers=6)
    print("Publisher verification:", result["verified"], "of", len(ids), "editions;",
          result["slides"], "slides;", [f["id"] for f in result["failed"]], flush=True)
    if not (corpus / "presentations" / (SOURCE + ".pptx")).is_file():
        raise RuntimeError("The pinned UK-VARSS 2022 publisher file was unavailable.")
    index = root / "normalized"
    prepare(corpus, index)
    release.mkdir(exist_ok=True)
    manifest = index / "index.json"
    verified = corpus / "verified.csv"
    with verified.open(encoding="utf-8-sig", newline="") as stream:
        metadata = {row["id"]: row for row in csv.DictReader(stream)}
    build_search_db(manifest, release / "search.sqlite", sources=metadata)
    coverage = frozen or build(CATALOG, verified, corpus / "report.json", manifest, corpus / "presentations")
    (release / "coverage.json").write_text(json.dumps(coverage), encoding="utf-8")
    shutil.copyfile(verified, release / verified.name)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("directory", type=Path)
    cli.add_argument("--release-coverage", type=Path, help="Rehearse all verified editions in a frozen coverage snapshot")
    args = cli.parse_args()
    main(args.directory, args.release_coverage)
