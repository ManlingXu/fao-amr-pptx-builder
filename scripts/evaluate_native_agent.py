"""Frozen offline/staging comparison through the current Studio session workflow."""
import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time
from urllib.parse import urlsplit

import httpx
from pptx import Presentation

from presentation_search.agent_provider import BILLION, MINI as PLANNER, NANO as VISION
from presentation_search.evaluation_continuation import RECEIPT_SHA256
from scripts.exercise_native_teams_http import verify


ROOT = Path(__file__).resolve().parents[1]
BRIEFS = ROOT / "examples/corpus_release/integrated-holdouts.json"
CONTINUATION_RECEIPT = ROOT / "examples/corpus_release/staging-continuation.json"
FILES = {"pptx":"brief.pptx", "sources":"source-report.json", "qa":"qa-report.json"}
INTENT = "fao-internal-noncommercial-demo"


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", dir=path.parent, encoding="utf-8", delete=False) as handle:
        json.dump(data, handle, ensure_ascii=False, indent=2)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(handle.name, path)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def canonical_digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()


def cases():
    return json.loads(BRIEFS.read_bytes())["cases"]


def settings(case, model):
    return {"count":case["count"], "language":case["language"], "audience":case["audience"],
            "mode":"compilation", "model":model, "template":"original"}


def assess(case, plan):
    pages = [f"{row['source_id']}:{row['page']}" for row in plan["slides"]]
    allowed = set(pages)
    hits = [group for group, labels in case["labels"].items() if allowed.intersection(labels)]
    return {"pages":pages, "groupsHit":hits, "groupsMissing":[g for g in case["labels"] if g not in hits],
            "requestedCountMet":len(pages) + int(bool(plan.get("cover"))) == case["count"],
            "distinctOriginals":len(pages) == len(set(pages)), "exportableSources":len(pages),
            "plannedSourceCount":len(plan.get("storyline", []))}


def checked_origin(value):
    uri = urlsplit(value)
    local = uri.hostname in {"localhost","127.0.0.1","::1"}
    if (not uri.hostname or uri.username is not None or uri.password is not None or uri.query or uri.fragment
            or uri.path not in ("","/") or uri.scheme not in ({"http","https"} if local else {"https"})):
        raise ValueError("Supply the approved HTTPS origin, or an HTTP loopback fixture.")
    return f"{uri.scheme}://{uri.netloc}"


class Journal:
    """Persist dispatch intent before a request. Uncertain paid operations require operator reconciliation."""
    def __init__(self, directory, origin):
        self.path = directory / "staging-journal.json"
        self.data = json.loads(self.path.read_bytes()) if self.path.is_file() else {
            "origin":origin, "briefsSha256":digest(BRIEFS), "steps":{}}
        if self.data["origin"] != origin or self.data["briefsSha256"] != digest(BRIEFS):
            raise ValueError("The evaluation origin or frozen holdouts changed.")

    def once(self, name, request):
        steps = self.data["steps"]
        if name in steps:
            if steps[name]["status"] != "complete":
                raise ValueError(f"{name} has an uncertain dispatch. Reconcile the server audit before further work.")
            return steps[name]["result"]
        steps[name] = {"status":"dispatching"}
        save(self.path, self.data)
        start = time.monotonic()
        result = request()
        steps[name] = {"status":"complete", "milliseconds":round(1000*(time.monotonic()-start)), "result":result}
        save(self.path, self.data)
        return result


def check_artifact(folder, plan, originals):
    if not __debug__:
        raise ValueError("Native artifact verification requires enabled Python assertions.")
    for row in json.loads((folder/FILES["sources"]).read_bytes()):
        if row.get("kind") == "source_slide":
            source = row.get("source_id","")
            if (not re.fullmatch(r"[a-zA-Z0-9._-]{1,200}", source)
                    or (originals/(source+".pptx")).resolve().parent != originals.resolve()):
                raise ValueError("Unsupported source identifier in the release report.")
    proof = verify(folder, plan, [originals])
    return {"pptxSha256":digest(folder/FILES["pptx"]), "nativePages":proof["native_pages"],
            "nativeObjects":proof["source_content_verified"], "slideCount":proof["slides"],
            "coverRTL":proof["cover_rtl"], "layout":proof["layout"], "designs":proof["template_designs"],
            "warnings":proof["warnings"]}


def baseline(args):
    from presentation_search.studio_service import StudioService
    release = args.release.resolve()
    receipt = json.loads((release/"receipt.json").read_bytes())
    os.environ.update(PPT_STUDIO_USE_CONTEXT=INTENT, PPT_STUDIO_REUSE_COVERAGE=str(release/"coverage.json"),
                      PPT_STUDIO_SEMANTIC_MODEL=str(release/"semantic.json"))
    os.environ.pop("PPT_STUDIO_PUBLIC_CATALOGUE", None)
    out = args.out / "baseline"
    out.mkdir(parents=True, exist_ok=True)
    report = {"briefsSha256":digest(BRIEFS), "releaseReceiptSha256":canonical_digest(receipt),
              "releaseReceiptFileSha256":digest(release/"receipt.json"),
              "releaseTotals":receipt["totals"], "model":"offline", "providerCalls":0, "cases":{}}
    for case in cases():
        name = case["id"]
        with tempfile.TemporaryDirectory(dir=out) as temp:
            service = StudioService(release, Path(temp), evidence_manifest=release/"search.sqlite",
                                    originals_dir=args.originals.resolve(), evidence_catalogue=release/"verified.csv")
            state = service.new_session()
            results = report["cases"][name] = {}
            for phase in ("brief","revision"):
                folder = out / name / phase
                started = time.monotonic()
                plan = service.turn(state, case[phase], settings(case,"offline") if phase == "brief" else {})
                save(folder/"plan.json", plan)
                result = results[phase] = assess(case, plan)
                result["reasoningMilliseconds"] = round(1000*(time.monotonic()-started))
                if state.selected:
                    service._generate(state, None, case["language"] == "zh")
                    version = state.versions[-1]
                    for file in FILES.values():
                        shutil.copyfile(service.output_dir/version["id"]/file, folder/file)
                    result["originalDesign"] = check_artifact(folder, plan, args.originals)
                else:
                    result["gap"] = "No selected original passed native reuse for this brief."
                result["warnings"] = plan["warnings"]
                save(out/"results.json", report)
                print(f"{name}/{phase}: {len(result['groupsHit'])}/{len(case['labels'])} evidence groups, "
                      f"{len(plan['slides'])} source pages", flush=True)


SAFE_DETAILS = frozenset({
    "A model selection must use distinct issued candidate keys within the requested count.",
    "Unexpected action from the planning model.", "The plan did not identify its coverage status.",
    "The model did not finalize a source-grounded plan.", "Invalid slide search query.",
    "Unknown original page candidate.", "Explicit pinned selections must be changed by the presenter.",
    "The Responses attempt did not produce a usable function call.",
    "This message is outside the approved evaluation or remaining personal allowance.",
    "This approved brief or revision already ran.", "This evaluation scope is inactive.",
    "The evaluation's call, image or USD allowance is exhausted.",
    "The local engine could not finish this operation. Check the source files or model configuration.",
})


class EvaluationHTTPError(ValueError):
    def __init__(self, path, status, detail=None):
        self.status = status
        safe = detail if isinstance(detail, str) and detail in SAFE_DETAILS else None
        super().__init__(f"{path} returned HTTP {status}" + (f" ({safe})" if safe else ""))


class Remote:
    def __init__(self, client, token, release, save_cookie=None, *, continuation=None):
        self.client, self.token, self.release = client, token, release
        self.save_cookie = save_cookie
        self.continuation = continuation

    def request(self, path, *, body=None, binary=False):
        # A response cannot choose a credentialed destination. All downloads
        # must also stay in the current front door's fixed session routes.
        if not re.fullmatch(r"/api/(?:session|login|reset|history|chat|export|preview/deck\.pptx|evaluation/(?:challenge|activate|card|audit|close)|files/v-[a-f0-9]{14}/(?:brief\.pptx|source-report\.json|qa-report\.json))", path):
            raise ValueError("Unexpected evaluation route.")
        if self.continuation and path == "/api/evaluation/card":
            raise ValueError("Planning continuation has no image allowance.")
        headers = {"X-AMR-Evaluation":self.token} if path.startswith("/api/evaluation/") else {}
        response = self.client.request("GET" if body is None else "POST", path, json=body, headers=headers)
        if response.status_code != 200:
            detail = None
            if len(response.content) < 4096:
                try:
                    error = response.json()
                    detail = error.get("detail") if isinstance(error, dict) else None
                except (ValueError, UnicodeError):
                    pass
            raise EvaluationHTTPError(path.split("/files/")[0], response.status_code, detail)
        if self.save_cookie and path in {"/api/login","/api/reset"}:
            cookie = self.client.cookies.get("ppt_studio_session")
            if not cookie:
                raise ValueError("The participant session cookie is missing.")
            self.save_cookie(cookie)
        return response.content if binary else response.json()

    def audit(self):
        audit = self.request("/api/evaluation/audit", body={})
        return self.check_audit(audit)

    def check_audit(self, audit):
        if audit.get("releaseReceiptSha256") != self.release:
            raise ValueError("Staging release receipt differs from the offline baseline.")
        if (audit.get("call_limit") != 36 or audit.get("usd_limit") != 3 or not 0 <= audit["calls"] <= 36
                or not 0 <= audit["cost_usd"] <= audit["committed_usd"] <= 3):
            raise ValueError("The server's shared call or USD ceiling does not match this evaluation.")
        if self.continuation:
            prior = self.continuation
            expected = {"receiptSha256":prior["receiptSha256"], "calls":15, "imageCalls":12, "costNanousd":13_571_550}
            old, attempts = prior["audit"]["attempts"], audit["attempts"]
            if (audit.get("carryIn") != expected or len(attempts) != audit["calls"] or len(attempts) < 15
                    or round(audit["cost_usd"]*BILLION) < expected["costNanousd"]
                    or any(any(new.get(k) != v for k,v in previous.items()) for previous,new in zip(old,attempts))):
                raise ValueError("The server carry-in differs from the closed evaluation.")
            if (any(r.get("model") != PLANNER for r in attempts[15:]) or
                    len({r.get("call_id") for r in attempts}) != len(attempts)):
                raise ValueError("Unexpected non-planning or duplicate provider attempt in the continuation.")
            known_cost = sum(round(r["cost_usd"]*BILLION) for r in attempts if r["cost_usd"] is not None)
            reserves = sum(round(r["reserved_usd"]*BILLION) for r in attempts if r["cost_usd"] is None)
            if known_cost != round(audit["cost_usd"]*BILLION) or known_cost+reserves != round(audit["committed_usd"]*BILLION):
                raise ValueError("The continuation totals do not reconcile with the individual receipts.")
        return audit


def session_tag(session):
    if not session.get("authenticated") or session.get("role") != "user" or not session.get("sessionId"):
        raise ValueError("The signed-in evaluation participant session is unavailable.")
    return hashlib.sha256(session["sessionId"].encode()).hexdigest()


def paid_request(remote, journal, name, path, body):
    def dispatch():
        before = remote.audit()
        if remote.continuation:
            check_checkpoint(journal, before)
        if before["calls"] >= 36 or before["committed_usd"] >= 3:
            return {"error":"Shared budget exhausted.", "auditBefore":before, "auditAfter":before}
        try:
            response = {"response":remote.request(path, body=body)}
        except EvaluationHTTPError as exc:
            # A definitive scoped refusal gets recorded once. A transport or upstream
            # failure stays uncertain, as the provider may already have seen the request.
            if exc.status not in {400, 409, 422, 429}:
                journal.data["steps"][name].update(error=str(exc), auditBefore=before)
                save(journal.path, journal.data)
                raise
            response = {"error":str(exc)}
        except httpx.TransportError as exc:
            journal.data["steps"][name].update(error=type(exc).__name__, auditBefore=before)
            save(journal.path, journal.data)
            raise
        return {**response, "auditBefore":before, "auditAfter":remote.audit()}
    return journal.once(name, dispatch)


def check_checkpoint(journal, audit):
    previous = [s["result"]["auditAfter"] for s in journal.data["steps"].values()
                if s["status"] == "complete" and "auditAfter" in s["result"]]
    if previous:
        expected = previous[-1]
        if any(audit[k] != expected[k] for k in ("attempts","calls","cost_usd","committed_usd")):
            raise ValueError("The continuation ledger changed outside the authenticated checkpoint.")
    elif audit["calls"] != 15:
        raise ValueError("A fresh continuation requires exactly the 15 previously settled attempts.")


def revision_order(case, result):
    targets = {"ethics-en":(("access",),("community",)), "hub-zh":(("focus","coordination"),("partners",)),
               "stewardship-ar":(("goals",),("implementation",))}
    first, last = targets[case["id"]]
    pages = result["pages"]
    return bool(len(pages) >= 2 and any(pages[0] in case["labels"][g] for g in first)
                and any(pages[-1] in case["labels"][g] for g in last)
                and (case["id"] != "stewardship-ar" or set(pages[1:-1]).intersection(case["labels"]["system"])))


def download_export(remote, version, folder):
    key = version["id"]
    if not re.fullmatch(r"v-[a-f0-9]{14}", key):
        raise ValueError("Invalid version returned by the session.")
    folder.mkdir(parents=True, exist_ok=True)
    for kind, file in FILES.items():
        path = f"/api/files/{key}/{file}"
        if version["files"].get(kind) != path:
            raise ValueError("Version file is outside the returned session version.")
        (folder/file).write_bytes(remote.request(path, binary=True))


def artifacts(remote, plan, folder, originals, *, styled):
    results = {}
    ids = [row["id"] for row in plan["slides"]]
    for design in (["original","nsa"] if styled else ["original"]):
        previous = remote.audit()
        exported = remote.request("/api/export", body={"settings":{"template":design}})
        version = exported["versions"][-1]
        if [row["id"] for row in exported["slides"]] != ids or version["template"] != design:
            raise ValueError("Export changed the selected slide order or requested design.")
        dest = folder/design
        download_export(remote, version, dest)
        proof = check_artifact(dest, exported, originals)
        slide_layout = Presentation(dest/FILES["pptx"]).slides[0].slide_layout.name
        if design == "nsa" and (len(proof["designs"]) != proof["slideCount"] or
                proof["designs"][0].get("status") != "adapted" or proof["designs"][0].get("layout") != slide_layout):
            raise ValueError("The exported cover did not receive the selected NSA layout.")
        preview = remote.request("/api/preview/deck.pptx", binary=True)
        (dest/"preview.pptx").write_bytes(preview)
        slides = list(Presentation(dest/"preview.pptx").slides)
        if len(slides) != len(ids)+1 or any(pid not in slide.notes_slide.notes_text_frame.text
                                             for pid, slide in zip(ids, slides[1:], strict=True)):
            raise ValueError("The preview differs from the accepted page sequence.")
        if slides[0].slide_layout.name != slide_layout:
            raise ValueError("The preview cover layout differs from the exported design.")
        # The same verifier must also pass on the separately generated preview file.
        with tempfile.TemporaryDirectory(dir=dest) as scratch:
            preview_check = Path(scratch)
            shutil.copyfile(dest/"preview.pptx", preview_check/FILES["pptx"])
            for name in (FILES["sources"], FILES["qa"]):
                shutil.copyfile(dest/name, preview_check/name)
            preview_proof = check_artifact(preview_check, exported, originals)
        after = remote.audit()
        if after["calls"] != previous["calls"] or after["cost_usd"] != previous["cost_usd"]:
            raise ValueError("Preview or template-only export consumed a provider call.")
        results[design] = {**proof, "previewSha256":preview_proof["pptxSha256"],
                           "previewVerifiedSourcePages":preview_proof["nativePages"], "newModelCalls":0}
    return results


def browser_review(remote, folder, count):
    # Pass the current cookie through the child's private input pipe. Neither
    # the operator token nor the participant password enters the child process.
    permitted = {"PATH","SYSTEMROOT","WINDIR","TEMP","TMP","TMPDIR","HOME","USERPROFILE","LOCALAPPDATA",
                 "PROGRAMFILES","PROGRAMFILES(X86)","PROGRAMDATA","APPDATA","PLAYWRIGHT_CORE","CHROMIUM_EXECUTABLE",
                 "NODE_PATH","PLAYWRIGHT_BROWSERS_PATH","LD_LIBRARY_PATH","LANG"}
    env = {k:v for k,v in os.environ.items() if k.upper() in permitted}
    before = remote.audit()
    request = {"origin":str(remote.client.base_url).rstrip("/"),
               "cookie":remote.client.cookies.get("ppt_studio_session"), "count":count, "directory":str(folder.resolve())}
    outcome = subprocess.run(["node", str(ROOT/"scripts/inspect_evaluated_teams.cjs")],
                             input=json.dumps(request), text=True, capture_output=True, timeout=250, env=env)
    if outcome.returncode:
        raise ValueError("Read-only browser preview did not complete.")
    if remote.audit()["calls"] != before["calls"]:
        raise ValueError("Browser read-only review consumed a provider call.")
    return json.loads((folder/"browser.json").read_bytes())


def phase_usage(entry):
    before, after = entry["auditBefore"], entry["auditAfter"]
    return {"callsBefore":before["calls"], "callsAfter":after["calls"],
            "committedUSDBefore":before["committed_usd"], "committedUSDAfter":after["committed_usd"],
            "costNanousd":round(after["cost_usd"]*BILLION)-round(before["cost_usd"]*BILLION),
            "providerAttempts":after["attempts"][before["calls"] : after["calls"]]}


def load_continuation(directory, baseline_report):
    receipt = json.loads(CONTINUATION_RECEIPT.read_bytes())
    report_file, journal_file = directory/"staging"/"results.json", directory/"staging-journal.json"
    original = json.loads(report_file.read_bytes())
    journal = json.loads(journal_file.read_bytes())
    settled = json.loads((directory/"grant-settled.json").read_bytes())
    steps = journal["steps"]
    audit = original["audit"]
    cards = audit["knowledgeCards"]
    attempts = []
    for row in audit["attempts"]:
        attempt = dict(row)
        attempt["costNanousd"] = round(attempt.pop("cost_usd") * BILLION)
        attempt["reservedNanousd"] = round(attempt.pop("reserved_usd") * BILLION)
        attempts.append(attempt)
    if (canonical_digest(receipt) != RECEIPT_SHA256
            or original["briefsSha256"] != journal["briefsSha256"] or original["briefsSha256"] != baseline_report["briefsSha256"]
            or receipt["holdoutsSha256"] != canonical_digest(json.loads(BRIEFS.read_bytes()))
            or original["releaseReceiptSha256"] != receipt["releaseReceiptSha256"]
            or receipt["releaseReceiptSha256"] != baseline_report["releaseReceiptSha256"]
            or not journal.get("owner") or any(s["status"] != "complete" for s in steps.values())
            or steps["close"]["result"] != audit or not settled.get("closed") or settled["personalRequests"] != 0
            or settled.get("originalReceipt") != "staging/results.json"
            or attempts != receipt["attempts"] or len(attempts) != audit["calls"] or audit["calls"] != 15
            or sum(r["model"] == VISION for r in attempts) != 12 or sum(r["model"] == PLANNER for r in attempts) != 3
            or receipt["costNanousd"] != 13_571_550 or round(audit["cost_usd"] * BILLION) != 13_571_550
            or audit["committed_usd"] != audit["cost_usd"] or len(original["cards"]) != 12
            or receipt["observationCount"] != len(cards) or len(cards) != 6
            or canonical_digest(cards) != receipt["observationsSha256"]
            or len({canonical_digest(c["locator"]) for c in cards}) != len(cards)
            or not all(c["status"] == "model-observed-unreviewed" and c["visualAnnotation"] for c in cards)):
        raise ValueError("The first run, settlement or frozen release differs from the reviewed continuation receipt.")
    phases = {}
    for case in cases():
        key = case["id"]
        row = original["cases"][key]
        entry = steps[key+"-brief"]["result"]
        usage = phase_usage(entry)
        if (row["brief"].get("error") != "/api/chat returned HTTP 400" or entry.get("error") != row["brief"]["error"]
                or steps.get(key+"-revision") or row["revision"].get("error") != "No approved initial plan for revision."
                or len(usage["providerAttempts"]) != 1 or usage["providerAttempts"][0]["http_status"] != 200):
            raise ValueError("The first-run planning checkpoints differ from the approved continuation.")
        phases[key] = {"brief":{"status":"failed", **row["brief"], **usage},
                       "revision":{"status":"notAttempted", **row["revision"]}}
    return {"receiptSha256":RECEIPT_SHA256, "audit":audit,
            "firstRun":{"resultsSha256":digest(report_file),"journalSha256":digest(journal_file),
                        "requestedCards":12,"completedCards":len(cards),"localCardRejections":sum("error" in c for c in original["cards"]),
                        "phases":phases,"personalRequests":settled["personalRequests"],"personalGrantRetired":True}}


def activate_evaluation(remote, prior, signer, owner):
    body = {}
    if prior:
        from scripts.continuation_grant import sign_once
        challenge = remote.request("/api/evaluation/challenge", body={})
        if challenge.get("receiptSha256") != prior["receiptSha256"] or challenge.get("session") != owner:
            raise ValueError("The continuation challenge differs from the signed-in owner or reviewed receipt.")
        body = {"receiptSha256":prior["receiptSha256"], "signature":sign_once(challenge, signer),
                "knowledgeCards":prior["audit"]["knowledgeCards"]}
    response = remote.request("/api/evaluation/activate", body=body)
    if response.get("active") is not True:
        raise ValueError("Activation did not confirm the authenticated evaluation.")
    return {"active":True}


def run_evaluation(remote, journal, baseline_report, originals, out, *, browser=False, continuation=None):
    report_dir = out if continuation else out/"staging"
    report_file = report_dir/"results.json"
    report = json.loads(report_file.read_bytes()) if report_file.exists() else {
        "briefsSha256":digest(BRIEFS), "releaseReceiptSha256":baseline_report["releaseReceiptSha256"],
        "criteria":{"coverage":"compare matched held-out label groups on editable pages against the offline run",
                    "improvement":"increase aggregate matched groups with no case/phase losing a group count",
                    "revision":"satisfy requested first and final groups, and the middle administration group in Arabic",
                    "export":"retain selected order, native objects, source hashes and notes in exports and previews",
                    "budget":"at most 36 provider calls and USD 3 committed, with zero style/preview calls"},
        "cases":{}, "cards":[]}
    if continuation:
        prior = continuation["firstRun"]
        report.update(mode="planning-continuation", firstRun=prior, carryInReceiptSha256=continuation["receiptSha256"],
                      cardsSummary={"requested":prior["requestedCards"],"completed":prior["completedCards"],
                                    "newImageCalls":0, "source":"first authenticated close"})
        save(report_file, report)
    for number in ([] if continuation else range(1,13)):
        entry = paid_request(remote, journal, f"card-{number}", "/api/evaluation/card", {})
        card = entry.get("response") or {"error":entry["error"]}
        if len(report["cards"]) < number:
            report["cards"].append(card)
            save(report_file, report)
        if card.get("cached", 0) + card.get("calls", 0) == 12 or card.get("error") == "Shared budget exhausted.":
            break
    for case in cases():
        key = case["id"]
        rows = report["cases"].setdefault(key, {})
        if rows.get("complete"):
            continue
        def reset():
            state = remote.request("/api/reset", body={})
            journal.data["owner"] = session_tag(state)
            if not state.get("nativeAgent"):
                raise ValueError("The evaluation owner did not survive session reset.")
            return {"active":True}
        if not report.get("stoppedAt"):
            journal.once(key+"-reset", reset)
        for phase in ("brief","revision"):
            if phase in rows:
                continue
            baseline_phase = baseline_report["cases"][key][phase]
            baseline_hits = baseline_phase["groupsHit"]
            if report.get("stoppedAt"):
                rows[phase] = {"status":"notAttempted", "baselineGroupsHit":baseline_hits,
                               "reason":"The continuation stopped at "+report["stoppedAt"]+"."}
                continue
            if phase == "revision" and "error" in rows["brief"]:
                rows[phase] = {"error":"No approved initial plan for revision."}
                continue
            folder = report_dir/key/phase
            message = {"message":case[phase]}
            if phase == "brief":
                message["settings"] = settings(case,"openai")
            step = key+"-"+phase
            entry = paid_request(remote, journal, step, "/api/chat", message)
            if "error" in entry:
                rows[phase] = {"status":"failed","error":entry["error"],"baselineGroupsHit":baseline_hits}
            else:
                plan = entry["response"]
                save(folder/"plan.json", plan)
                score = assess(case, plan)
                score.update(agentTrace=plan.get("agentTrace", []), modelUsed=plan.get("model_used",False),
                             warnings=plan.get("warnings",[]))
                if phase == "revision":
                    score["requestedOrderMet"] = revision_order(case, score)
                score["baselineGroupsHit"] = baseline_hits
                score["groupDelta"] = len(score["groupsHit"]) - len(score["baselineGroupsHit"])
                score["groupsGained"] = [g for g in score["groupsHit"] if g not in baseline_hits]
                score["groupsLost"] = [g for g in baseline_hits if g not in score["groupsHit"]]
                if plan.get("slides"):
                    try:
                        score["exports"] = artifacts(remote, plan, folder, originals, styled=phase == "revision")
                    except (AssertionError, KeyError, ValueError, OSError) as exc:
                        score["artifactError"] = f"{type(exc).__name__}: {str(exc)[:240]}"
                    if browser and phase == "revision":
                        try:
                            score["browser"] = browser_review(remote, folder, len(plan["slides"])+1)
                        except (ValueError, OSError, subprocess.SubprocessError) as exc:
                            score["browserError"] = type(exc).__name__
                else:
                    score["gap"] = "No original passed native reuse for this plan."
                rows[phase] = score
            score = rows[phase]
            score.update(phase_usage(entry), toolTurnMilliseconds=journal.data["steps"][step]["milliseconds"])
            if continuation:
                trace = score.get("agentTrace", [])
                issued = [r.get("call") for r in trace if isinstance(r,dict) and not r.get("cached")]
                attempts = score["providerAttempts"]
                complete = (score.get("modelUsed") and 1 <= len(attempts) <= 2 and issued == [a["call_id"] for a in attempts]
                            and all(a["status"]=="completed" and a.get("http_status")==200 and a.get("cost_usd") is not None
                                    for a in attempts) and score.get("exports") and not score.get("artifactError"))
                score["status"] = "completed" if complete else "failed"
                if not complete:
                    if "error" not in score and "artifactError" not in score and "gap" not in score:
                        score["error"] = "The model trace and settled planning receipts could not be reconciled."
                    report["stoppedAt"] = step
            save(report_file, report)
        rows["complete"] = True
        if continuation:
            for phase in ("brief","revision"):
                base = baseline_report["cases"][key][phase]
                comparison = {k:base[k] for k in ("pages","groupsHit","groupsMissing","requestedCountMet","exportableSources") if k in base}
                if phase == "revision" and "pages" in base:
                    comparison["requestedOrderMet"] = revision_order(case, base)
                rows[phase]["offlineBaseline"] = comparison
        save(report_file, report)
    if continuation:
        check_checkpoint(journal, remote.audit())
    close_body = {"allowPersonal":not bool(report.get("stoppedAt"))} if continuation else {}
    report["audit"] = remote.check_audit(journal.once("close", lambda: remote.request("/api/evaluation/close", body=close_body)))
    phases = [report["cases"][c["id"]][stage] for c in cases() for stage in ("brief","revision")]
    lab = [r.get("groupDelta",0) for r in phases]
    report["acceptance"] = {
        "allSixModelTurns":all(r.get("modelUsed") and r.get("agentTrace") for r in phases),
        "evidenceImproved":all("groupDelta" in r for r in phases) and sum(lab)>0 and min(lab)>=0,
        "allRevisionOrdersMet":all(report["cases"][c["id"]]["revision"].get("requestedOrderMet",False) for c in cases()),
        "allCountsMet":all(r.get("requestedCountMet",False) for r in phases),
        "allArtifactsVerified":all("exports" in r and "artifactError" not in r for r in phases),
        "twelveVisualCards":any(c.get("calls",0)+c.get("cached",0)==12 for c in report["cards"]),
        "withinSharedBudget":report["audit"]["calls"]<=36 and report["audit"]["committed_usd"]<=3}
    report["passed"] = all(report["acceptance"].values())
    if browser:
        report["acceptance"]["allBrowserPreviews"] = all(
            "browser" in report["cases"][c["id"]]["revision"] for c in cases())
        report["passed"] = all(report["acceptance"].values())
    if continuation:
        check_checkpoint(journal, report["audit"])
        if canonical_digest(report["audit"].get("knowledgeCards",[])) != canonical_digest(continuation["audit"]["knowledgeCards"]):
            raise ValueError("The six retained visual card annotations changed during planning continuation.")
        report["acceptance"]["twelveVisualCards"] = report["cardsSummary"]["completed"] == 12
        report["acceptance"]["allPlanningReceiptsReconciled"] = all(r["status"] == "completed" for r in phases)
        report["planningPassed"] = all(v for k,v in report["acceptance"].items() if k != "twelveVisualCards")
        report["passed"] = all(report["acceptance"].values())
        report["personalEligibility"] = report["audit"]["personalTrial"]
        report["personalOfferRequested"] = close_body["allowPersonal"]
        if not close_body["allowPersonal"] and report["personalEligibility"].get("available"):
            raise ValueError("The closing audit unexpectedly offered personal access after an operational failure.")
        report["continuationUsage"] = {"calls":report["audit"]["calls"]-15, "imageCalls":0,
                                       "costNanousd":round(report["audit"]["cost_usd"]*BILLION)-13_571_550}
    save(report_file, report)
    return report


@contextmanager
def operator_lock(directory):
    directory.mkdir(parents=True, exist_ok=True)
    with (directory/".evaluation.lock").open("a+b") as lock:
        lock.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield  # Closing the descriptor releases the lock, including on process exit.


def staging(args):
    with operator_lock(args.out):
        return _staging(args)


def dpapi(data, *, decrypt=False):
    """Protect the rotating bearer cookie for this Windows user without logging or saving plaintext."""
    import ctypes
    from ctypes import wintypes
    class Blob(ctypes.Structure):
        _fields_ = [("length",wintypes.DWORD),("data",ctypes.c_void_p)]
    source = ctypes.create_string_buffer(data)
    incoming, outgoing = Blob(len(data), ctypes.cast(source, ctypes.c_void_p)), Blob()
    crypt = ctypes.WinDLL("crypt32", use_last_error=True)
    transform = crypt.CryptUnprotectData if decrypt else crypt.CryptProtectData
    if not transform(ctypes.byref(incoming), None, None, None, None, 1, ctypes.byref(outgoing)):
        raise ValueError("The Windows evaluation session credential could not be protected or recovered.")
    try:
        return ctypes.string_at(outgoing.data, outgoing.length)
    finally:
        free = ctypes.WinDLL("kernel32").LocalFree
        free.argtypes = [ctypes.c_void_p]
        free(outgoing.data)


def cookie_cache(path, *, enabled):
    """Choose storage before login. An unavailable Windows user profile leaves the cookie in memory."""
    if enabled:
        try:
            probe = b"evaluation-session-preflight"
            enabled = dpapi(dpapi(probe), decrypt=True) == probe
        except (ValueError, OSError):
            enabled = False
    if not enabled:
        return None, lambda: None
    def store(cookie):
        nonlocal enabled
        if not enabled:
            return
        try:
            protected = dpapi(cookie.encode())
        except (ValueError, OSError):
            # A user profile can be unloaded after preflight. The HTTP session
            # still owns the rotated cookie; never save it in clear text.
            enabled = False
            path.unlink(missing_ok=True)
            return
        with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as handle:
            handle.write(protected)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(handle.name, path)
    def recover():
        return dpapi(path.read_bytes(), decrypt=True).decode() if enabled and path.exists() else None
    return store, recover


def _staging(args):
    baseline_report = json.loads((args.out/"baseline"/"results.json").read_bytes())
    if baseline_report["briefsSha256"] != digest(BRIEFS) or any(
            "revision" not in baseline_report["cases"].get(c["id"], {}) for c in cases()):
        raise ValueError("Complete the offline baseline for the frozen holdouts first.")
    continuing = getattr(args, "mode", None) == "continuation"
    prior = load_continuation(args.out, baseline_report) if continuing else None
    directory = args.out/"planning-continuation" if continuing else args.out
    journal = Journal(directory, args.url)
    if prior:
        if journal.data.get("carryInReceiptSha256",prior["receiptSha256"]) != prior["receiptSha256"]:
            raise ValueError("The continuation journal refers to a different carry-in receipt.")
        journal.data["carryInReceiptSha256"] = prior["receiptSha256"]
        if "activate" not in journal.data["steps"] and not args.signer.is_file():
            raise ValueError("The single-use continuation signing key is unavailable.")
    if journal.data["steps"].get("close", {}).get("status") == "complete":
        raise ValueError("This evaluation already closed. No further dispatch is authorized.")
    if any(v["status"] != "complete" for v in journal.data["steps"].values()):
        raise ValueError("An earlier dispatch is uncertain. This runner will not replay it.")
    token = os.environ.get("PPT_AGENT_EVALUATION_TOKEN")
    if not token:
        raise ValueError("Set the operator evaluation token in the environment.")
    cache = directory/".evaluation-session.dpapi"
    save_cookie, recover_cookie = cookie_cache(cache, enabled=os.name == "nt" and not args.memory_session)
    with httpx.Client(base_url=args.url, trust_env=False, follow_redirects=False,
                      timeout=httpx.Timeout(185,connect=15)) as client:
        remote = Remote(client, token, baseline_report["releaseReceiptSha256"], save_cookie, continuation=prior)
        if journal.data["steps"]:
            cookie = os.environ.get("PPT_EVAL_SESSION_COOKIE") or recover_cookie()
            if not cookie:
                raise ValueError("Resume requires the same current participant cookie.")
            host = urlsplit(args.url).hostname
            client.cookies.set("ppt_studio_session", cookie, domain="localhost.local" if host=="localhost" else host)
            session = remote.request("/api/session")
            if session_tag(session) != journal.data["owner"] or ("activate" in journal.data["steps"] and not session.get("nativeAgent")):
                raise ValueError("Evaluation session was lost. Automatic reactivation is disabled.")
        else:
            password = os.environ.get("PPT_STUDIO_USER_PASSWORD")
            if not password:
                raise ValueError("Set the participant password in the environment.")
            def login():
                session = remote.request("/api/login", body={"role":"user","password":password})
                journal.data["owner"] = session_tag(session)
                return {"authenticated":True}
            journal.once("login", login)
        journal.once("activate", lambda: activate_evaluation(remote, prior, getattr(args,"signer",None), journal.data["owner"]))
        audit = remote.audit()
        if continuing:
            check_checkpoint(journal, audit)
        result = run_evaluation(remote, journal, baseline_report, args.originals, directory,
                                browser=args.browser, continuation=prior)
        cache.unlink(missing_ok=True)
        print(json.dumps({"passed":result["passed"], "planningPassed":result.get("planningPassed"), "acceptance":result["acceptance"],
                          "calls":result["audit"]["calls"], "costUSD":result["audit"]["cost_usd"]}), flush=True)
        return result["passed"]


def parser():
    cli = argparse.ArgumentParser(description=__doc__)
    subs = cli.add_subparsers(dest="mode", required=True)
    local = subs.add_parser("baseline")
    local.add_argument("--release", required=True, type=Path)
    remote = subs.add_parser("staging")
    continuation = subs.add_parser("continuation", help="Run the six approved planning turns against the settled carry-in.")
    continuation.add_argument("--signer", required=True, type=Path, help="Local single-use Ed25519 signing key.")
    for cmd in (remote, continuation):
        cmd.add_argument("--url", required=True, type=checked_origin)
        cmd.add_argument("--browser", action="store_true", help="Inspect each revised history and rendered slides with read-only Chromium.")
        cmd.add_argument("--memory-session", action="store_true", help="Keep the rotating cookie in memory; resume requires an independently supplied same-owner cookie.")
    for cmd in (local, remote, continuation):
        cmd.add_argument("--originals", required=True, type=Path)
        cmd.add_argument("--out", required=True, type=Path)
    return cli


if __name__ == "__main__":
    arguments = parser().parse_args()
    if arguments.mode == "baseline":
        baseline(arguments)
    elif not staging(arguments):
        raise SystemExit(2)
