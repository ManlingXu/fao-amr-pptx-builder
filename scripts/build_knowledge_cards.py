"""Prepare original-page rasters, extract public objective cards, or import a reviewed pilot bundle."""
import argparse
from collections import Counter, defaultdict
from contextlib import nullcontext
import csv
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from zipfile import ZipFile

from presentation_search.assembly import _Source
from presentation_search.evidence_ingest import extract_pages
from presentation_search.knowledge_cards import (CARD_VERSION, PILOT_DIR, PILOT_MODEL, KnowledgeCardStore,
                                                 annotate_pilot, file_stem, json_bytes, load_pilot, sha256)
from presentation_search.native_preview import tiff_preview_source
from presentation_search.original_cache import OriginalCache
from presentation_search.reuse_eligibility import assess_rights, native_page_rights_flags
from scripts.render_impress_preview import convert_to_pdf, render_page


CATALOG = PILOT_DIR.parent / "public_corpus" / "amr" / "catalog.csv"


def _file_sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _render(original, numbers, working):
    module = os.getenv("PPT_STUDIO_PREVIEW_ARTIFACT_MODULE")
    if module:
        module = Path(module).resolve(strict=True)
        node = os.getenv("PPT_STUDIO_PREVIEW_NODE") or shutil.which("node")
        script = Path(__file__).with_name("render_knowledge_pages.mjs")
        source = tiff_preview_source(original, working / "raster-appearance.pptx")
        subprocess.run([node, str(script), str(module), str(source.resolve()), str(working), *map(str, numbers)],
                       check=True, timeout=180, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
        return {"name": "artifact-tool", "moduleSha256": _file_sha(module), "driverSha256": _file_sha(script),
                "nodeVersion": subprocess.check_output([node, "--version"], text=True).strip()}
    pdf = working / "original.pdf"
    convert_to_pdf(original, pdf)
    for number in numbers:
        render_page(pdf, number, working / f"{number}.png")
    return {"name": "LibreOffice Impress / Poppler",
            "impressVersion": subprocess.check_output(["soffice", "--version"], text=True).strip(),
            "popplerVersion": subprocess.check_output(["pdftoppm", "-v"], text=True,
                                                      stderr=subprocess.STDOUT).splitlines()[0]}


def _objective(spec, page, rights):
    field = spec["field"]
    obj = page["objects"][field["object"] - 1]
    excerpt = field["excerpt"]
    if excerpt not in " ".join(obj["text"].split()):
        raise ValueError(f"Unmatched source field on {spec['sourceId']} page {spec['originalSlide']}.")
    # Keep chart axes, formats, units, series, raw cached values and the actual table cells.
    # Media parts retain the hash and media type recorded by the original extractor.
    keys = ("object_id", "kind", "text", "chart", "table", "asset_sha256", "asset_hash_scope", "asset_mime_type")
    objects = [{k: ob[k] for k in keys if k in ob} for ob in page["objects"]]
    return {"schemaVersion": CARD_VERSION, "origin": "verified-original-extraction",
            "locator": {k: spec[k] for k in ("sourceId", "sha256", "originalSlide")},
            **{k: spec[k] for k in ("subject", "purpose", "audience")}, "rights": rights,
            "modalities": dict(Counter(ob["kind"] for ob in objects)), "objects": objects,
            "checkedFields": [{"id": "f1", "objectId": obj["object_id"], "kind": obj["kind"],
                               "excerpt": excerpt, "basis": "literal-in-pinned-source-object"}]}


def build(originals, output, *, original_cache=None):
    """Write bundle for independent review. This operation never approves new input pins."""
    with CATALOG.open(encoding="utf-8-sig", newline="") as stream:
        catalog = {row["id"]: row for row in csv.DictReader(stream)}
    grouped = defaultdict(list)
    for spec in load_pilot():
        grouped[spec["sourceId"]].append(spec)
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    pins = {}
    for source_id, specs in grouped.items():
        row = catalog[source_id]
        if any(s["sha256"] != row["sha256"] for s in specs):
            raise ValueError("Pinned public catalogue and pilot edition disagree.")
        page_numbers = [s["originalSlide"] for s in specs]
        original = (original_cache.open(source_id, row["sha256"]) if original_cache is not None
                    else nullcontext(Path(originals) / (source_id + ".pptx")))
        with original as path, tempfile.TemporaryDirectory(dir=output) as temp:
            pages = extract_pages(path, source_id, expected_sha256=row["sha256"], page_numbers=page_numbers)
            objectives = {}
            with ZipFile(path) as archive:
                slide_source, memo = _Source(archive), {}
                for spec in specs:
                    number = spec["originalSlide"]
                    page = next(p for p in pages if p["page_number"] == number)
                    page["rights_flags"] = native_page_rights_flags(slide_source, number, memo, catalog_row=row)
                    rights = assess_rights(row, original_page=number, page_record=page)
                    if not rights["permitted"] or rights["rightsStatus"] not in {"cc-by-4.0", "ogl-v3"}:
                        raise ValueError("A selected original page lacks a public whole-slide permission.")
                    objectives[number] = _objective(spec, page, rights)
            working = Path(temp)
            renderer = _render(path, page_numbers, working)
            for spec in specs:
                number, stem = spec["originalSlide"], file_stem(spec)
                image = working / f"{number}.png"
                body = json_bytes(objectives[number])
                pins[stem] = {"objectiveSha256": sha256(body), "imageSha256": _file_sha(image), "renderer": renderer}
                (output / (stem + ".json")).write_bytes(body)
                image.replace(output / (stem + ".png"))
    (output / "pins.json").write_bytes(json.dumps(pins, sort_keys=True, indent=2).encode() + b"\n")
    return {"pages": len(pins), "sources": len(grouped), "modelCalls": 0}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    prepare = commands.add_parser("prepare")
    sources = prepare.add_mutually_exclusive_group(required=True)
    sources.add_argument("--originals", type=Path)
    sources.add_argument("--original-cache", type=Path, help="Allow hash-pinned publisher downloads on cache miss.")
    prepare.add_argument("--output", type=Path, required=True)
    ingest = commands.add_parser("import-offline")
    ingest.add_argument("--bundle", type=Path, required=True)
    ingest.add_argument("--store", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "prepare":
        cache = OriginalCache(CATALOG, args.original_cache, 256_000_000) if args.original_cache else None
        outcome = build(args.originals, args.output, original_cache=cache)
    else:
        outcome = annotate_pilot(args.bundle, KnowledgeCardStore(args.store), PILOT_MODEL)
    print(json.dumps(outcome))


if __name__ == "__main__":
    main()
