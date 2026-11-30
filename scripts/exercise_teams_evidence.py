"""Exercise the Teams Studio HTTP contract locally and inspect its downloaded PPTX files."""
import argparse
import csv
import hashlib
import io
import json
import tempfile
from pathlib import Path

from fastapi.testclient import TestClient
from pptx import Presentation

from scripts.serve_studio import StudioHost, create_app
from scripts.evaluate_evidence_pilot import shape_leaves


# Publisher-owned figures selected for this public UK-VARSS demonstration.
# Pin both placement and image bytes. Never approve a whole document's media.
FIGURES = {
    ("vmd-uk-varss-2022", 3): "fe90f439c1227bf93639a39654f04cf2c277147577fd151b7d592602ab25dea1",
    ("vmd-uk-varss-2022", 6): "7518499bdf7fa9a591936172b14ac7859f920a2ace70d4138e81809e2a519c9e",
    ("vmd-uk-varss-2022", 8): "f341a9f9476108b3d5e207da5b729931f2930813731c40ea80f9506c3ee866ad",
    ("vmd-uk-varss-2024", 7): "46ea93c3b5ca6cb4916e06d2c5cf8d789faa83111cec9cce59abbfc2d443e831",
}
CASES = {
    "uk-2022": ("Prepare a briefing on UK-VARSS 2022 veterinary antibiotic sales and usage", "en", 5),
    "uk-2024-ar": ("تقرير UK-VARSS ٢٠٢٤ عن مبيعات المضادات الحيوية واستخدامها في المملكة المتحدة", "ar", 5),
    "zambia": ("Zambia antimicrobial stewardship for farmers and veterinarians", "en", 5),
    "poultry": ("Antibiotic use and stewardship in poultry farming", "en", 10),
    "gap": ("UK-VARSS 2099 surveillance budget", "en", 5),
}


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def catalogue(originals, output):
    with (originals / "verified.csv").open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    for row in rows:
        key = row["id"]
        row.update(source_id=key, file=key + ".pptx", source_uri=row["source_page"], approved_images=[
            {"page_number": page, "asset_sha256": digest, "credit": "Veterinary Medicines Directorate",
             "license": "Contains public sector information licensed under the Open Government Licence v3.0."}
            for (source, page), digest in FIGURES.items() if source == key])
    write_json(output, rows)


def post(client, route, **data):
    r = client.post(route, json=data)
    r.raise_for_status()
    return r.json()


def flat(s):
    return " ".join(s.split())


def download(client, folder, plan, theme, pages, evidence):
    version = post(client, "/api/export", template=theme)["versions"][-1]
    folder.mkdir(parents=True, exist_ok=True)
    files = {}
    for name, endpoint in version["files"].items():
        response = client.get(endpoint)
        response.raise_for_status()
        files[name] = folder / endpoint.rsplit("/", 1)[-1]
        files[name].write_bytes(response.content)
    ledger = json.loads(files["sources"].read_bytes())
    qa = json.loads(files["qa"].read_bytes())
    deck = Presentation(files["pptx"])
    expected = plan["slides"]
    assert len(deck.slides) == len(ledger) == len(expected)
    counts = dict(claims=0, references=0, original_images=0, visible_claims=0, rtl_pages=0)
    for slide, record, card in zip(deck.slides, ledger, expected):
        assert record["slideNumber"] == card["page"]
        if not evidence:
            continue
        p = pages[card["id"]]
        assert (record["source_id"], record["source_sha256"], record["original_page"]) == (
            p["source_id"], p["source_sha256"], p["page_number"])
        assert record["claims"] == card["claims"] and record["visual"] == card["visual"]
        text = flat(" ".join(s.text for s in shape_leaves(slide.shapes) if s.has_text_frame))
        notes = slide.notes_slide.notes_text_frame.text
        assert card["id"] in notes and record["source_sha256"] in notes
        counts["rtl_pages"] += bool(slide._element.xpath('.//a:pPr[@rtl="1"]'))
        for claim in card["claims"]:
            counts["claims"] += 1
            assert flat(claim["text"]) in text, "Missing preview claim in editable slide"
            counts["visible_claims"] += 1
            for ref in claim["references"]:
                o = next(o for o in p["objects"] if o["object_id"] == ref["object_id"])
                fields = {e["field"]: e["text"] for e in o.get("excerpts", [])}
                fields["text"] = o["text"]
                for i, series in enumerate(o.get("chart", {}).get("series", [])):
                    fields[f"chart.series.{i}.number_format"] = series["number_format"]
                assert fields[ref["field"]][ref["start"]:ref["end"]] == ref["excerpt"]
                assert ref["object_id"] in notes
                counts["references"] += 1
        if card["visual"]:
            hashes = {hashlib.sha256(r.target_part.blob).hexdigest() for r in slide.part.rels.values()
                      if not r.is_external and r.reltype.endswith("/image")}
            assert card["visual"]["asset_sha256"] in hashes
            counts["original_images"] += 1
    return {"pages": [s["page"] for s in expected], "sources": [s["source"] for s in expected],
            "source_ids": [s.get("source_id") for s in expected], "slide_count": len(ledger),
            "theme": theme, "layout": qa["layout"]["summary"], "gap": qa["coverage_gap"], **counts}


def run(corpus, manifest, out):
    pages = {p["page_id"]: p for p in json.loads(manifest.read_bytes())["pages"]}
    out.mkdir(parents=True, exist_ok=True)
    report = {}
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        trusted = tmp / "catalogue.json"
        catalogue(corpus, trusted)
        for mode in ("baseline", "evidence"):
            evidence = mode == "evidence"
            options = dict(evidence_manifest=manifest, originals_dir=corpus / "presentations",
                           evidence_catalogue=trusted) if evidence else {}
            host = StudioHost(corpus, tmp / mode / "sessions", tmp / mode / "ledger", **options)
            report[mode] = {}
            for case, (topic, language, count) in CASES.items():
                with TestClient(create_app(host), base_url="http://localhost") as client:
                    assert client.get("/api/session").json()["authenticated"]
                    plan = post(client, "/api/chat", message=topic, settings={
                        "count": count, "model": "offline", "language": language, "mode": "reconstruction"})
                    name = out / mode / case
                    if not plan["slides"]:
                        report[mode][case] = {"slide_count": 0, "warnings": plan["warnings"]}
                        assert case == "gap" or not evidence, f"No evidence for {case}"
                        continue
                    if evidence and case == "gap":
                        raise ValueError("A missing reporting edition produced a plan")
                    report[mode][case] = download(client, name, plan, "original", pages, evidence)
                    if case == "uk-2022" and evidence:
                        assert all(s["source_id"] == "vmd-uk-varss-2022" for s in plan["slides"])
                        revised = post(client, "/api/chat", message="move slide 2 to slide 1")
                        assert revised["slides"][0]["id"] == plan["slides"][1]["id"]
                        expanded = post(client, "/api/chat", message="make it 10 slides")
                        kept = [s["id"] for s in revised["slides"]]
                        assert [s["id"] for s in expanded["slides"][:len(kept)]] == kept
                        for theme in ("field", "custom"):
                            if theme == "custom":
                                template = Presentation()
                                template.core_properties.title = "Acceptance template"
                                b = io.BytesIO()
                                template.save(b)
                                client.post("/api/template", content=b.getvalue(), headers={
                                    "Content-Type": "application/octet-stream"}).raise_for_status()
                            report[mode]["revised-" + theme] = download(
                                client, out / mode / ("revised-" + theme), expanded, theme, pages, evidence)
                    if case == "uk-2024-ar" and evidence:
                        assert all(s["source_id"] == "vmd-uk-varss-2024" for s in plan["slides"])
                        assert report[mode][case]["rtl_pages"] == len(plan["slides"])
                print(mode, case, report[mode][case]["slide_count"], flush=True)
            assert host.budget.usage()["model_calls"] == 0
        write_json(out / "results.json", report)
    return report


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for param in ("corpus", "manifest", "out"):
        cli.add_argument("--" + param, type=Path, required=True)
    args = cli.parse_args()
    run(args.corpus.resolve(), args.manifest.resolve(), args.out.resolve())
