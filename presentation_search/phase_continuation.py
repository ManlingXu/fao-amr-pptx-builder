"""Reconcile a closed phase audit and carry its exact settled usage into one successor boot."""
import base64
import hashlib
import json
import re
from decimal import Decimal

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from .acceptance_evaluation import ORIGIN, RELEASE, public_bytes, release_digest
from .agent_provider import BILLION, NANO
from .evaluation_continuation import canonical, checksum

# Public verifier from the first deployment. The local signer already issued its one grant.
PREDECESSOR_PUBLIC = "h4+cXR1MyOyX4Uci0NnMPvO8oRDXn9JyOHveSAwjLoA="
SETTLEMENT_PATH = RELEASE / "staging-phase-settlement.json"
# Exact closed predecessor, 85 settled attempts including 38 slides.
SETTLEMENT_SHA256 = "3b77f4704f4bb54e88b34fa0c7625fa14b5c6463e3ca88b876a6c965e19158a3"
# Later receipts each carry the entire cumulative ledger. Only pinned receipts authorize a boot.
FOLLOWUP_PINS = ((RELEASE / "staging-phase-final-settlement.json",
                  "62e40014a06cc85c9603506fd8f257ad599b475323ea052e98ac0df4fb3c815c"),
                 (RELEASE / "staging-phase-release-settlement.json",
                  "eb16a7e666c113134f530eb5da5ecfd620f616631ee1fffa61a079e82fd39a1b"),
                 (RELEASE / "staging-phase-handover-settlement.json",
                  "52194af9fd76dd0ef145f8de7834ddcb9b331f1f8df74b263ef61ac22fb3ef05"),
                 (RELEASE / "staging-phase-owner-review-settlement.json",
                  "3cc784ed283723e0d4abb0c52ab84d3bce79a7fe4d82707cc29fb8497f9aa01a"),
                 (RELEASE / "staging-phase-refinement-settlement.json",
                  "cc4e9c620d9e7358e870108f678af6a285b07ab06c2bc7b468900755dc4a2f43"),
                 (RELEASE / "staging-phase-language-evaluation-settlement.json",
                  "c30df86ee0902668379ab0d6ec2a29cdebebe534daebe90ccd15577bbc0978b1"),
                 (RELEASE / "staging-phase-browser-owner-settlement.json",
                  "cdca9875134f59e646b497857f4f488e8980a391f58f2e2d63fcff5c3e308fb6"))


def _require(ok, message):
    if not ok:
        raise ValueError(message)


def _nonnegative(value):
    return type(value) is int and value >= 0


def _nanousd(value):
    _require(type(value) in (float, int), "Missing or invalid settled USD amount.")
    n = Decimal(str(value)) * BILLION
    _require(n.is_finite() and n >= 0 and n == n.to_integral_value(), "Invalid nanodollar amount.")
    return int(n)


def _key_hash(key):
    return hashlib.sha256(key).hexdigest()


def _sha(value):
    return isinstance(value, str) and bool(re.fullmatch(r"[a-f0-9]{64}", value))


def settled_usage(audit, receipt, manifest, *, previous=None):
    from .phase_evaluation import (CACHE_WRITE_RATES, DISCOVERY_ONLY, IMAGE_OUTPUT_LIMIT, PHASE_RATES,
                                   RUN, STEPS, TEXT_OUTPUT_LIMIT, PhaseProvider)
    _require(isinstance(audit, dict) and set(audit) == {
        "calls", "call_limit", "usd_limit", "cache_hits", "cost_usd", "committed_usd", "attempts", "grant",
        "closed", "image_limit", "image_calls", "selection", "max_steps", "releaseReceiptSha256", "cardManifestSha256"
    } | ({"carryIn"} if previous else set()), "Unexpected audit or carry-in fields.")
    _require(audit["closed"] is True and audit["grant"] == RUN and audit["max_steps"] == STEPS
             and audit["releaseReceiptSha256"] == release_digest(receipt)
             and audit["cardManifestSha256"] == release_digest(manifest), "Wrong phase, edition, cards or closure.")
    _require(_nanousd(audit["usd_limit"]) == PhaseProvider.nanousd_limit
             and audit["call_limit"] == PhaseProvider.call_limit and audit["image_limit"] == PhaseProvider.image_limit,
             "Unexpected historical limits.")
    _require(all(_nonnegative(audit[k]) for k in ("calls", "call_limit", "image_limit", "image_calls", "cache_hits")),
             "Invalid audit counts.")
    selection = audit["selection"]
    required = {"model","planningVariant","useVisualCards"}
    _require(selection is None or isinstance(selection, dict) and set(selection) in (
        required, required | ({"stepLimit"} if previous else set())) and isinstance(selection["model"], str)
        and selection["model"] in PHASE_RATES and selection["model"] not in DISCOVERY_ONLY | {NANO}
        and isinstance(selection["planningVariant"], str) and selection["planningVariant"] in STEPS
        and ("stepLimit" not in selection or type(selection["stepLimit"]) is int
             and 1 <= selection["stepLimit"] <= STEPS[selection["planningVariant"]])
        and type(selection["useVisualCards"]) is bool, "Invalid historical planner selection.")
    rows = audit["attempts"]
    _require(isinstance(rows, list) and 0 < len(rows) == audit["calls"] <= PhaseProvider.call_limit,
             "Missing or extra historical calls.")
    calls, responses, settled = set(), set(), []
    if previous:
        old, usage = previous
        _require(canonical(audit["carryIn"]) == canonical(carry_terms(usage))
                 and canonical(rows[:len(old["audit"]["attempts"])]) == canonical(old["audit"]["attempts"]),
                 "The prior ledger prefix or carried allowance differs from its pinned settlement.")
    image_count = total = hits = held = unresolved = 0
    for row in rows:
        _require(isinstance(row, dict) and isinstance(row.get("model"), str) and row["model"] in PHASE_RATES
                 and row["model"] not in DISCOVERY_ONLY, "Unknown or unauthorized historical model.")
        model = row["model"]
        unknown = row.get("status") in ("transport_error", "http_error")
        keys = {"call_id","response_id","http_status","model","status","latency_ms","input_tokens","cached_tokens",
                "output_tokens","cost_usd","reserved_usd","hits","function_name","error_class"}
        cache_keys = ("cache_write_30m_tokens", "cache_write_12h_tokens")
        _require(set(row) == keys | (set(cache_keys) if model in CACHE_WRITE_RATES and not unknown else set()),
                 "Incomplete historical usage or cache-write lifetimes.")
        cid, rid = row["call_id"], row["response_id"]
        _require(isinstance(cid, str) and re.fullmatch(r"[a-f0-9]{24}", cid) and cid not in calls,
                 "Missing or repeated call ID.")
        calls.add(cid)
        limit = IMAGE_OUTPUT_LIMIT if model == NANO else TEXT_OUTPUT_LIMIT
        rates = PHASE_RATES[model]
        reserve = _nanousd(row["reserved_usd"])
        reserve_base = PhaseProvider.reservation_input_tokens * max((rates[0], *CACHE_WRITE_RATES.get(model, ())))
        output_limit, remainder = divmod(reserve - reserve_base, rates[2])
        _require(remainder == 0 and 16 <= output_limit <= limit and _nonnegative(row["latency_ms"])
                 and _nonnegative(row["hits"]), "Historical reservation or diagnostics do not reconcile.")
        entry = {k:v for k,v in row.items() if k not in ("cost_usd","reserved_usd")}
        image_count += model == NANO
        hits += row["hits"]
        if unknown:
            _require(previous and all(row[k] is None for k in (
                "cost_usd","input_tokens","cached_tokens","output_tokens","response_id","function_name"))
                and row["hits"] == 0 and (
                    row["status"] == "http_error" and row["error_class"] == "http"
                    and type(row["http_status"]) is int and 400 <= row["http_status"] <= 599 or
                    row["status"] == "transport_error" and row["error_class"] == "transport"
                    and row["http_status"] is None), "Unverified terminal provider reservation.")
            settled.append({**entry, "reservedNanousd":reserve, "costNanousd":None})
            unresolved += 1
            held += reserve
            continue
        _require(isinstance(rid, str) and re.fullmatch(r"resp_[a-zA-Z0-9_-]{1,128}", rid) and rid not in responses,
                 "Missing or repeated provider receipt.")
        responses.add(rid)
        _require(type(row["http_status"]) is int and row["http_status"] == 200 and (
            row["status"] == "completed" and row["error_class"] is None or
            row["status"] == "invalid_response" and row["error_class"] in
            ("function_output", "function_arguments", "response_incomplete")
        ), "Unsettled provider attempt.")
        _require(row["function_name"] is None or isinstance(row["function_name"], str)
                 and re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", row["function_name"]), "Invalid function reference.")
        _require(all(_nonnegative(row[k]) for k in ("input_tokens","cached_tokens","output_tokens",
                                                     "latency_ms","hits")), "Invalid historical usage.")
        ti, tc, to = (row[k] for k in ("input_tokens","cached_tokens","output_tokens"))
        writes = [row[k] for k in cache_keys] if model in CACHE_WRITE_RATES else []
        _require(all(_nonnegative(n) for n in writes) and tc + sum(writes) <= ti <= PhaseProvider.reservation_input_tokens
                 and to <= (IMAGE_OUTPUT_LIMIT if model == NANO else TEXT_OUTPUT_LIMIT), "Invalid token counts.")
        charge = (ti - tc - sum(writes))*rates[0] + tc*rates[1] + to*rates[2]
        charge += sum(n*r for n,r in zip(writes, CACHE_WRITE_RATES.get(model, ())))
        _require(charge == _nanousd(row["cost_usd"]) <= reserve and to <= output_limit,
                 "Historical price, cache charge or reservation does not reconcile.")
        settled.append({**entry, "reservedNanousd": reserve, "costNanousd": charge})
        total += charge
    _require(image_count == audit["image_calls"] <= PhaseProvider.image_limit and hits == audit["cache_hits"]
             and _nanousd(audit["cost_usd"]) == total
             and _nanousd(audit["committed_usd"]) == total + held <= PhaseProvider.nanousd_limit,
             "The historical totals or outstanding reservations do not reconcile.")
    return {"runId": RUN, "releaseReceiptSha256": audit["releaseReceiptSha256"], "attempts": settled,
            "imageCalls": image_count, "costNanousd": total, **({"committedNanousd":total + held,
            "unresolvedReservedNanousd":held, "unresolvedCalls":unresolved} if previous else {})}


def carry_terms(usage):
    fields = ("receiptSha256", "imageCalls", "costNanousd", "committedNanousd", "unresolvedReservedNanousd", "unresolvedCalls")
    return {"calls":len(usage["attempts"]), **{k:usage[k] for k in fields if k in usage}}


def build_settlement(audit, issued, proof, successor, receipt, manifest, *, previous_public=None):
    from .phase_evaluation import original_terms, message_bytes
    initial = base64.b64decode(PREDECESSOR_PUBLIC, validate=True)
    previous = None
    binding = {}
    used = {_key_hash(initial)}
    if "carryIn" in issued or "carryIn" in audit:
        _require(isinstance(issued.get("carryIn"), dict) and _sha(issued["carryIn"].get("receiptSha256"))
                 and previous_public and len(previous_public) == 32, "Supply the previous public verifier for the chained grant.")
        prev_digest = issued["carryIn"]["receiptSha256"]
        previous, used = _read_chain(receipt, manifest, through=prev_digest)
        _require(previous and _key_hash(previous_public) == previous[0]["successorPublicKeySha256"],
                 "Wrong signer for the previously pinned successor.")
        predecessor = previous_public
        binding["previousSettlementSha256"] = prev_digest
    else:
        _require(previous_public is None or previous_public == initial, "Incorrect initial phase verifier.")
        predecessor = initial
    _require(len(successor) == 32 and _key_hash(successor) not in used, "A distinct successor verifier is required.")
    terms = original_terms(receipt, predecessor, manifest)
    if previous:
        terms["carryIn"] = carry_terms(previous[1])
    signed = message_bytes(issued, terms)
    try:
        # The operator client records the proof with a hash of the issued challenge.
        challenge_hash = hashlib.sha256(json.dumps(issued, sort_keys=True).encode()).hexdigest()
        _require(proof["challenge"] == challenge_hash, "Prior issuance marker and proof file differ.")
        Ed25519PublicKey.from_public_bytes(predecessor).verify(base64.b64decode(proof["proof"]["signature"],
                                                                                validate=True), signed)
    except (InvalidSignature, KeyError, TypeError, ValueError):
        raise ValueError("The original signing proof and consumed issuance marker do not match.") from None
    settled_usage(audit, receipt, manifest, previous=previous)
    return {"version":2 if previous else 1, **binding, "origin":ORIGIN, "predecessorChallengeSha256":checksum(issued),
            "predecessorPublicKeySha256":_key_hash(predecessor), "successorPublicKeySha256":_key_hash(successor),
            "closedAuditSha256":checksum(audit), "audit":audit}


def _read_chain(receipt, manifest, *, through=None):
    """Verify every pinned parent and all of its rows before trusting a cumulative child."""
    previous = None
    parent_key = _key_hash(base64.b64decode(PREDECESSOR_PUBLIC, validate=True))
    used = {parent_key}
    for path, digest in ((SETTLEMENT_PATH, SETTLEMENT_SHA256), *FOLLOWUP_PINS):
        _require(_sha(digest), "Missing settlement digest.")
        value = json.loads(path.read_bytes())
        fields = {"version","origin","predecessorChallengeSha256","predecessorPublicKeySha256","successorPublicKeySha256",
                  "closedAuditSha256","audit"}
        _require(isinstance(value, dict) and checksum(value) == digest
                 and set(value) == fields | ({"previousSettlementSha256"} if previous else set()),
                 "The phase settlement differs from its pinned digest.")
        child_key = value["successorPublicKeySha256"]
        _require(type(value["version"]) is int and value["version"] == (2 if previous else 1)
                 and value["origin"] == ORIGIN and _sha(value["predecessorChallengeSha256"])
                 and value["predecessorPublicKeySha256"] == parent_key and _sha(child_key) and child_key not in used
                 and checksum(value["audit"]) == value["closedAuditSha256"]
                 and (not previous or value["previousSettlementSha256"] == previous[1]["receiptSha256"]),
                 "Wrong phase settlement identity or predecessor.")
        usage = settled_usage(value["audit"], receipt, manifest, previous=previous)
        previous = value, {**usage, "receiptSha256":digest}
        used.add(child_key)
        parent_key = child_key
        if digest == through:
            return previous, used
    _require(through is None, "The signing challenge refers to an unpinned predecessor.")
    return previous, used


def load_settlement(receipt, public_key, manifest):
    """Only the installed release/verifier uses the pinned carry. Test fixtures can supply their own release."""
    from .phase_evaluation import CARD_MANIFEST
    predecessor = base64.b64decode(PREDECESSOR_PUBLIC, validate=True)
    if receipt.resolve() != (RELEASE / "receipt.json").resolve() or manifest.resolve() != CARD_MANIFEST.resolve():
        # A caller cannot give an installed verifier a fresh budget by substituting fixture paths.
        installed = RELEASE / "staging-phase.pub"
        _require(public_key != predecessor and (not installed.is_file() or public_key != public_bytes(installed)),
                 "An installed phase verifier requires the deployed edition and card manifest.")
        return None
    if not SETTLEMENT_SHA256:
        _require(not FOLLOWUP_PINS and public_key == predecessor and not SETTLEMENT_PATH.exists(),
                 "A successor verifier requires a pinned phase settlement.")
        return None
    latest, _ = _read_chain(receipt, manifest)
    _require(latest[0]["successorPublicKeySha256"] == _key_hash(public_key), "Wrong installed successor verifier.")
    return latest[1]
