"""Create private visual evidence for a catalog of verified PowerPoint presentations."""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import multiprocessing as mp
import os
import re
import shutil
import sqlite3
import subprocess
import tempfile
from collections import Counter
from pathlib import Path

from visual_ocr import BRAND_ONLY, CONTACT_TEXT, PROCEDURAL_TEXT, LocalOcr, Picture, crop_token, positive_crop, scan_work, start_worker


def private_file(path, records, lines=False):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as out:
        if lines:
            for row in records:
                print(json.dumps(row, ensure_ascii=False, separators=(",", ":")), file=out)
        else:
            json.dump(records, out, ensure_ascii=False, indent=2)
            out.write("\n")
    os.replace(out.name, path)


def optional_json(path):
    return json.loads(path.read_text(encoding="utf-8")) if path else []


def source_file(directory, source_id, extension):
    if not source_id or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", source_id):
        raise ValueError(f"Invalid source identifier {source_id!r}")
    return directory / (source_id + extension)


def original_inputs(args):
    catalog = json.loads(args.catalog.read_text(encoding="utf-8"))
    sources = catalog["sources"] if isinstance(catalog, dict) else catalog
    locator_file = args.extracted / "public" / "locators.json"
    locators = json.loads(locator_file.read_text(encoding="utf-8"))
    image_only = {(row["s"], row["p"]) for row in locators if "imageOnly" in row["f"]}
    sources_seen, pages, source_hashes, originals = set(), {}, {}, {}
    for index, source in enumerate(sources):
        sid = source["id"]
        if sid in sources_seen:
            raise ValueError(f"Duplicate source identifier {sid}")
        sources_seen.add(sid)
        deck = source_file(args.presentations, sid, ".pptx")
        original = source_file(args.extracted / "private", sid, ".json.gz")
        with gzip.open(original, "rt", encoding="utf-8") as stream:
            native = json.load(stream)
        expected = source.get("expectedSha256") or source.get("sha256")
        if not expected or expected.lower() != native["sha256"].lower() or native["id"] != sid:
            raise ValueError(f"Catalog and native source identity disagree for {sid}")
        with deck.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != expected.lower():
                raise ValueError(f"Original presentation hash failed for {sid}")
        source_hashes[sid] = expected.lower()
        for page in native["pages"]:
            if not page["images"]:
                continue
            number = page["page"]
            if page.get("sourceIndex", index) != index or (index, number) in pages:
                raise ValueError(f"Original page ordering disagrees for {sid}")
            sensitive = bool(PROCEDURAL_TEXT.search(" ".join([page["title"], *page["body"]])))
            pages[index, number] = (page["hash"], page["images"], sensitive)
            largest = max(image.get("area", 0) for image in page["images"])
            for image in page["images"]:
                h = image["sha256"]
                asset = originals.setdefault(h, {
                    "sha256": h, "presentation": str(deck), "part": image["part"], "extension": image["ext"],
                    "maximum_area": 0, "primary": False, "pages": set(), "crop_regions": {(0, 0, 0, 0)},
                    "has_logo_description": False, "has_other_description": False,
                })
                area = image.get("area", 0)
                asset["maximum_area"] = max(area, asset["maximum_area"])
                asset["pages"].add((index, number))
                asset["crop_regions"].add(positive_crop(image.get("crop")))
                if (index, number) in image_only and (len(page["images"]) == 1 or area >= max(.02, largest * .3)):
                    asset["primary"] = True
                description = " ".join(image.get("alt", []))
                if description:
                    is_logo = re.search(r"\b(logo[s]?|emblem|flag)\b", description, re.I)
                    asset["has_logo_description" if is_logo else "has_other_description"] = True
    return sources, source_hashes, pages, originals, image_only


def pictures_to_scan(originals):
    for h, asset in originals.items():
        just_logo = (asset["has_logo_description"] and not asset["has_other_description"]
                     and not asset["primary"] and asset["maximum_area"] < .14)
        picture = Picture(h, asset["presentation"], asset["part"], asset["extension"],
                          asset["maximum_area"], asset["primary"], len(asset["pages"]), just_logo)
        for region in sorted(asset["crop_regions"]):
            yield f"{h}@{crop_token(region)}", picture, region


def parse_reviewed(path):
    checked = {}
    for item in optional_json(path):
        if item.get("kind") not in {"reviewed-figure", "reviewed-chart", "reviewed-table"}:
            raise ValueError("Unknown owner-reviewed figure kind")
        if not item.get("summary") or not item.get("reviewBasis"):
            raise ValueError("An owner-reviewed figure requires a summary and a review basis")
        key = item["sourceId"], item["p"], item["sha256"]
        if key in checked:
            raise ValueError(f"Duplicate reviewed source/page/image {key}")
        checked[key] = item
    return checked


def extract(args, tasks):
    # Validate the local engine before forking so a missing language or library fails exactly once.
    LocalOcr(args.ocr_language).close()
    for binary in ("tesseract", "inkscape"):
        if not shutil.which(binary):
            raise RuntimeError(f"{binary} is required for offline visual extraction")
    args.cache.mkdir(parents=True, exist_ok=True, mode=0o700)
    versions = [subprocess.check_output([binary, "--version"], stderr=subprocess.DEVNULL).splitlines()[0].decode()
                for binary in ("tesseract", "inkscape")]
    engine_code = Path(__file__).with_name("visual_ocr.py").read_bytes()
    namespace = hashlib.sha256(engine_code + json.dumps([versions, args.ocr_language]).encode()).hexdigest()
    rows = {}
    with sqlite3.connect(args.cache / "image-ocr.sqlite3") as db:
        db.execute("CREATE TABLE IF NOT EXISTS readings (namespace TEXT, key TEXT, value TEXT, PRIMARY KEY(namespace,key))")
        for key, data in db.execute("SELECT key, value FROM readings WHERE namespace = ?", (namespace,)):
            rows[key] = json.loads(data)
        queue = []
        for key, picture, crop in tasks:
            # Placement thresholds depend on the catalog in which the same picture is used.
            decision = f"{picture.maximum_area:.5f}/{picture.primary}/{picture.references}/{picture.logo_only}"
            cache_key = key + "|" + decision
            if cache_key not in rows:
                queue.append((cache_key, picture, crop))
        if queue:
            with tempfile.TemporaryDirectory(dir=args.cache) as temp_folder:
                with mp.Pool(args.workers, initializer=start_worker, initargs=(args.ocr_language, temp_folder),
                             maxtasksperchild=240) as pool:
                    for number, (key, result) in enumerate(pool.imap_unordered(scan_work, queue, chunksize=2), 1):
                        db.execute("INSERT OR REPLACE INTO readings VALUES (?,?,?)", (namespace, key, json.dumps(result)))
                        rows[key] = result
                        if number % 100 == 0:
                            db.commit()
                        if number % 1000 == 0:
                            print(f"Read {number} of {len(queue)} pending image views", flush=True)
        db.commit()
    output = {}
    for key, picture, _ in tasks:
        decision = f"{picture.maximum_area:.5f}/{picture.primary}/{picture.references}/{picture.logo_only}"
        output[key] = rows[key + "|" + decision]
    return output, versions


def page_result(source, source_hash, number, native, scan_results, reviewed, excluded, language):
    slide_hash, images, sensitive = native
    placements, visuals, accepted_reviews = [], [], set()
    page_crops = {}
    for image in images:
        if not image.get("hidden"):
            page_crops.setdefault(image["sha256"], set()).add(tuple(image.get("crop", [])))
    statuses, seen = Counter(), set()
    for image in images:
        h, raw_crop = image["sha256"], image.get("crop", [])
        source_key = (source["id"], number, h)
        lookup = h + "@" + crop_token(positive_crop(raw_crop))
        reading = scan_results[lookup]
        manual = reviewed.get(source_key)
        status = reading["status"]
        labels = reading.get("labels", [])
        if image.get("hidden"):
            status = "hidden-placement"
        elif sensitive or status == "withheld-procedure":
            status = "withheld-procedure"
        elif source_key in excluded:
            status = excluded[source_key]
        elif manual:
            if len(page_crops[h]) > 1 and "crop" not in manual:
                raise ValueError("The same picture has different crops on this page; its review requires an explicit crop.")
            if manual.get("sourceSha256", source_hash) != source_hash or manual.get("slidePartSha256", slide_hash) != slide_hash:
                raise ValueError(f"Stale owner review for {source_key}")
            if "crop" in manual and manual["crop"] != raw_crop:
                manual = None
            else:
                status = "visually-verified"
        if status == "labels":
            joined = " ".join(labels)
            if CONTACT_TEXT.search(joined):
                status = "contact-image"
            elif BRAND_ONLY.fullmatch(joined):
                status = "small-or-decorative"
            elif len(images) > 1 and image.get("area", 0) < .018:
                status = "small-on-page"
        placement = {"imagePart": image["part"], "sha256": h, "status": status}
        if raw_crop:
            placement["crop"] = raw_crop
        placements.append(placement)
        statuses[status] += 1
        identity = h, image["part"], tuple(raw_crop)
        if identity in seen:
            continue
        seen.add(identity)
        identity_fields = {key: value for key, value in placement.items() if key != "status"}
        if status == "visually-verified":
            # A hand review is trusted only on the page and embedded image on which it was made.
            trusted = {k: manual[k] for k in ("kind","sourceLanguage","summary","cells","quantitiesVerified","reviewBasis") if k in manual}
            trusted.update(identity_fields, confidence="visually-verified", evidenceUse="reviewed-facts")
            visuals.append(trusted)
            accepted_reviews.add(source_key)
        elif status == "labels":
            if any(re.search(r"\d", label) for label in labels):
                raise ValueError("A number passed the private OCR label filter")
            visuals.append({**identity_fields, "kind": "image-text", "confidence": "machine-read-labels",
                            "sourceLanguage": source.get("language") or "und", "ocrLanguage": language,
                            "meanWordConfidence": reading["meanWordConfidence"], "summary": " · ".join(labels),
                            "labels": labels, "quantitiesVerified": False, "evidenceUse": "search-labels-only"})
    return placements, visuals, dict(statuses), accepted_reviews


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", type=Path, required=True, help="Source catalog with id and expectedSha256")
    parser.add_argument("--presentations", type=Path, required=True, help="Directory of hash-verified <id>.pptx files")
    parser.add_argument("--extracted", type=Path, required=True, help="Native extractor root with public/locators.json and private/<id>.json.gz")
    parser.add_argument("--reviewed", type=Path, help="Optional owner-private reviewed figure records")
    parser.add_argument("--exclusions", type=Path, help="Optional owner-private per-placement review exclusions")
    parser.add_argument("--output", type=Path, required=True, help="Private output directory")
    parser.add_argument("--cache", type=Path, help="Private resume cache; defaults to the output directory's cache subdirectory")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--ocr-language", default="eng", help="Installed Tesseract language or language combination")
    args = parser.parse_args()
    if args.workers < 1:
        parser.error("--workers must be positive")
    if args.cache is None:
        args.cache = args.output / "cache"
    os.umask(0o077)
    os.environ["OMP_THREAD_LIMIT"] = "1"
    sources, source_hashes, pages, originals, image_only = original_inputs(args)
    reviewed = parse_reviewed(args.reviewed)
    excluded = {(row["sourceId"], row["p"], row.get("h") or row["sha256"]): row["status"]
                for row in optional_json(args.exclusions)}
    tasks = list(pictures_to_scan(originals))
    print(f"Reading {len(originals)} unique pictures and {len(tasks)-len(originals)} distinct visible crops", flush=True)
    results, versions = extract(args, tasks)
    output, reviews_used, statuses, kinds, page_counts = [], set(), Counter(), Counter(), Counter()
    for (s, p), native in sorted(pages.items()):
        source = sources[s]
        placements, visuals, counts, accepted = page_result(
            source, source_hashes[source["id"]], p, native, results, reviewed, excluded, args.ocr_language
        )
        reviews_used.update(accepted)
        statuses.update(counts)
        kinds.update(v["kind"] for v in visuals)
        if visuals:
            page_counts["withUsableVisuals"] += 1
        if (s, p) in image_only:
            page_counts["imageOnlyWithUsableVisuals" if visuals else "imageOnlyWithoutTrustedReading"] += 1
        if accepted:
            page_counts["withReviewedVisuals"] += 1
        output.append({"s": s, "p": p, "sourceId": source["id"], "slidePartSha256": native[0],
                       "visuals": visuals, "visualStatuses": counts, "placements": placements})
    if set(reviewed) != reviews_used:
        raise ValueError("A reviewed record could not be matched to an eligible original page and figure.")
    coverage = {"cataloguedDecks": len(sources), "uniquePictures": len(originals), "uniqueImagesTriaged": len(originals),
                "pagesWithPictures": len(pages), "imageOnlyPages": len(image_only), "totalPlacements": sum(statuses.values()),
                "cropCombinationsProcessed": len(tasks)-len(originals), "pending": 0, "manualImages": len(reviewed),
                "pageCounts": dict(page_counts), "perPlacement": dict(statuses), "visualTypes": dict(kinds),
                "tesseractLanguage": args.ocr_language, "localEngineVersions": versions}
    private_file(args.output / "ocr-pages.jsonl", output, lines=True)
    private_file(args.output / "coverage.json", coverage)
    print(json.dumps(coverage, ensure_ascii=False))
if __name__ == "__main__":
    main()
