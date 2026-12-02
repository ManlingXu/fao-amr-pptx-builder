"""Reconcile one recorded Teams chat before continuing the matched benchmark."""
from pathlib import Path
import time
from urllib.parse import urlsplit

from scripts.evaluate_native_agent import save, settings
from scripts.grade_leadership_phase import (
    ARMS, SEALED, HOLDOUT, ORIGIN, BusyAdmission, KnownRejection, ctl, digest, draft_digest, read_json, request,
    turn_key, writer_lock,
)


def unchanged_ledger(before, after):
    return all(before.get(k) == after.get(k) for k in (
        "calls", "attempts", "cache_hits", "cost_usd", "committed_usd", "selection",
        "releaseReceiptSha256", "cardManifestSha256", "closed"))


def recovered_history(live, saved_plan, case, previous, body, arm, before, after):
    """Only use history as a returned turn when independent identifiers bind it."""
    if saved_plan is not None:
        return draft_digest(saved_plan) == draft_digest(live)
    if not live.get("native_reuse") or not live.get("evidence_mode"):
        return False
    if previous is not None or live.get("topic") != case["brief"][:500]:
        return False
    if any(live.get("settings", {}).get(k) != v for k, v in body["settings"].items()):
        return False
    trace = [s for s in live.get("agentTrace", []) if s.get("origin") == "model"]
    if arm == "A":
        return not trace and not live.get("model_used") and unchanged_ledger(before, after)
    issued = [r["call_id"] for r in after["attempts"][before["calls"]:]]
    return bool(issued and trace and not any(s.get("cached") for s in trace)
                and issued == [s.get("call") for s in trace]
                and all(r["model"] == before["selection"]["model"] for r in after["attempts"][before["calls"]:])
                and trace[-1].get("result", {}).get("finalized")
                and trace[-1]["tool"] in {"SelectSlides", "RevisePresentationPlan"})


def recover_chat(client, *, output, holdout=HOLDOUT, observed_offline_503=False, allow_offline_replacement=False):
    """Recover only the pending active chat. The legacy 503 attestation applies exclusively to offline A."""
    output, holdout = Path(output), Path(holdout)
    with writer_lock(output):
        journal_path = output / "checkpoint.json"
        journal = read_json(journal_path)
        pending = journal["pending"]
        if not pending or not journal["active"]:
            raise ValueError("No outstanding chat to reconcile.")
        case_id, arm = journal["active"]
        frozen = digest(holdout.read_bytes().replace(b"\r\n", b"\n"))
        if frozen not in SEALED or frozen != journal["binding"]["holdout"]:
            raise ValueError("Frozen brief changed.")
        case = next(c for c in read_json(holdout)["cases"] if c["id"] == case_id)
        key = pending["id"]
        selection = {"model":journal["binding"]["previousModel" if arm == "B" else "model"],
                     "planningVariant":ARMS[arm][0], "useVisualCards":ARMS[arm][1]}
        if "stepLimit" in journal["binding"] and arm not in {"A", "B"}:
            selection["stepLimit"] = min(journal["binding"]["stepLimit"], 6 if ARMS[arm][0] == "agentic" else 3)
        phases = {turn_key(frozen, case_id, arm, p, selection, journal.get("campaign")):p
                  for p in ("brief","revision")}
        if key not in phases:
            raise ValueError("This utility recovers chat only.")
        phase = phases[key]
        folder = output / case_id / arm
        dest = folder / phase
        origin = str(client.base_url).rstrip("/")
        if origin != journal["binding"]["origin"] or (
                origin != ORIGIN and urlsplit(origin).hostname not in {"localhost", "127.0.0.1","::1"}):
            raise ValueError("Unexpected signing origin.")
        session = request(client, "/api/session")
        if (not session.get("authenticated") or session.get("role") != "user"
                or digest(session["sessionId"].encode()) != journal["binding"]["session"]):
            raise ValueError("Signing session changed.")
        before = read_json(dest / "before.json")
        after = ctl(client, "audit")
        live = request(client, "/api/history")
        if (after["closed"] or before["selection"] != selection or after["selection"] != selection
                or after["releaseReceiptSha256"] != journal["binding"]["release"]
                or after["cardManifestSha256"] != journal["binding"]["cards"]
                or after["calls"] < before["calls"]):
            raise ValueError("Signed release, selection, allowance or session changed.")
        previous = read_json(folder / "brief" / "plan.json") if phase == "revision" else None
        body = {"requestId":key, "message":case["brief"] if phase == "brief" else case["revision"]["message"]}
        if phase == "brief":
            body["settings"] = settings(case, "offline" if arm == "A" else "openai")
        saved = read_json(dest / "request.json") if (dest / "request.json").exists() else None
        if saved and saved["body"] != body:
            raise ValueError("Previously dispatched body differs from the frozen request.")
        log_path = dest / "recovery.json"
        log = read_json(log_path) if log_path.exists() else {"originalRequest":body, "attempts":[]}
        if log["originalRequest"] != body:
            raise ValueError("Recovery log differs from the original request.")
        def finish(plan, method, ms=0):
            if not plan.get("native_reuse") or not plan.get("evidence_mode"):
                raise ValueError("Recovered response does not use native evidence.")
            save(dest / "plan.json", plan)
            save(dest / "returned.json", {"status":"returned", "recoveredBy":method, "latencyMs":ms,
                                          "latencyScope":"recovery-response-only"})
            log["outcome"] = method
            save(log_path, log)
            journal["pending"] = None
            save(journal_path, journal)
            return {"case":case_id, "arm":arm, "phase":phase, "outcome":method}
        saved_plan = read_json(dest / "plan.json") if (dest / "plan.json").exists() else None
        if recovered_history(live, saved_plan, case, previous, body, arm, before, after):
            return finish(live, "matched-session-history")
        if not unchanged_ledger(before, after):
            raise ValueError("Provider ledger or cache changed. Unbound history cannot authorize another POST.")
        if saved:
            prior_matches = saved["draftBefore"] == draft_digest(live)
        elif previous is None:
            prior_matches = not any(live.get(field) for field in ("topic","slides","versions","agentTrace","storyline","cover"))
        else:
            prior_matches = False  # Earlier runs did not persist the editable pre-revision history.
        confirmed_busy = pending.get("failure") == "native-slot-busy"
        offline = arm == "A" and (body.get("settings") or (previous or {}).get("settings", {})).get("model") == "offline"
        if not prior_matches or not (confirmed_busy or offline and observed_offline_503):
            raise ValueError("Prior draft and a pre-dispatch failure must both be established.")
        if not offline:
            if not saved:
                raise ValueError("Paid retries require the original recorded request and spending ceilings.")
            steps = after["max_steps"][selection["planningVariant"]]
            estimate = ctl(client, "estimate", model=selection["model"], kind="text", calls=steps)
            if (not estimate["fits"] or after["calls"] + steps > saved["maxCalls"] or
                    after["committed_usd"] + estimate["maximumUsd"] > saved["maxUsd"] + 1e-10):
                raise ValueError("Recovery exceeds the original planning allowance.")

        def dispatch_once(payload, method):
            if any(row["id"] == payload["requestId"] and row["state"] != "busy-before-provider" for row in log["attempts"]):
                raise ValueError("Recovery already attempted this request. Reconcile the saved result and live history.")
            attempt = {"id":payload["requestId"], "body":payload, "decision":method, "state":"dispatching",
                       "sameDraft":prior_matches, "ledgerCalls":after["calls"]}
            log["attempts"].append(attempt)
            save(log_path, log)
            start = time.monotonic()
            try:
                reply = request(client, "/api/chat", payload)
            except BusyAdmission:
                attempt.update(state="busy-before-provider")
                save(log_path, log)
                raise
            except KnownRejection as exc:
                attempt.update(state="rejected", httpStatus=exc.status, priorRequestMarker=exc.prior_request)
                save(log_path, log)
                raise
            return finish(reply, method, round((time.monotonic()-start)*1000))

        marker = next((r for r in log["attempts"] if r["id"] == key and r.get("priorRequestMarker")), None)
        if not marker:
            try:
                return dispatch_once(body, "identical-request-retry")
            except KnownRejection as exc:
                if not exc.prior_request:
                    raise
        if not (offline and allow_offline_replacement):
            raise ValueError("The server retained an incomplete request marker. No replacement is authorized.")
        if not unchanged_ledger(before, ctl(client, "audit")) or draft_digest(live) != draft_digest(request(client, "/api/history")):
            raise ValueError("Session state or accounting changed after the confirmed old request marker.")
        return dispatch_once({**body, "requestId":key + ".offline-recovery-1"}, "offline-replacement-after-confirmed-409")


if __name__ == "__main__":
    import argparse
    import json
    from scripts.operate_leadership_phase import operator_client
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("private", "secrets", "output"):
        parser.add_argument("--" + arg, type=Path, required=True)
    parser.add_argument("--holdout", type=Path, default=HOLDOUT)
    parser.add_argument("--observed-offline-503", action="store_true")
    parser.add_argument("--allow-offline-replacement", action="store_true")
    args = parser.parse_args()
    with operator_client(args.private, args.secrets) as signed:
        outcome = recover_chat(signed, output=args.output, holdout=args.holdout,
                               observed_offline_503=args.observed_offline_503,
                               allow_offline_replacement=args.allow_offline_replacement)
    print(json.dumps(outcome))
