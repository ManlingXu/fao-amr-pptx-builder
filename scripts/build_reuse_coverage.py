"""Account for every catalogue page and validate native reuse against verified source bytes."""
import argparse
from collections import Counter
import csv
import gzip
import hashlib
import json
import os
from pathlib import Path
import tempfile
from zipfile import BadZipFile, ZipFile

from lxml import etree as ET

from presentation_search.assembly import _Draft, _Source
from presentation_search.demo_permissions import CONTROLLED_DEMO, load_demo_register
from presentation_search.reuse_eligibility import has_rights_notice, assess_reuse, native_page_rights_flags


def read_json(path):
    with (gzip.open(path, "rt", encoding="utf-8-sig") if path.suffix == ".gz" else path.open(encoding="utf-8-sig")) as stream:
        return json.load(stream)


def read_rows(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def file_hash(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


class _MeasureOutput:
    def writestr(self, name, data):
        # Exercise the same graph and serialization code without retaining a second deck.
        pass


PROBE_ERRORS = (ValueError, KeyError, TypeError, OSError, BadZipFile, ET.XMLSyntaxError, AttributeError, RuntimeError, EOFError)


def _native_pass(source, numbers):
    source.selected.clear()
    source.layouts.clear()
    source.table_ids.clear()
    source.faces.clear()
    source.default_table = False
    picks = [(source, source.select(n)) for n in numbers]
    _Draft(_MeasureOutput(), native_reuse=True).finish(picks, [source])


def probe(path, row):
    """Validate package bytes, then exercise each reachable page in the guarded assembler."""
    count = int(row["slide_count"])
    if file_hash(path) != row["sha256"]:
        return False, {}, {}, "original-checksum-mismatch"
    outcomes, flags = {}, {}
    try:
        with ZipFile(path) as archive:
            source = _Source(archive)
            if len(source.slides) != count:
                return False, {}, {}, "original-slide-count-mismatch"
            # A whole-deck graph can contain links that are invalid for a single
            # selected page. Probe the actual selectable unit, including its notes.
            for n in range(1, count+1):
                try:
                    _native_pass(source, (n,))
                    outcomes[n] = True, None
                except PROBE_ERRORS as exc:
                    outcomes[n] = False, str(exc)[:180]
            memo = {}
            for n in range(1, count+1):
                try:
                    flags[n] = native_page_rights_flags(source, n, memo, catalog_row=row)
                except PROBE_ERRORS:
                    flags[n] = ["page-rights-screen-incomplete"]
    except PROBE_ERRORS as exc:
        return True, {n:(False,str(exc)[:180]) for n in range(1,count+1)}, {}, "native-package-unsupported"
    return True, outcomes, flags, None


def _page_indices(index_path, catalog):
    records = {}
    # Retain the small outcome of the page screen, never duplicate source prose in the manifest.
    for p in read_json(index_path)["pages"]:
        sid, num = p["source_id"], p["page_number"]
        if sid not in catalog or p["source_sha256"] != catalog[sid]["sha256"]:
            raise ValueError(f"Index edition outside catalogue: {sid}")
        if (sid,num) in records:
            raise ValueError(f"Duplicate normalized locator: {sid} {num}")
        flags = set()
        if has_rights_notice(p.get("title"),catalog[sid]):
            flags.add("page-rights-notice")
        for obj in p.get("objects",[]):
            if has_rights_notice(obj.get("text"),catalog[sid]):
                flags.add("page-rights-notice")
        records[sid,num] = {"source_id":sid, "source_sha256":p["source_sha256"], "page_number":num,
                            "kind":p.get("kind"), "rights_flags":sorted(flags)}
    return records


def build(catalog_path, verified_path, fetch_report, index_path, originals=None, locators=None, approvals=None, notes=None, reviews=None, demo_permissions=None):
    demo_register = load_demo_register(demo_permissions)
    rows = read_rows(catalog_path)
    catalog = {r["id"]:r for r in rows}
    if len(catalog) != len(rows):
        raise ValueError("Duplicate catalogue ID.")
    verified = {r["id"]:r for r in read_rows(verified_path)}
    fetch = read_json(fetch_report)
    if fetch.get("catalog_sha256") and fetch["catalog_sha256"] != file_hash(catalog_path):
        raise ValueError("Fetch report came from a different catalogue revision.")
    failures = {x["id"]:x for x in [*fetch.get("failed",[]),*fetch.get("duplicates",[])]}
    indices = _page_indices(index_path,catalog)
    packed, editorial, human = {}, set(), set()
    if locators:
        pack = read_json(locators)
        editions = {s["id"]:s["expectedSha256"] for s in pack["sources"]}
        for p in pack["pages"]:
            sid,n=p["sourceId"],p["page"]
            if sid not in catalog or catalog[sid]["sha256"] != editions.get(sid):
                raise ValueError("Historical locator edition mismatch.")
            packed[sid,n] = p["titleKind"]
    if notes:
        for p in read_json(notes)["pages"]:
            editorial.add((p["sourceId"],p["page"]))
    if reviews:
        for r in read_json(reviews):
            if (r.get("reviewer") and r.get("reference") and r.get("source_id") in catalog and
                    r.get("source_sha256") == catalog[r["source_id"]]["sha256"] and type(r.get("page")) is int):
                human.add((r["source_id"],r["page"]))
    approvals_by_page = {}
    if approvals:
        for item in read_json(approvals):
            for n in item["pages"]:
                key = (item["source_id"],n)
                if key in approvals_by_page:
                    raise ValueError("Overlapping approval records need an explicit current decision.")
                approvals_by_page[key] = item
    totals = Counter(catalogueSources=len(catalog), historicalPackedLocators=len(packed), normalizedPages=len(indices))
    reason_counts, documents, technical_counts, rights_counts = Counter(), {}, Counter(), Counter()
    for sid,row in catalog.items():
        entry = verified.get(sid)
        count = int(row["slide_count"]) if (row.get("slide_count") or "").isdigit() else None
        matched = bool(entry and row.get("sha256") and entry["sha256"] == row["sha256"])
        if matched:
            count = int(entry["slide_count"])
        outcomes, flags, byte_reason = {}, {}, None
        checked = matched
        if originals and matched:
            try:
                checked, outcomes, flags, byte_reason = probe(originals/(sid+".pptx"), entry)
            except PROBE_ERRORS as exc:
                checked, byte_reason = False, type(exc).__name__
        failure = failures.get(sid)
        if not matched and not failure:
            byte_reason = "verified-edition-mismatch" if entry else "absent-from-current-verification"
        doc = {"sourceSha256":row.get("sha256") or None,"cataloguePageCount":int(row["slide_count"]) if (row.get("slide_count") or "").isdigit() else None,
               "pageCount":count,"byteVerified":checked,"fetchIssue":failure or byte_reason,
               "sourceNotice":row.get("license") or "", "pages":[]}
        documents[sid] = doc
        totals["verifiedDocuments"] += int(checked)
        totals["unknownPageCountDocuments"] += count is None
        totals["knownCataloguePages"] += count or 0
        for n in range(1,(count or 0)+1):
            key = sid,n
            record = indices.get(key)
            if n in flags:
                record = {**(record or {"source_id":sid,"page_number":n,"source_sha256":row["sha256"],"kind":"pptx"}),
                          "rights_flags":sorted(set((record or {}).get("rights_flags",[])) | set(flags[n]))}
            ok, error = outcomes.get(n,(None,None))
            parameters = dict(byte_verified=checked, original_page=n, page_count=count, native_supported=ok,
                              approval=approvals_by_page.get(key), page_record=record)
            status = assess_reuse(row, **parameters)
            demo = assess_reuse(row, **parameters, intended_use=CONTROLLED_DEMO, demo_register=demo_register)
            result = {k:status[k] for k in ("nativeReuse","rightsStatus","rightsBasis","technicalStatus","reasonCodes","reviewStatus")}
            result.update(page=n, packedLocator=packed.get(key), machineIndexed=key in indices,
                          editorialNote=key in editorial, documentedHumanReview=key in human,
                          planningCandidate=checked and key in indices, demoEligible=demo["nativeReuse"],
                          demoReviewStatus=demo["reviewStatus"], demoReasonCodes=demo["reasonCodes"])
            if n in flags and key in indices:
                result["rightsFlags"] = record["rights_flags"]
            totals["planningCandidatePages"] += result["planningCandidate"]
            totals["demoEligiblePages"] += demo["nativeReuse"]
            totals["demoRightsPermittedPages"] += demo["permitted"]
            if error: result["technicalDetail"] = error
            if status["approvalReference"]:
                result["approvalReference"] = status["approvalReference"]
                grant = approvals_by_page[key]
                result["reuseApproval"] = {field:grant[field] for field in
                                           ("source_id","source_sha256","pages","scope","decision","reviewer","reference")}
            if "rightsNotice" not in doc:
                doc.update(rightsNotice=status["rightsNotice"],licenseUrl=status["licenseUrl"],attribution=status["attribution"])
                if "publisherReview" in status:
                    doc["publisherReview"] = status["publisherReview"]
            doc["pages"].append(result)
            totals["nativeEligiblePages"] += status["nativeReuse"]
            totals["technicallySupportedPages"] += ok is True
            totals["rightsPermittedPages"] += status["permitted"]
            totals["nativeEligibleWithoutEditorialNote"] += status["nativeReuse"] and key not in editorial
            totals["rightsPermittedButTechnicallyUnavailable"] += status["permitted"] and ok is not True
            totals["technicallySupportedButRightsHeld"] += ok is True and not status["permitted"]
            totals["documentedHumanRightsDecisions"] += status["rightsBasis"] == "documented-human-decision"
            totals["normalizedOutsideHistoricalPack"] += key in indices and key not in packed
            totals["editorialNotePages"] += key in editorial
            totals["documentedHumanReviewPages"] += key in human
            totals["historicalLocatorsMissingCurrentNormalizedPage"] += key in packed and key not in indices
            totals["historicalLocatorsMissingVerifiedBytes"] += key in packed and not checked
            reason_counts.update(status["reasonCodes"])
            technical_counts[status["technicalStatus"]] += 1
            rights_counts[status["rightsStatus"]] += 1
    known = {(sid,p["page"]) for sid,d in documents.items() for p in d["pages"]}
    outside = (set(indices)|set(packed))-known
    if outside:
        raise ValueError(f"Page locators outside accounted catalogue or verified bounds: {len(outside)}")
    return {"schemaVersion":1, "nativeProbe":"single-page assembly._Draft(native_reuse=True)", "totals":dict(totals), "pageExclusionReasons":dict(reason_counts),
            "technicalPageCounts":dict(technical_counts),"rightsPageCounts":dict(rights_counts),
            "inputs":{k:file_hash(v) for k,v in {"catalog":catalog_path,"verified":verified_path,"fetchReport":fetch_report,
                       "index":index_path,"locators":locators,"approvals":approvals,"editorialNotes":notes,"humanReviews":reviews}.items() if v},
            "sources":documents}


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    for key in ("catalog","verified","fetch-report","index","out","originals","locators","approvals","notes","reviews","demo-permissions"):
        cli.add_argument("--"+key,required=key in {"catalog","verified","fetch-report","index","out"}, type=Path)
    args = cli.parse_args()
    report = build(args.catalog,args.verified,args.fetch_report,args.index,args.originals,args.locators,args.approvals,args.notes,args.reviews,args.demo_permissions)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w",dir=args.out.parent,delete=False,encoding="utf-8") as tmp:
        destination = Path(tmp.name)
    try:
        destination.write_text(json.dumps(report, ensure_ascii=False, separators=(",",":"))+"\n",encoding="utf-8")
        os.replace(destination,args.out)
    finally:
        destination.unlink(missing_ok=True)
    print(json.dumps(report["totals"],sort_keys=True))


if __name__ == "__main__":
    main()
