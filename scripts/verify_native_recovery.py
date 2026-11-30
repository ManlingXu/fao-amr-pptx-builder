"""Export and compare every recovered page in a previous single-page copy crosswalk."""
import argparse
from collections import Counter, defaultdict
import csv
import json
from pathlib import Path
import posixpath
import tempfile
from urllib.parse import unquote
from zipfile import ZipFile

from lxml import etree as ET

from presentation_search.assembly import _Source, assemble_slides
from presentation_search.native_slides import inventory, verify_native
from scripts.build_reuse_coverage import PROBE_ERRORS, _native_pass, file_hash

P = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
RID = "{" + R + "}id"


def xml(data):
    parser = ET.XMLParser(resolve_entities=False, load_dtd=False, no_network=True)
    return ET.fromstring(data, parser)


def relationships(archive, part):
    directory, name = posixpath.split(part)
    relfile = posixpath.join(directory, "_rels", name + ".rels")
    if relfile not in archive.NameToInfo:
        return {}
    result = {}
    for rel in xml(archive.read(relfile)):
        external = rel.get("TargetMode") == "External"
        target = rel.attrib["Target"]
        if not external:
            target = posixpath.normpath(posixpath.join(directory, unquote(target))).lstrip("/")
        result[rel.attrib["Id"]] = rel.attrib["Type"], target, external
    return result


def page_part(archive, number):
    part = "ppt/presentation.xml"
    entry = xml(archive.read(part)).findall(P+"sldIdLst/"+P+"sldId")[number-1]
    return relationships(archive, part)[entry.attrib[RID]][1]


def content_types(archive):
    defaults, overrides = {}, {}
    for node in xml(archive.read("[Content_Types].xml")):
        if node.get("PartName"):
            overrides[unquote(node.attrib["PartName"]).lstrip("/")] = node.attrib["ContentType"]
        else:
            defaults[node.attrib["Extension"].lower()] = node.attrib["ContentType"]
    def mime(part):
        return overrides.get(part, defaults.get(part.rsplit(".", 1)[-1].lower()))
    return mime


def compare_graph(original, number, selected):
    """Match Office relationship IDs recursively, including slide, notes and master parts."""
    source_page = page_part(original, number)
    pending = [(source_page, page_part(selected, 1))]
    source_type, output_type = content_types(original), content_types(selected)
    seen, kinds = set(), Counter()
    removed_links = 0
    while pending:
        source, output = pending.pop()
        if (source, output) in seen:
            continue
        seen.add((source, output))
        if source_type(source) != output_type(output):
            raise ValueError(f"changed content type for {source}")
        before, after = relationships(original, source), relationships(selected, output)
        if after.keys() - before.keys():
            raise ValueError(f"unexpected new relationships in {source}")
        removed = before.keys() - after.keys()
        for rid in removed:
            kind, target, external = before[rid]
            unused_layout = kind == R+"/slideLayout" and "/slideMasters/" in source
            other_page = kind == R+"/slide" and target != source_page and "/notesSlides/" not in source
            if external or not (unused_layout or other_page):
                raise ValueError(f"missing relationship {source} {rid}")
        src_bytes, out_bytes = original.read(source), selected.read(output)
        if src_bytes != out_bytes:
            if not source.endswith(".xml"):
                raise ValueError(f"changed part {source}")
            src_node, out_node = xml(src_bytes), xml(out_bytes)
            if src_node.tag == P+"sldMaster":
                layout_path = P+"sldLayoutIdLst/"+P+"sldLayoutId"
                for layout in src_node.findall(layout_path):
                    if layout.get(RID) in removed:
                        layout.getparent().remove(layout)
                for root in (src_node, out_node):
                    for layout in root.findall(layout_path):
                        layout.set("id", "0")  # Master-local layout identifiers are reassigned on assembly.
            for rid in removed:
                if before[rid][0] == R+"/slide":
                    for node in list(src_node.iter()):
                        if node.tag in {A+"hlinkClick",A+"hlinkHover",A+"hlinkMouseOver"} and node.get(RID) == rid:
                            node.getparent().remove(node)
                            removed_links += 1
            if ET.tostring(src_node, method="c14n") != ET.tostring(out_node, method="c14n"):
                raise ValueError(f"changed part {source}")
        for rid, (kind, target, external) in after.items():
            previous_kind, previous_target, previous_external = before[rid]
            if (kind, external) != (previous_kind, previous_external):
                raise ValueError(f"changed relationship {source} {rid}")
            kinds[kind.rsplit("/", 1)[-1]] += 1
            if external:
                if target != previous_target:
                    raise ValueError(f"changed external target {source} {rid}")
            else:
                pending.append((previous_target, target))
    return {"matchedParts": len(seen), "relationships": dict(sorted(kinds.items())),
            "excludedOriginalPageLinks": removed_links}


def verify(originals, baseline):
    by_source = defaultdict(list)
    with baseline.open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            if row["current_technical_status"] == "native-copy-unsupported":
                by_source[row["source_id"]].append(row)
    results = []
    with tempfile.TemporaryDirectory() as work:
        selected = Path(work) / "selected.pptx"
        for source_id, rows in by_source.items():
            source_path = (originals / (source_id+".pptx")).resolve()
            if source_path.parent != originals.resolve():
                raise ValueError("Invalid source ID in copy crosswalk")
            digest = file_hash(source_path)
            if any(row["source_sha256"] != digest for row in rows):
                raise ValueError(f"Source edition mismatch for {source_id}")
            with ZipFile(source_path) as original:
                try:
                    source = _Source(original)
                except PROBE_ERRORS:
                    continue
                for row in rows:
                    number = int(row["original_page"])
                    try:
                        _native_pass(source, (number,))
                    except PROBE_ERRORS:
                        continue
                    entry = {"source_id":source_id, "source_sha256":digest, "original_page":number,
                             "previous_first_failure":row["current_first_failure"]}
                    try:
                        assemble_slides([(source_path,number)], selected, native_reuse=True)
                        with ZipFile(selected) as output:
                            entry.update(compare_graph(original, number, output))
                        entry["nativeInventory"] = verify_native(inventory(source_path,number), selected, 1)
                        entry["verified"] = True
                    except PROBE_ERRORS as exc:
                        entry.update(verified=False, error=str(exc))
                    results.append(entry)
    passed = sum(entry["verified"] for entry in results)
    return {"sourceComparison":file_hash(baseline), "previousFailures":sum(map(len,by_source.values())),
            "recoveredCompared":len(results), "passed":passed, "failed":len(results)-passed, "pages":results}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--originals", type=Path, required=True)
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--expected-recovered", type=int)
    args = parser.parse_args()
    result = verify(args.originals, args.baseline)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps({key:value for key,value in result.items() if key != "pages"}))
    return 1 if result["failed"] or args.expected_recovered not in (None,result["recoveredCompared"]) else 0


if __name__ == "__main__":
    raise SystemExit(main())
