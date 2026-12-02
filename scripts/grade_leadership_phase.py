"""Grade frozen public briefs through one signed Teams staging session. Never activates a grant."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import csv
from functools import lru_cache
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import re
import sys
import time
import uuid
from urllib.parse import urlsplit
from zipfile import ZipFile
from xml.etree import ElementTree as ET

import httpx

from presentation_search.acceptance_evaluation import ORIGIN
from presentation_search.agent_provider import MINI
from presentation_search.evaluation_continuation import checksum
from scripts.evaluate_native_agent import FILES, download_export, save, settings
from scripts.exercise_native_teams_http import verify

ROOT = Path(__file__).resolve().parents[1]
HOLDOUT = ROOT / "tests/fixtures/leadership_phase_holdout.json"
FROZEN = "a3caaf857b3d4516a88d10ab9441cde73f683b0aaec969683eac541d5b280f5b"
HOLDOUT_2 = ROOT / "tests/fixtures/leadership_phase_holdout_2.json"
SEALED = {FROZEN: HOLDOUT, "0a6191a7b5e71eb8374e3203d92a584b4bd101ea6bbf48be2d2f14b7af899af9": HOLDOUT_2}
ARMS = {
    "A": ("seeded", False, "deterministic offline"),
    "B": ("previous", False, "previous hosted planner b06c0d2"),
    "C": ("seeded", False, "seeded reranking"),
    "D": ("agentic", False, "adaptive research"),
    "E": ("agentic", True, "adaptive research with reviewed visual cards"),
}
NS = {"p": "http://schemas.openxmlformats.org/presentationml/2006/main",
      "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
      "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships"}
COOKIE = "ppt_studio_session"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def flat(value):
    return " ".join(value.split()).casefold()


def original_text(data, number):
    """Use the publisher's presentation order, including nonsequential slide part names."""
    with ZipFile(io.BytesIO(data)) as package:
        presentation = ET.fromstring(package.read("ppt/presentation.xml"))
        rels = ET.fromstring(package.read("ppt/_rels/presentation.xml.rels"))
        targets = {row.get("Id"): row.get("Target") for row in rels}
        ordered = presentation.findall("p:sldIdLst/p:sldId", NS)
        target = targets[ordered[number - 1].get("{" + NS["r"] + "}id")]
        part = target.lstrip("/") if target.startswith("/") else "ppt/" + target
        slide = ET.fromstring(package.read(part))
        return flat(" ".join(row.text or "" for row in slide.findall(".//a:t", NS)))


def preflight(holdout, originals):
    data = holdout.read_bytes().replace(b"\r\n", b"\n")
    if digest(data) not in SEALED:
        raise ValueError("Frozen holdout bytes changed.")
    fixture = json.loads(data)
    release = ROOT / "examples/corpus_release"
    receipt = (release / "receipt.json").read_bytes()
    coverage = (release / "coverage.json.gz").read_bytes()
    if (digest(receipt.replace(b"\r\n", b"\n")) != fixture["receiptSha256"]
            or digest(coverage) != fixture["coverageSha256"]):
        raise ValueError("The reference release or its eligibility manifest changed.")
    sources = json.loads(gzip.decompress(coverage))["sources"]
    for case in fixture["cases"]:
        edition = fixture["editions"][case["edition"]]
        source = sources[edition["id"]]
        original = (originals / (edition["id"] + ".pptx")).read_bytes()
        if digest(original) != edition["sha256"] or source["sourceSha256"] != edition["sha256"]:
            raise ValueError("Reference original changed: " + edition["id"])
        eligible = {page["page"] for page in source["pages"] if page["demoEligible"]}
        for endpoint in case["endpoints"]:
            words = original_text(original, endpoint["page"])
            if endpoint["page"] not in eligible or not all(flat(a) in words for a in endpoint["anchors"]):
                raise ValueError("Cannot verify reference endpoint: " + endpoint["id"])
            if chart := endpoint.get("chart"):
                from pptx import Presentation
                slide = Presentation(io.BytesIO(original)).slides[endpoint["page"] - 1]
                if not any(list(s.chart.plots[0].categories) == chart["categories"]
                           and chart["series"] in [v.name for v in s.chart.series]
                           for s in slide.shapes if s.has_chart):
                    raise ValueError("Chart period or series changed: " + endpoint["id"])
    return fixture, checksum(json.loads(receipt))


@lru_cache(maxsize=1)
def approved_pages():
    release = ROOT / "examples/corpus_release"
    catalog = (ROOT / "examples/public_corpus/amr/catalog.csv").read_bytes()
    # This release builder hashed a CRLF CSV; Git can materialize identical records with LF.
    crlf = catalog.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
    if read_json(release / "receipt.json")["inputs"]["catalog"] not in (digest(catalog), digest(crlf)):
        raise ValueError("The catalogue is different from the signed evidence release.")
    urls = {r["id"]: r["source_page"] for r in csv.DictReader(io.StringIO(catalog.decode("utf-8-sig")))}
    manifest = json.loads(gzip.decompress((release / "coverage.json.gz").read_bytes()))
    return {(sid, s["sourceSha256"], p["page"]): urls[sid]
            for sid, s in manifest["sources"].items() for p in s["pages"] if p["demoEligible"]}


class KnownRejection(RuntimeError):
    def __init__(self, path, status, *, prior_request=False):
        self.status = status
        self.prior_request = prior_request
        super().__init__(f"{path} returned HTTP {status}")


class BusyAdmission(RuntimeError):
    pass


def request(client, path, body=None, binary=False):
    reply = (client.get(path, follow_redirects=False) if body is None else
             client.post(path, json=body, follow_redirects=False))
    if reply.status_code in {409, 503}:
        try:
            detail = reply.json().get("detail")
        except (ValueError, AttributeError):
            detail = ""
        if reply.status_code == 503 and detail == "Another presentation is processing. Retry shortly.":
            raise BusyAdmission(f"{path} reached the presentation capacity gate.")
        if reply.status_code == 409:
            prior = detail == "Phase turn already attempted. Reconcile history and audit before continuing."
            raise KnownRejection(path, 409, prior_request=prior)
    if 400 <= reply.status_code < 500 and reply.status_code != 408:
        raise KnownRejection(path, reply.status_code)
    if reply.status_code != 200:
        raise RuntimeError(f"{path} returned HTTP {reply.status_code}; inspect audit before redispatch.")
    return reply.content if binary else reply.json()


def ctl(client, name, **body):
    return request(client, "/api/phase/" + name, body)


class Downloads:
    def __init__(self, client):
        self.client = client

    def request(self, path, binary):
        return request(self.client, path, binary=binary)


def score(case, edition, plan, phase, artifact, previous=None):
    rows = plan["slides"]
    locators = [(r["source_id"], r["source_sha256"], r["page"]) for r in rows]
    labels = {e["id"]: (edition["id"], edition["sha256"], e["page"]) for e in case["endpoints"]}
    ordered = list(labels) if phase == "brief" else case["revision"]["order"]
    hits = [key for key, locator in labels.items() if locator in locators]
    expected = [labels[key] for key in ordered]
    positions = [key for i, key in enumerate(ordered) if i < len(locators) and locators[i] == labels[key]]
    trace = plan.get("agentTrace", [])
    statements = "\n".join([plan.get("reply", ""), *plan.get("warnings", [])])
    gap_notice = bool(re.search(r"(?:no|lack|insufficient|unavailable|missing|cannot|could not).{0,95}"
                                r"(?:evidence|budget|expenditure|verified)|(?:budget|expenditure).{0,70}"
                                r"(?:unavailable|unsupported|missing)|evidence gap", statements, re.I))
    asked_gap = bool(case.get("gap"))
    specified_gap = gap_notice and bool(re.search(r"budget|expenditure|shillings|UGX", statements, re.I))
    proof = bool(artifact and artifact.get("verified"))
    ids = [row["id"] for row in rows]
    inspections = [r for s in trace for r in (s.get("result") or {}).get("inspections", [])]
    final = next((s["result"] for s in reversed(trace) if (s.get("result") or {}).get("finalized")), {})
    coverage = final.get("coverage", [])
    trace_pages = {pid for question in coverage if question.get("status") == "supported"
                   for pid in question.get("pageIds", []) if pid in final.get("selectedIds", [])
                   and any(oid.startswith(pid + ":") for oid in question.get("evidenceIds", []))}
    traced = {locator for locator, row in zip(locators, rows) if row["id"] in trace_pages}
    return {
        "selected": [{"sourceId": sid, "sha256": sha, "page": n} for sid, sha, n in locators],
        "expected": ordered, "endpointHits": hits, "verifiedEndpointHits": hits if proof else [],
        "correctPositions": positions, "verifiedPositions": positions if proof else [],
        "exactOrder": locators == expected if ordered else None,
        "distinctSources": len(set(locators)) == len(locators),
        "wrongEditionCount": sum(k[:2] != (edition["id"], edition["sha256"]) for k in locators),
        "extraPageCount": sum(k not in expected for k in locators),
        "firstCorrect": locators[:1] == expected[:1] if expected else None,
        "lastCorrect": locators[-1:] == expected[-1:] if expected else None,
        "slideCount": len(rows) + int(bool(plan.get("cover"))),
        "requestedCountMet": len(rows) + int(bool(plan.get("cover"))) == case["count"],
        "gapExpected": asked_gap, "gapDisclosed": gap_notice, "specificFinancialGap": specified_gap,
        "gapCorrect": not rows and specified_gap if asked_gap else None,
        "samePagesAsPrior": sorted(ids) == sorted(previous) if previous is not None else None,
        "tools": [step.get("tool") for step in trace if step.get("origin") == "model"],
        "traceCoverageAvailable": "coverage" in final,
        "traceVerifiedEndpointHits": [k for k in hits if proof and labels[k] in traced],
        "finalCoverageStatuses": [q["status"] for q in coverage],
        "visualCardsOffered": next((step["visualCardCount"] for step in trace if "visualCardCount" in step), None),
        "checkedCardInspections": sum(bool(r.get("checkedCard")) for r in inspections),
        "visualInterpretationInspections": sum(bool(r.get("visualInterpretation")) for r in inspections),
        "traceCoverage": [step["result"]["coverage"] for step in trace
                          if isinstance(step.get("result"), dict) and "coverage" in step["result"]],
        "modelUsed": plan.get("model_used"), "artifact": artifact,
    }


def summarize(output):
    binding = read_json(output / "checkpoint.json")["binding"]
    frozen = binding["holdout"]
    fixture = read_json(SEALED[frozen])
    cases = {c["id"]:c for c in fixture["cases"]}
    rows = []
    for path in sorted(output.glob("*/?/*/grade.json")):
        row = read_json(path)
        if row.get("score") and "traceCoverageAvailable" not in row["score"] and (path.parent / "plan.json").exists():
            case = cases[row["case"]]
            updated = score(case, fixture["editions"][case["edition"]], read_json(path.parent / "plan.json"),
                            row["phase"], row["score"]["artifact"])
            row["score"].update({k:updated[k] for k in ("traceCoverageAvailable","traceVerifiedEndpointHits",
                                                        "finalCoverageStatuses")})
        rows.append(row)
    metrics = {}
    for arm in ARMS:
        subset = [r for r in rows if r["arm"] == arm]
        if not subset:
            continue
        scores = [r["score"] for r in subset if r.get("score") and r.get("treatmentVerified")]
        metrics[arm] = {
            "turns": len(subset), "treatedAndScored": len(scores),
            "expectedEndpoints": sum(len(r["expected"]) for r in subset),
            "verifiedEndpointHits": sum(len(s["verifiedEndpointHits"]) for s in scores),
            "verifiedPositions": sum(len(s["verifiedPositions"]) for s in scores),
            "exactVerifiedOrders": sum(bool(s["exactOrder"] and s["artifact"] and s["artifact"]["verified"]) for s in scores),
            "sourcefulTurns": sum(bool(r["expected"]) for r in subset),
            "gapTests": sum(r["gapExpected"] for r in subset),
            "correctGapAbstentions": sum(s["gapCorrect"] is True for s in scores),
            "zeroSlideTurns": sum(s["slideCount"] == 0 for s in scores),
            "falseAbstentions": sum(s["slideCount"] == 0 and not s["gapExpected"] for s in scores),
            "unavailablePriorDrafts": sum(r["status"] == "unavailable-prior-draft" for r in subset),
            "finalCoverageTraceTurns": sum(s.get("traceCoverageAvailable", False) for s in scores),
            "traceVerifiedEndpointHits": sum(len(s.get("traceVerifiedEndpointHits", [])) for s in scores),
            "extraSelectedPages": sum(s["extraPageCount"] for s in scores),
            "wrongEditionPages": sum(s["wrongEditionCount"] for s in scores),
            "selectedCount": sum(len(s["selected"]) for s in scores),
            "verifiedNativeDecks": sum(bool(s["artifact"] and s["artifact"]["verified"]) for s in scores),
            "checkedCardInspections": sum(s["checkedCardInspections"] for s in scores),
            "visualInterpretationInspections": sum(s["visualInterpretationInspections"] for s in scores),
            "calls": sum(r.get("usage", {}).get("calls", 0) for r in subset),
            "costUsd": round(sum(r.get("usage", {}).get("costUsd", 0) for r in subset), 9),
            "reasoningMilliseconds": sum(r.get("latencyMs", 0) for r in subset),
            "artifactFailures": sum(bool(s["artifact"] and not s["artifact"]["verified"]) for s in scores),
        }
    by_cell = {}
    for row in rows:
        by_cell.setdefault(row["case"] + "/" + row["phase"], {})[row["arm"]] = row
    matched = {}
    for cell, arms in by_cell.items():
        if set(arms) == set(ARMS):
            matched[cell] = {arm: {"status": row["status"], "treatmentVerified": row["treatmentVerified"],
                                    "verifiedEndpointHits": (row.get("score") or {}).get("verifiedEndpointHits", []),
                                    "gapCorrect": (row.get("score") or {}).get("gapCorrect"),
                                    "verifiedPositions": (row.get("score") or {}).get("verifiedPositions", [])}
                             for arm, row in arms.items()}
    matched_totals = {}
    for arm in ARMS:
        graded = [rows[arm] for key, rows in by_cell.items() if key in matched]
        verified = [r["score"] for r in graded if r.get("score") and r["treatmentVerified"]]
        matched_totals[arm] = {
            "expectedEndpoints": sum(len(r["expected"]) for r in graded),
            "verifiedEndpointHits": sum(len(s["verifiedEndpointHits"]) for s in verified),
            "verifiedPositions": sum(len(s["verifiedPositions"]) for s in verified),
            "gapTests": sum(r["gapExpected"] for r in graded),
            "correctGapAbstentions": sum(s["gapCorrect"] is True for s in verified),
            "zeroSlideTurns": sum(s["slideCount"] == 0 for s in verified),
            "falseAbstentions": sum(s["slideCount"] == 0 and not s["gapExpected"] for s in verified),
            "traceVerifiedEndpointHits": sum(len(s.get("traceVerifiedEndpointHits", [])) for s in verified),
            "treatedAndScored": len(verified), "cells": len(graded),
        }
    report = {"holdoutSha256": frozen, "armDefinitions": ARMS, "byArm": metrics,
              "cellsWithAllFiveArms": matched, "matchedTotals": matched_totals, "recordedTurns": len(rows)}
    save(output / "summary.json", report)
    return report


class Checkpoint:
    def __init__(self, path, binding):
        self.path = path
        self.data = json.loads(path.read_bytes()) if path.exists() else {
            "binding": binding, "active": None, "pending": None, "campaign": uuid.uuid4().hex}
        if self.data["binding"] != binding:
            raise ValueError("Origin, signed session, model, corpus or holdout changed. Use a separate output directory.")
        if self.data["pending"]:
            step = self.data["pending"]["id"]
            raise ValueError(f"{step} has an unresolved POST. Reconcile signed audit and history before proceeding.")
        self.write()

    def write(self):
        save(self.path, self.data)

    def dispatch(self, key, fn, save_reply, on_rejection=None):
        self.data["pending"] = {"id": key}
        self.write()
        try:
            result = fn()
        except BusyAdmission:
            self.data["pending"]["failure"] = "native-slot-busy"
            self.write()
            raise
        except KnownRejection as exc:
            if on_rejection:
                on_rejection(exc)
            self.data["pending"] = None
            self.write()
            raise
        save_reply(result)
        self.data["pending"] = None
        self.write()
        return result


def same_ids(plan, other):
    return [s["id"] for s in plan["slides"]] == [s["id"] for s in other["slides"]]


def draft_digest(plan):
    return checksum({k: plan.get(k) for k in ("topic", "settings", "slides", "cover", "storyline",
                     "warnings", "agentTrace", "versions", "reply", "model_used")})


def read_json(path):
    return json.loads(path.read_bytes())


def turn_key(frozen, case_id, arm, phase, selection, campaign):
    base = f"lead-{frozen[:10]}-{case_id}-{arm}-{phase}"
    if not campaign:
        return base  # Active historical checkpoints retain their original idempotency keys.
    return base + "-" + checksum([campaign, arm, selection])[:20]


def export(client, journal, folder, key, plan, originals):
    version_file = folder / "export.json"
    rejection = folder / "export-rejection.json"
    if rejection.exists():
        return read_json(rejection)
    if not version_file.exists():
        def save_version(reply):
            if not same_ids(plan, reply) or reply["versions"][-1]["template"] != "original":
                raise ValueError("Export did not match the approved source sequence or design.")
            save(version_file, reply["versions"][-1])
        def declined(exc):
            if exc.status in {400, 409, 422}:
                save(rejection, {"verified": False, "errorType": "ExportRejected", "httpStatus": exc.status})
        try:
            journal.dispatch(key + "-export", lambda: request(client, "/api/export",
                             {"template": "original", "requestId": key + "-export"}), save_version, declined)
        except KnownRejection:
            if rejection.exists():
                return read_json(rejection)
            raise
    version = read_json(version_file)
    download_export(Downloads(client), version, folder)
    try:
        # Keep server-selected locators inside the operator's release corpus.
        for rec in read_json(folder / FILES["sources"])[1:]:
            name = rec["source_id"]
            if not re.fullmatch(r"[a-zA-Z0-9._-]{1,200}", name):
                raise ValueError("Malformed source record")
            locator = (name, rec["source_sha256"], rec["original_page"])
            if approved_pages().get(locator) != rec["sourcePage"]:
                raise ValueError("Exported page, edition, eligibility or publisher URL differs from the release.")
            if (originals / (name + ".pptx")).resolve().parent != originals.resolve():
                raise ValueError("Unrecognised original path")
        checked = verify(folder, plan, [originals])
        return {"verified": True, "sha256": digest((folder / FILES["pptx"]).read_bytes()), **checked}
    except (AssertionError, KeyError, ValueError, OSError, IndexError) as exc:
        return {"verified": False, "errorType": type(exc).__name__, "detail": str(exc)[:240]}


def usage(before, after):
    return {"calls": after["calls"] - before["calls"], "costUsd": round(after["cost_usd"] - before["cost_usd"], 9),
            "cacheHits": after.get("cache_hits", 0) - before.get("cache_hits", 0),
            "committedUsd": round(after["committed_usd"] - before["committed_usd"], 9),
            "attempts": after["attempts"][before["calls"]:]}


@contextmanager
def writer_lock(output):
    output.mkdir(parents=True, exist_ok=True)
    with (output / ".writer.lock").open("a+b") as lockfile:
        lockfile.seek(0)
        if sys.platform == "win32":
            import msvcrt
            msvcrt.locking(lockfile.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(lockfile, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield  # The OS releases the lock when the descriptor closes, including on process exit.


def run(client, *, holdout, output, originals, model, cases, arms, max_calls, max_usd,
        previous_model=MINI, on_reset=None, step_limit=None):
    """Use an already-signed client. Both ceilings apply to the entire shared signed ledger."""
    with writer_lock(Path(output)):
        return _run(client, holdout, output, originals, model, cases, arms, max_calls, max_usd, previous_model, on_reset, step_limit)


def _run(client, holdout, output, originals, model, cases, arms, max_calls, max_usd, previous_model, on_reset, step_limit):
    if not __debug__:
        raise ValueError("PPTX verification requires Python assertions.")
    if not (0 < max_calls <= 240 and 0 < max_usd <= 5):
        raise ValueError("Supply the approved global ceilings within the signed limits.")
    if step_limit is not None and (type(step_limit) is not int or not 1 <= step_limit <= 6):
        raise ValueError("Invalid reduced planning step limit.")
    holdout, output, originals = Path(holdout), Path(output), Path(originals)
    fixture, release_digest = preflight(holdout, originals)
    frozen = digest(holdout.read_bytes().replace(b"\r\n", b"\n"))
    case_map = {c["id"]: c for c in fixture["cases"]}
    if not cases or not arms or set(cases) - case_map.keys() or set(arms) - ARMS.keys():
        raise ValueError("Unknown or empty case/arm selection.")
    origin = str(client.base_url).rstrip("/")
    if origin != ORIGIN and urlsplit(origin).hostname not in {"localhost", "127.0.0.1", "::1"}:
        raise ValueError("Only the approved staging origin or a loopback fixture is supported.")
    session = request(client, "/api/session")
    if not session.get("authenticated") or session.get("role") != "user":
        raise ValueError("Use the previously signed participant session.")
    audit = ctl(client, "audit")
    if (audit["releaseReceiptSha256"] != release_digest or audit["closed"]
            or audit["call_limit"] != 240 or audit["image_limit"] != 50 or audit["usd_limit"] != 5):
        raise ValueError("Active release and signed planning allowance do not match the holdout.")
    journal = Checkpoint(output / "checkpoint.json", {
        "session": digest(session["sessionId"].encode()), "origin": origin, "release": release_digest,
        "cards": audit["cardManifestSha256"], "holdout": frozen, "model": model, "previousModel": previous_model,
        **({"stepLimit":step_limit} if step_limit is not None else {})})
    if journal.data["active"]:
        old_case, old_arm = journal.data["active"]
        phases = ["brief", "revision"] if case_map[old_case].get("revision") else ["brief"]
        if all((output / old_case / old_arm / p / "grade.json").exists() for p in phases):
            journal.data["active"] = None
            journal.write()
    models = ctl(client, "models")
    save(output / "models.json", models)
    available = {m["model"] for m in models["models"]
                 if m["available"] and m["purpose"] == "text" and m.get("dispatchAllowed", True)}
    for case_id in cases:
        case = case_map[case_id]
        phases = ["brief", "revision"] if case.get("revision") else ["brief"]
        for arm in arms:
            folder = output / case_id / arm
            if all((folder / p / "grade.json").exists() for p in phases):
                continue
            active = [case_id, arm]
            if journal.data["active"] not in (None, active):
                raise ValueError("Finish the interrupted case and arm before resetting the active draft.")
            variant, cards, _ = ARMS[arm]
            selected_model = previous_model if arm == "B" else model
            if selected_model not in available:
                raise ValueError("The operator-selected text snapshot is unavailable.")
            selection = {"model": selected_model, "planningVariant": variant, "useVisualCards": cards}
            if step_limit is not None and arm not in {"A", "B"}:
                selection["stepLimit"] = min(step_limit, audit["max_steps"][variant])
            if ctl(client, "select", **selection) != selection:
                raise ValueError("Phase selector did not confirm the requested arm.")
            if not journal.data["active"]:
                def rotated(result):
                    if on_reset:
                        on_reset()
                    if result.get("sessionId") != session["sessionId"] or not result.get("authenticated"):
                        raise ValueError("Reset changed the signed participant identity.")
                    journal.data["active"] = active
                journal.dispatch(case_id + "-" + arm + "-reset", lambda: request(client, "/api/reset", {}), rotated)
            for phase in phases:
                dest = folder / phase
                if (dest / "grade.json").exists():
                    continue
                key = turn_key(frozen, case_id, arm, phase, selection, journal.data.get("campaign"))
                expected = ([e["id"] for e in case["endpoints"]] if phase == "brief" else case["revision"]["order"])
                grade = {"arm": arm, "case": case_id, "phase": phase, "selector": selection,
                         "expected": expected, "gapExpected": bool(case.get("gap")), "treatmentVerified": False}
                prior = None
                if phase == "revision":
                    previous_path = folder / "brief" / "plan.json"
                    if not previous_path.exists() or not read_json(previous_path)["slides"]:
                        grade["status"] = "unavailable-prior-draft"
                        save(dest / "grade.json", grade)
                        continue
                    prior = read_json(previous_path)
                before_path = dest / "before.json"
                if not before_path.exists():
                    before = ctl(client, "audit")
                    save(before_path, before)
                before = read_json(before_path)
                plan_path = dest / "plan.json"
                dispatch_return = dest / "returned.json"
                if not dispatch_return.exists():
                    if prior and not same_ids(prior, request(client, "/api/history")):
                        raise ValueError("The existing draft no longer matches the recorded initial turn.")
                    if ctl(client, "audit")["calls"] != before["calls"]:
                        raise ValueError("The signed ledger changed after the estimate. Reconcile before continuing.")
                    if arm != "A":
                        calls = selection.get("stepLimit", before["max_steps"][variant])
                        estimate = ctl(client, "estimate", model=selected_model, kind="text", calls=calls)
                        save(dest / "estimate.json", estimate)
                        if (not estimate["fits"] or before["calls"] + calls > max_calls
                                or before["committed_usd"] + estimate["maximumUsd"] > max_usd + 1e-10):
                            raise ValueError(f"{case_id}/{arm}/{phase} does not fit the remaining approved allowance.")
                    body = {"requestId": key, "message": case["brief"] if phase == "brief" else case["revision"]["message"]}
                    if phase == "brief":
                        body["settings"] = settings(case, "offline" if arm == "A" else "openai")
                    save(dest / "request.json", {"body":body, "draftBefore":draft_digest(request(client, "/api/history")),
                                                 "maxCalls":max_calls, "maxUsd":max_usd})
                    start = time.monotonic()
                    def returned(plan):
                        save(plan_path, plan)
                        save(dispatch_return, {"status": "returned", "latencyMs": round((time.monotonic()-start)*1000)})
                    def rejected(exc):
                        if exc.status in {400, 409, 422}:
                            save(dispatch_return, {"status": "rejected", "httpStatus": exc.status,
                                                   "latencyMs": round((time.monotonic()-start)*1000)})
                    try:
                        journal.dispatch(key, lambda: request(client, "/api/chat", body), returned, rejected)
                    except KnownRejection:
                        if not dispatch_return.exists():
                            raise  # Pre-dispatch access or rate-limit failure, outside selection quality.
                grade.update(read_json(dispatch_return))
                after = ctl(client, "audit")
                accounting = grade["usage"] = usage(before, after)
                save(dest / "after.json", after)
                if (after["calls"] > max_calls or after["committed_usd"] > max_usd + 1e-10
                        or after["selection"] != selection or accounting["calls"] < 0):
                    raise ValueError("Audit differs from the selected arm or approved allowance.")
                if plan_path.exists():
                    plan = read_json(plan_path)
                    if not plan.get("native_reuse") or not plan.get("evidence_mode"):
                        raise ValueError("Teams did not use the release-backed native route.")
                    artifact = None
                    if plan["slides"]:
                        if not same_ids(plan, request(client, "/api/history")):
                            raise ValueError("Current draft differs from the recorded plan.")
                        artifact = export(client, journal, dest, key, plan, originals)
                        if ctl(client, "audit")["calls"] != after["calls"]:
                            raise ValueError("Export changed planner usage.")
                    grade["score"] = score(case, fixture["editions"][case["edition"]], plan, phase, artifact,
                                           [r["id"] for r in prior["slides"]] if prior else None)
                    if arm == "A":
                        grade["treatmentVerified"] = not plan["model_used"] and accounting["calls"] == 0
                    else:
                        # Identical requests can be receipt-cached. Keep cached turns distinguishable.
                        model_trace = [step for step in plan.get("agentTrace", []) if step.get("origin") == "model"]
                        receipt_models = {a["call_id"]: a["model"] for a in after["attempts"]}
                        grade["treatmentVerified"] = bool(plan["model_used"] and model_trace and
                            all(a["model"] == selected_model for a in accounting["attempts"]) and
                            all(receipt_models.get(s.get("call")) == selected_model for s in model_trace) and
                            (accounting["calls"] or
                             accounting["cacheHits"] > 0 and all(s.get("cached") for s in model_trace)))
                        if arm in {"D", "E"}:
                            offered = grade["score"]["visualCardsOffered"]
                            grade["treatmentVerified"] &= (
                                offered == 0 if arm == "D" else isinstance(offered, int) and offered > 0)
                    grade["status"] = "scored" if grade["treatmentVerified"] else "treatment-unverified"
                save(dest / "grade.json", grade)
                summarize(output)
            journal.data["active"] = None
            journal.write()
    return summarize(output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--holdout", type=Path, default=HOLDOUT)
    parser.add_argument("--verify-only", action="store_true", help="Verify original pages, chart data and eligibility offline")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--originals", type=Path, required=True)
    parser.add_argument("--model")
    parser.add_argument("--previous-model", default=MINI)
    parser.add_argument("--step-limit", type=int)
    parser.add_argument("--cases", help="Comma-separated holdout IDs")
    parser.add_argument("--arms", help="Comma-separated arms A through E")
    parser.add_argument("--max-calls", type=int)
    parser.add_argument("--max-usd", type=float)
    opts = parser.parse_args()
    if opts.verify_only:
        fixture, release = preflight(opts.holdout, opts.originals)
        print(json.dumps({"release":release, "holdout":digest(opts.holdout.read_bytes().replace(b"\r\n", b"\n")),
                          "cases":{r["id"]:len(r["endpoints"]) for r in fixture["cases"]}}))
        return
    for arg in ("output", "model", "cases", "arms", "max_calls", "max_usd"):
        if getattr(opts, arg) is None:
            parser.error("--" + arg.replace("_","-") + " is required for a live evaluation")
    cookie_path = Path(os.environ["AMR_PHASE_COOKIE_PATH"])
    with httpx.Client(base_url=ORIGIN, headers={"Origin": ORIGIN,
                      "X-AMR-Evaluation": os.environ["PPT_AGENT_EVALUATION_TOKEN"]},
                      timeout=httpx.Timeout(210, connect=15), follow_redirects=False, trust_env=False) as client:
        client.cookies.set(COOKIE, cookie_path.read_text(encoding="ascii").strip(),
                           domain=urlsplit(ORIGIN).hostname, path="/")
        def persist_cookie():
            token = client.cookies.get(COOKIE)
            if not token:
                raise ValueError("Signed session did not return its rotated cookie.")
            cookie_path.write_text(token, encoding="ascii")
        params = vars(opts)
        params.pop("verify_only")
        params.update(cases=opts.cases.split(","), arms=opts.arms.split(","), on_reset=persist_cookie)
        result = run(client, **params)
        print(json.dumps(result, indent=2, ensure_ascii=True))


if __name__ == "__main__":
    main()
