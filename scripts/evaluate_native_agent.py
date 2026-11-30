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

from scripts.exercise_native_teams_http import verify


ROOT = Path(__file__).resolve().parents[1]
BRIEFS = ROOT / "examples/corpus_release/integrated-holdouts.json"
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


class EvaluationHTTPError(ValueError):
    def __init__(self, path, status):
        self.status = status
        super().__init__(f"{path} returned HTTP {status}")


class Remote:
    def __init__(self, client, token, release, save_cookie=None):
        self.client, self.token, self.release = client, token, release
        self.save_cookie = save_cookie

    def request(self, path, *, body=None, binary=False):
        # A response cannot choose a credentialed destination. All downloads
        # must also stay in the current front door's fixed session routes.
        if not re.fullmatch(r"/api/(?:session|login|reset|history|chat|export|preview/deck\.pptx|evaluation/(?:activate|card|audit|close)|files/v-[a-f0-9]{14}/(?:brief\.pptx|source-report\.json|qa-report\.json))", path):
            raise ValueError("Unexpected evaluation route.")
        headers = {"X-AMR-Evaluation":self.token} if path.startswith("/api/evaluation/") else {}
        response = self.client.request("GET" if body is None else "POST", path, json=body, headers=headers)
        if response.status_code != 200:
            raise EvaluationHTTPError(path.split("/files/")[0], response.status_code)
        if self.save_cookie and path in {"/api/login","/api/reset"}:
            cookie = self.client.cookies.get("ppt_studio_session")
            if not cookie:
                raise ValueError("The participant session cookie is missing.")
            self.save_cookie(cookie)
        return response.content if binary else response.json()

    def audit(self):
        audit = self.request("/api/evaluation/audit", body={})
        if audit.get("releaseReceiptSha256") != self.release:
            raise ValueError("Staging release receipt differs from the offline baseline.")
        if (audit.get("call_limit") != 36 or audit.get("usd_limit") != 3 or not 0 <= audit["calls"] <= 36
                or not 0 <= audit["cost_usd"] <= audit["committed_usd"] <= 3):
            raise ValueError("The server's shared call or USD ceiling does not match this evaluation.")
        return audit


def session_tag(session):
    if not session.get("authenticated") or session.get("role") != "user" or not session.get("sessionId"):
        raise ValueError("The signed-in evaluation participant session is unavailable.")
    return hashlib.sha256(session["sessionId"].encode()).hexdigest()


def paid_request(remote, journal, name, path, body):
    def dispatch():
        before = remote.audit()
        if before["calls"] >= 36 or before["committed_usd"] >= 3:
            return {"error":"Shared budget exhausted.", "auditBefore":before, "auditAfter":before}
        try:
            response = {"response":remote.request(path, body=body)}
        except EvaluationHTTPError as exc:
            # A definitive scoped refusal gets recorded once. A transport or upstream
            # failure stays uncertain, as the provider may already have seen the request.
            if exc.status not in {400, 409, 422, 429}:
                raise
            response = {"error":str(exc)}
        return {**response, "auditBefore":before, "auditAfter":remote.audit()}
    return journal.once(name, dispatch)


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


def run_evaluation(remote, journal, baseline_report, originals, out, *, browser=False):
    report_file = out/"staging"/"results.json"
    report = json.loads(report_file.read_bytes()) if report_file.exists() else {
        "briefsSha256":digest(BRIEFS), "releaseReceiptSha256":baseline_report["releaseReceiptSha256"],
        "criteria":{"coverage":"compare matched held-out label groups on editable pages against the offline run",
                    "improvement":"increase aggregate matched groups with no case/phase losing a group count",
                    "revision":"satisfy requested first and final groups, and the middle administration group in Arabic",
                    "export":"retain selected order, native objects, source hashes and notes in exports and previews",
                    "budget":"at most 36 provider calls and USD 3 committed, with zero style/preview calls"},
        "cases":{}, "cards":[]}
    for number in range(1,13):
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
        journal.once(key+"-reset", reset)
        for phase in ("brief","revision"):
            if phase in rows:
                continue
            if phase == "revision" and "error" in rows["brief"]:
                rows[phase] = {"error":"No approved initial plan for revision."}
                continue
            folder = out/"staging"/key/phase
            message = {"message":case[phase]}
            if phase == "brief":
                message["settings"] = settings(case,"openai")
            step = key+"-"+phase
            entry = paid_request(remote, journal, step, "/api/chat", message)
            if "error" in entry:
                rows[phase] = {"error":entry["error"]}
            else:
                plan = entry["response"]
                save(folder/"plan.json", plan)
                score = assess(case, plan)
                score.update(agentTrace=plan.get("agentTrace", []), modelUsed=plan.get("model_used",False),
                             warnings=plan.get("warnings",[]), toolTurnMilliseconds=journal.data["steps"][step]["milliseconds"])
                if phase == "revision":
                    score["requestedOrderMet"] = revision_order(case, score)
                score["baselineGroupsHit"] = baseline_report["cases"][key][phase]["groupsHit"]
                score["groupDelta"] = len(score["groupsHit"]) - len(score["baselineGroupsHit"])
                start = entry["auditBefore"]["calls"]
                score["providerAttempts"] = entry["auditAfter"]["attempts"][start:]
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
            save(report_file, report)
        rows["complete"] = True
        save(report_file, report)
    report["audit"] = journal.once("close", lambda: remote.request("/api/evaluation/close", body={}))
    if report["audit"].get("releaseReceiptSha256") != baseline_report["releaseReceiptSha256"]:
        raise ValueError("The closing audit refers to a different release.")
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
    journal = Journal(args.out, args.url)
    if journal.data["steps"].get("close", {}).get("status") == "complete":
        if (args.out/"staging"/"results.json").exists() and "passed" in json.loads(
                (args.out/"staging"/"results.json").read_bytes()):
            raise ValueError("This evaluation already finished.")
    if any(v["status"] != "complete" for v in journal.data["steps"].values()):
        raise ValueError("An earlier dispatch is uncertain. This runner will not replay it.")
    token = os.environ.get("PPT_AGENT_EVALUATION_TOKEN")
    if not token:
        raise ValueError("Set the operator evaluation token in the environment.")
    cache = args.out/".evaluation-session.dpapi"
    save_cookie, recover_cookie = cookie_cache(cache, enabled=os.name == "nt" and not args.memory_session)
    with httpx.Client(base_url=args.url, trust_env=False, follow_redirects=False,
                      timeout=httpx.Timeout(185,connect=15)) as client:
        remote = Remote(client, token, baseline_report["releaseReceiptSha256"], save_cookie)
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
        journal.once("activate", lambda: remote.request("/api/evaluation/activate", body={}))
        remote.audit()
        result = run_evaluation(remote, journal, baseline_report, args.originals, args.out, browser=args.browser)
        cache.unlink(missing_ok=True)
        print(json.dumps({"passed":result["passed"], "acceptance":result["acceptance"],
                          "calls":result["audit"]["calls"], "costUSD":result["audit"]["cost_usd"]}), flush=True)
        return result["passed"]


def parser():
    cli = argparse.ArgumentParser(description=__doc__)
    subs = cli.add_subparsers(dest="mode", required=True)
    local = subs.add_parser("baseline")
    local.add_argument("--release", required=True, type=Path)
    remote = subs.add_parser("staging")
    remote.add_argument("--url", required=True, type=checked_origin)
    remote.add_argument("--browser", action="store_true", help="Inspect each revised history and rendered slides with read-only Chromium.")
    remote.add_argument("--memory-session", action="store_true", help="Keep the rotating cookie in memory; resume requires an independently supplied same-owner cookie.")
    for cmd in (local, remote):
        cmd.add_argument("--originals", required=True, type=Path)
        cmd.add_argument("--out", required=True, type=Path)
    return cli


if __name__ == "__main__":
    arguments = parser().parse_args()
    if arguments.mode == "baseline":
        baseline(arguments)
    elif not staging(arguments):
        raise SystemExit(2)
