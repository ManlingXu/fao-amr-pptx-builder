"""Operator-side client for the protected Teams staging phase. Credentials stay off Git."""
import argparse
import hashlib
import json
import os
from pathlib import Path

import httpx

from presentation_search.acceptance_evaluation import ORIGIN
from scripts.phase_grant import sign_once


def save(path, data):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def operator_client(private, secrets, *, trust_env=True):
    secret = json.loads(secrets.read_text(encoding="utf-8-sig"))
    cookie_path = private / "leadership-phase-session"
    client = httpx.Client(base_url=ORIGIN, headers={"Origin": ORIGIN,
        "X-AMR-Evaluation": secret["PPT_AGENT_EVALUATION_TOKEN"]}, timeout=httpx.Timeout(360, connect=30),
        follow_redirects=False, trust_env=trust_env)
    if cookie_path.exists():
        client.cookies.set("ppt_studio_session", cookie_path.read_text("ascii"),
                           domain=httpx.URL(ORIGIN).host, path="/")

    def persist_cookie(response):
        if response.url.host != httpx.URL(ORIGIN).host:
            raise RuntimeError("Unexpected response origin.")
        token = response.cookies.get("ppt_studio_session")
        if token:
            cookie_path.write_text(token, encoding="ascii")

    client.event_hooks["response"].append(persist_cookie)
    return client


def checked(client, path, body):
    if not path.startswith("/api/") or path.startswith("//"):
        raise ValueError("Invalid operator request.")
    response = client.post(path, json=body)
    if not response.is_success:
        detail = response.json().get("detail", "") if response.headers.get("content-type","").startswith("application/json") else ""
        raise RuntimeError(f"{path} returned {response.status_code}. {str(detail)[:220]}")
    return response.json()


def activate(client, private, secrets):
    if not (private / "leadership-phase-session").is_file():
        secret = json.loads(secrets.read_text(encoding="utf-8-sig"))
        signed_in = checked(client, "/api/login", {"password": secret["PPT_STUDIO_USER_PASSWORD"],
                                                   "participantOnly": True})
        if signed_in.get("nativeAgent") or signed_in.get("personalTrial"):
            raise RuntimeError("Expected an ordinary, unpaid participant session.")
    state = client.get("/api/session").raise_for_status().json()
    if state.get("role") != "user" or state.get("personalTrial"):
        raise RuntimeError("The phase requires its own ordinary participant session.")
    challenge = checked(client, "/api/phase/challenge", {})
    if challenge["session"] != hashlib.sha256(state["sessionId"].encode()).hexdigest():
        raise RuntimeError("The signed challenge differs from the active session.")
    proof_file = private / "leadership-phase-proof.json"
    digest = hashlib.sha256(json.dumps(challenge,sort_keys=True).encode()).hexdigest()
    if proof_file.exists():
        prior = json.loads(proof_file.read_text())
        if prior["challenge"] != digest:
            raise RuntimeError("Phase challenge changed. Reconcile the existing spend before proceeding.")
        proof = prior["proof"]
    else:
        proof = sign_once(challenge, private / "leadership-phase.key")
        save(proof_file, {"challenge":digest, "proof":proof})
    checked(client, "/api/phase/activate", proof)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["init", "models", "audit", "cards", "close"])
    parser.add_argument("--private", required=True, type=Path)
    parser.add_argument("--secrets", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--bundle", type=Path)
    parser.add_argument("--count", type=int, default=3)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    with operator_client(args.private, args.secrets) as client:
        post = lambda path, body: checked(client, path, body)
        if args.action == "init":
            activate(client, args.private, args.secrets)
        elif args.action == "models":
            result = post("/api/phase/models", {})
            save(args.output / "models.json", result)
            for row in result["models"]:
                print(row["model"], row["httpStatus"], row["available"])
        elif args.action == "cards":
            from scripts.phase_card_batch import submit_batch
            result = submit_batch(args.bundle, post, args.output / "observations.jsonl", maximum=args.count)
            print("New pages submitted:", result["requested"])
        elif args.action == "close":
            post("/api/phase/close", {})
        audit = post("/api/phase/audit", {})
        if not (audit["usd_limit"] == 5 and 0 <= audit["cost_usd"] <= audit["committed_usd"] <= 5):
            raise RuntimeError("Unreconciled phase limits.")
        save(args.output / "phase-audit.json", audit)
        print("Requests, metered USD, committed USD, closed:", audit["calls"], audit["cost_usd"],
              audit["committed_usd"], audit["closed"])


if __name__ == "__main__":
    main()
