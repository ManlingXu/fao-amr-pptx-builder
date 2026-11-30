"""Report candidate publisher licence notices from the slide, notes and design parts in use."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import re
from zipfile import ZipFile

from presentation_search.assembly import A, R, _Source, _parse
from scripts.build_reuse_coverage import PROBE_ERRORS


TERMS = re.compile(
    r"creative\s+commons|creativecommons\.org/(?:licenses|publicdomain)|\bCC[ -](?:BY|0)\b|"
    r"open government licen[cs]e|nationalarchives\.gov\.uk/doc/open-government-licence|"
    r"dedicated to the public domain|vrij te gebruiken|fri att använda|frei nachnutzbar|"
    r"(?:this|the) (?:presentation|material|work|resource).{0,45}(?:licen[cs]|may be (?:reproduced|copied|adapted))|"
    r"(?:reuse|re-use|redistribution).{0,20}(?:permitted|authori[sz]ed)|licence ouverte|"
    r"reproduction (?:is )?(?:permitted|allowed|authori[sz]ed)|"
    r"(?:may|can|free to|permission to) (?:be )?(?:copy|copied|adapt(?:ed)?|reproduc(?:e|ed)|re[ -]?use(?:d)?)\b|"
    r"reproduction autoris[ée]|(?:användas|återanvändas) fritt|fritt att (?:använda|återanvända)|"
    r"kann frei (?:verwendet|genutzt) werden|"
    r"(?:ces|cette|esta|estas) (?:diapositiv|pr[ée]sentation).{0,65}(?:licen[cs]|r[ée]utilis)|"
    r"(?:Folien|Materialien).{0,35}(?:frei verwenden|übernommen werden)|"
    r"(?:presentationen|bilderna).{0,35}(?:fritt anv.ndas|f.r anv.ndas fritt)",
    re.IGNORECASE,
)

LICENCE_LINKS = (
    "creativecommons.org/",
    "nationalarchives.gov.uk/doc/open-government-licence",
)


def discover(path, row):
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != row["sha256"]:
            raise ValueError("Edition digest mismatch")
    with ZipFile(path) as archive:
        source = _Source(archive)
        used = {}
        for number, slide in enumerate(source.slides, 1):
            used.setdefault(slide, []).append(number)
            for kind, part, external in source.rels(slide).values():
                if external or kind not in {R + "/notesSlide", R + "/slideLayout"}:
                    continue
                used.setdefault(part, []).append(number)
                if kind == R + "/slideLayout":
                    for link, master, is_external in source.rels(part).values():
                        if link == R + "/slideMaster" and not is_external:
                            used.setdefault(master, []).append(number)
        hits = []
        for part, numbers in used.items():
            node = _parse(archive.read(part))
            texts = [
                "".join(run.text or "" for run in paragraph.iter(A + "t"))
                for paragraph in node.iter(A + "p")
            ]
            texts.extend(
                target for _, target, external in source.rels(part).values()
                if external and any(host in target.casefold() for host in LICENCE_LINKS)
            )
            for text in dict.fromkeys(texts):
                matched = TERMS.search(text)
                if matched:
                    snippet = text[max(0, matched.start() - 25):matched.end() + 90].strip()
                    hits.append({"part": part, "pages": numbers, "hint": snippet})
        return hits


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("verified", "originals", "out"):
        parser.add_argument("--" + arg, required=True, type=Path)
    args = parser.parse_args()
    report = {"scanned": 0, "candidates": {}, "failures": {}}
    with args.verified.open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            try:
                hits = discover(args.originals / (row["id"] + ".pptx"), row)
            except PROBE_ERRORS as exc:
                report["failures"][row["id"]] = str(exc)[:120]
                continue
            report["scanned"] += 1
            if hits:
                report["candidates"][row["id"]] = {"sha256": row["sha256"], "hints": hits}
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(
        f'{report["scanned"]} source files checked, '
        f'{len(report["candidates"])} with candidates, {len(report["failures"])} failures.'
    )


if __name__ == "__main__":
    main()
