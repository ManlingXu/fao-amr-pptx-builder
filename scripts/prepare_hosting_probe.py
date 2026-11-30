"""Prepare a small real publisher release for a disposable container load test."""
import argparse
import csv
import json
from pathlib import Path
import shutil

from presentation_search.evidence_disk import build_search_db
from scripts.build_corpus_release import prepare
from scripts.build_reuse_coverage import build
from scripts.fetch_public_corpus import fetch_catalog, read_catalog

CATALOG = Path("examples/public_corpus/amr/catalog.csv")
SOURCE = "vmd-uk-varss-2022"


def main(root):
    root.mkdir(exist_ok=True, parents=True)
    corpus = root / "corpus"
    release = root / "release"
    selection = {row["id"]: row for row in read_catalog(CATALOG) if row["id"] == SOURCE}
    result = fetch_catalog(CATALOG, corpus, selection=selection)
    if result["verified"] != 1:
        raise RuntimeError("The pinned UK-VARSS 2022 publisher file was unavailable.")
    index = root / "normalized"
    prepare(corpus, index)
    release.mkdir(exist_ok=True)
    manifest = index / "index.json"
    verified = corpus / "verified.csv"
    with verified.open(encoding="utf-8-sig", newline="") as stream:
        metadata = {row["id"]: row for row in csv.DictReader(stream)}
    build_search_db(manifest, release / "search.sqlite", **{"sources": metadata})
    coverage = build(CATALOG, verified, corpus / "report.json", manifest, corpus / "presentations")
    (release / "coverage.json").write_text(json.dumps(coverage), encoding="utf-8")
    shutil.copyfile(verified, release / verified.name)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("directory", type=Path)
    main(cli.parse_args().directory)
