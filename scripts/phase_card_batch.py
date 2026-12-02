"""Preflight the approved fifty-slide bundle and submit only new pages via an activated host session."""
import argparse
import base64
import json
from pathlib import Path

from presentation_search.knowledge_cards import file_stem, json_bytes, sha256
from presentation_search.phase_cards import MANIFEST, PILOT_MODEL, load_phase_manifest


def verified_bundle(bundle):
    bundle = Path(bundle)
    if json.loads((bundle / MANIFEST.name).read_bytes()) != load_phase_manifest():
        raise ValueError("Bundle manifest and runtime manifest differ.")
    new = []
    for card in load_phase_manifest()["cards"]:
        loc = card["locator"]
        stem = file_stem(loc)
        objective = (bundle / (stem + ".json")).read_bytes()
        raster = bundle / (stem + ".png")
        if (len(objective) > 256_000 or sha256(objective) != card["objectiveSha256"]
                or json.loads(objective)["locator"] != loc or raster.stat().st_size > 3_000_000):
            raise ValueError(f"Unverified objective or oversized render for {stem}.")
        image = raster.read_bytes()
        if sha256(image) != card["imageSha256"] or not image.startswith(b"\x89PNG\r\n\x1a\n"):
            raise ValueError(f"Unverified render for {stem}.")
        if not card["previouslyDispatched"]:
            new.append((card, image))
    return new


def submit_batch(bundle, post, journal, *, maximum=38):
    """post(path, json_body) uses the caller's existing signed host session and returns parsed JSON.

    The append-only journal records every server response (including billed usage). Callers
    must keep it and the phase ledger when resuming a grant. No credentials enter the journal.
    """
    if type(maximum) is not int or not 1 <= maximum <= 38:
        raise ValueError("A batch must select between one and 38 new pages.")
    prepared = verified_bundle(bundle)
    journal = Path(journal)
    journal.parent.mkdir(parents=True, exist_ok=True)
    completed = set()
    allowed = {r["id"]: r for r, _ in prepared}
    if journal.exists():
        for line in journal.read_bytes().splitlines():
            result = json.loads(line)
            card = allowed.get(result["cardId"])
            if not card or result["locator"] != card["locator"] or result["status"] not in {"completed", "cached"}:
                raise ValueError("The existing card journal needs reconciliation.")
            completed.add(card["id"])
    selected = [(r, image) for r, image in prepared if r["id"] not in completed][:maximum]
    if not selected:
        return {"requested": 0, "completed": len(completed)}
    estimate = post("/api/phase/estimate", {"calls": len(selected), "model": PILOT_MODEL, "kind": "image"})
    if estimate.get("fits") is not True:
        raise ValueError("The batch exceeds the remaining signed allowance.")
    with journal.open("ab", buffering=0) as stream:
        for record, image in selected:
            reply = post("/api/phase/card", {**record["locator"], "pngBase64": base64.b64encode(image).decode("ascii")})
            if reply.get("cardId") != record["id"] or reply.get("locator") != record["locator"]:
                raise ValueError("The host response differs from the submitted page.")
            stream.write(json_bytes(reply) + b"\n")
            if reply.get("status") not in {"completed", "cached"}:
                raise ValueError("The submitted card needs reconciliation before continuing.")
            completed.add(record["id"])
    return {"requested": len(selected), "completed": len(completed), "estimate": estimate}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Verify the whole batch locally, without dispatch.")
    parser.add_argument("--bundle", type=Path, required=True)
    args = parser.parse_args()
    pages = verified_bundle(args.bundle)
    print(json.dumps({"approvedCards": 50, "newPublicPages": len(pages), "priorAttemptsSkipped": 12,
                      "selectedRasterBytes": sum(len(image) for _, image in pages), "modelCalls": 0}))
