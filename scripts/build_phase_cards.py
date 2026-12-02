"""Prepare the bounded public slide card set from hash-verified local originals."""
import argparse
from collections import defaultdict
import csv
import json
from pathlib import Path
import shutil
import tempfile
from zipfile import ZipFile

from PIL import Image

from presentation_search.assembly import _Source
from presentation_search.evidence_ingest import extract_pages
from presentation_search.knowledge_cards import (
    PILOT_DIR, _approved_bundle, _pins, file_stem, json_bytes, load_pilot, sha256,
)
from presentation_search.reuse_eligibility import assess_rights, native_page_rights_flags
from scripts.build_knowledge_cards import CATALOG, _objective, _render
from scripts.phase_card_selection import PAGES


def compact_card(original, image, renderer, *, prior, inspection):
    locator = original["locator"]
    rights = original["rights"]
    publication = rights["attribution"]
    with Image.open(image) as raster:
        raster.verify()
    with Image.open(image) as raster:
        width, height = raster.size
    notes, figures, native = [], [], []
    for obj in original["objects"]:
        kind, ident = obj["kind"], obj["object_id"]
        if kind == "notes":
            notes.append({"objectId": ident, "sha256": sha256(obj["text"].encode()), "characters": len(obj["text"])})
        elif kind == "image":
            figures.append({"objectId": ident, "sha256": obj.get("asset_sha256"), "mediaType": obj.get("asset_mime_type")})
        elif kind in {"chart", "table"}:
            native.append({"objectId": ident, "kind": kind, "structure": obj[kind]})
    return {
        "locator": locator, "id": f"{locator['sourceId']}@{locator['sha256']}:p{locator['originalSlide']}",
        "subject": original["subject"], "audience": original["audience"], "purpose": original["purpose"],
        "checkedFields": original["checkedFields"], "modalities": original["modalities"],
        "publication": {**publication, "license": rights["rightsStatus"], "licenseUrl": rights["licenseUrl"]},
        "sourceObjects": {"notes": notes, "figures": figures, "nativeData": native},
        "sourceTextCharacters": sum(len(o["text"]) for o in original["objects"] if o["kind"] == "text"),
        "objectiveSha256": sha256(json_bytes(original)), "imageSha256": sha256(image.read_bytes()),
        "imageDimensions": [width, height], "renderer": renderer,
        "previouslyDispatched": prior, "renderInspection": inspection,
    }


def build(originals, output, inspections=None):
    with CATALOG.open(encoding="utf-8-sig", newline="") as stream:
        catalog = {row["id"]: row for row in csv.DictReader(stream)}
    specs = load_pilot()
    previous = {file_stem(s) for s in specs}
    for source_id, (audience, pages) in PAGES.items():
        for number, subject, purpose, ordinal, excerpt in pages:
            specs.append({"sourceId": source_id, "sha256": catalog[source_id]["sha256"], "originalSlide": number,
                          "subject": subject, "purpose": purpose, "audience": audience,
                          "field": {"object": ordinal, "excerpt": excerpt}})
    grouped = defaultdict(list)
    for spec in specs:
        grouped[spec["sourceId"]].append(spec)
    if len(specs) != 50 or len({file_stem(s) for s in specs}) != len(specs):
        raise ValueError("Invalid study selection.")
    output.mkdir(parents=True, exist_ok=True)
    records = []
    for source_id, group in grouped.items():
        row = catalog[source_id]
        path = originals / (source_id + ".pptx")
        source_pages = {s["originalSlide"]: s for s in group}
        pages = extract_pages(path, source_id, expected_sha256=row["sha256"], page_numbers=list(source_pages))
        # Verify source bytes, excerpts and slide-specific permissions before linking any raster.
        with ZipFile(path) as archive, tempfile.TemporaryDirectory(dir=output) as temp:
            source, memo, working = _Source(archive), {}, Path(temp)
            to_render = [s["originalSlide"] for s in group if file_stem(s) not in previous]
            renderer = _render(path, to_render, working) if to_render else None
            for page in pages:
                number = page["page_number"]
                spec = source_pages[number]
                stem = file_stem(spec)
                page["rights_flags"] = native_page_rights_flags(source, number, memo, catalog_row=row)
                rights = assess_rights(row, original_page=number, page_record=page)
                if (spec["sha256"] != row["sha256"] or not rights["permitted"]
                        or rights["intendedUse"] != "public" or rights["rightsStatus"] not in {"cc-by-4.0", "ogl-v3"}):
                    raise ValueError(f"No public whole-slide permission for {source_id} p{number}.")
                objective = _objective(spec, page, rights)
                image = output / (stem + ".png")
                prior = stem in previous
                if prior:
                    older, raw, pin = _approved_bundle(PILOT_DIR / "bundle", spec, _pins())
                    if older != objective:
                        raise ValueError(f"Original differs from the pilot: {stem}.")
                    image.write_bytes(raw)
                    provenance = pin["renderer"]
                else:
                    shutil.copyfile(working / f"{number}.png", image)
                    provenance = renderer
                inspection = spec.get("visualReview") or (inspections or {}).get(stem)
                if inspection and inspection["imageSha256"] != sha256(image.read_bytes()):
                    raise ValueError(f"Inspection and raster differ for {stem}.")
                records.append(compact_card(objective, image, provenance, prior=prior, inspection=inspection))
                (output / (stem + ".json")).write_bytes(json_bytes(objective))
    records.sort(key=lambda r: (r["locator"]["sourceId"], r["locator"]["originalSlide"]))
    for record in records:
        locator = record["locator"]
        siblings = [r for r in records if r["locator"]["sha256"] == locator["sha256"]]
        index = siblings.index(record)
        record["relatedPages"] = [s["id"] for n, s in enumerate(siblings) if abs(n - index) == 1]
    manifest = {"schemaVersion": 1, "cards": records}
    (output / "phase-cards.json").write_bytes(json_bytes(manifest) + b"\n")
    return {"slides": len(records), "sources": len(grouped), "newRenders": len(records) - len(previous),
            "reusedPinnedRenders": len(previous), "modelCalls": 0}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--originals", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--inspections", type=Path, help="Reuse matching render inspections from an existing manifest.")
    args = parser.parse_args()
    prior_inspections = {}
    if args.inspections:
        for record in json.loads(args.inspections.read_bytes())["cards"]:
            prior_inspections[file_stem(record["locator"])] = record["renderInspection"]
    print(json.dumps(build(args.originals, args.output, prior_inspections)))
