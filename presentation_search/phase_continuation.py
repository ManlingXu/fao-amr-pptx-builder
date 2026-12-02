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
from .evaluation_continuation import checksum

# Public verifier from the first deployment. The local signer already issued its one grant.
PREDECESSOR_PUBLIC = "h4+cXR1MyOyX4Uci0NnMPvO8oRDXn9JyOHveSAwjLoA="
SETTLEMENT_PATH = RELEASE / "staging-phase-settlement.json"
# Exact closed predecessor, 85 settled attempts including 38 slides.
SETTLEMENT_SHA256 = "3b77f4704f4bb54e88b34fa0c7625fa14b5c6463e3ca88b876a6c965e19158a3"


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


def settled_usage(audit, receipt, manifest):
    from .phase_evaluation import (CACHE_WRITE_RATES, DISCOVERY_ONLY, IMAGE_OUTPUT_LIMIT, PHASE_RATES,
                                   RUN, STEPS, TEXT_OUTPUT_LIMIT, PhaseProvider)
    _require(isinstance(audit, dict) and set(audit) == {
        "calls", "call_limit", "usd_limit", "cache_hits", "cost_usd", "committed_usd", "attempts", "grant",
        "closed", "image_limit", "image_calls", "selection", "max_steps", "releaseReceiptSha256", "cardManifestSha256"
    }, "Expected the original closed phase audit with no other grants.")
    _require(audit["closed"] is True and audit["grant"] == RUN and audit["max_steps"] == STEPS
             and audit["releaseReceiptSha256"] == release_digest(receipt)
             and audit["cardManifestSha256"] == release_digest(manifest), "Wrong phase, edition, cards or closure.")
    _require(_nanousd(audit["usd_limit"]) == PhaseProvider.nanousd_limit
             and audit["call_limit"] == PhaseProvider.call_limit and audit["image_limit"] == PhaseProvider.image_limit,
             "Unexpected historical limits.")
    _require(all(_nonnegative(audit[k]) for k in ("calls", "call_limit", "image_limit", "image_calls", "cache_hits")),
             "Invalid audit counts.")
    selection = audit["selection"]
    _require(selection is None or isinstance(selection, dict) and set(selection) == {
        "model","planningVariant","useVisualCards"} and isinstance(selection["model"], str)
        and selection["model"] in PHASE_RATES and selection["model"] not in DISCOVERY_ONLY | {NANO}
        and isinstance(selection["planningVariant"], str) and selection["planningVariant"] in STEPS
        and type(selection["useVisualCards"]) is bool, "Invalid historical planner selection.")
    rows = audit["attempts"]
    _require(isinstance(rows, list) and 0 < len(rows) == audit["calls"] <= PhaseProvider.call_limit,
             "Missing or extra historical calls.")
    calls, responses, settled = set(), set(), []
    image_count = total = hits = 0
    for row in rows:
        _require(isinstance(row, dict) and isinstance(row.get("model"), str) and row["model"] in PHASE_RATES
                 and row["model"] not in DISCOVERY_ONLY, "Unknown or unauthorized historical model.")
        model = row["model"]
        keys = {"call_id","response_id","http_status","model","status","latency_ms","input_tokens","cached_tokens",
                "output_tokens","cost_usd","reserved_usd","hits","function_name","error_class"}
        cache_keys = ("cache_write_30m_tokens", "cache_write_12h_tokens")
        _require(set(row) == keys | (set(cache_keys) if model in CACHE_WRITE_RATES else set()),
                 "Incomplete historical usage or cache-write lifetimes.")
        cid, rid = row["call_id"], row["response_id"]
        _require(isinstance(cid, str) and re.fullmatch(r"[a-f0-9]{24}", cid) and cid not in calls
                 and isinstance(rid, str) and re.fullmatch(r"resp_[a-zA-Z0-9_-]{1,128}", rid) and rid not in responses,
                 "Missing or repeated provider receipt.")
        calls.add(cid)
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
        rates = PHASE_RATES[model]
        writes = [row[k] for k in cache_keys] if model in CACHE_WRITE_RATES else []
        _require(all(_nonnegative(n) for n in writes) and tc + sum(writes) <= ti <= PhaseProvider.reservation_input_tokens
                 and to <= (IMAGE_OUTPUT_LIMIT if model == NANO else TEXT_OUTPUT_LIMIT), "Invalid token counts.")
        charge = (ti - tc - sum(writes))*rates[0] + tc*rates[1] + to*rates[2]
        charge += sum(n*r for n,r in zip(writes, CACHE_WRITE_RATES.get(model, ())))
        reserve = _nanousd(row["reserved_usd"])
        reserve_base = PhaseProvider.reservation_input_tokens * max(rates[0], *CACHE_WRITE_RATES.get(model, (rates[0],)))
        output_limit, remainder = divmod(reserve - reserve_base, rates[2])
        _require(charge == _nanousd(row["cost_usd"]) <= reserve and remainder == 0
                 and max(16, to) <= output_limit <= (IMAGE_OUTPUT_LIMIT if model == NANO else TEXT_OUTPUT_LIMIT),
                 "Historical price, cache charge or reservation does not reconcile.")
        entry = {k:v for k,v in row.items() if k not in ("cost_usd","reserved_usd")}
        settled.append({**entry, "reservedNanousd": reserve, "costNanousd": charge})
        image_count += model == NANO
        total += charge
        hits += row["hits"]
    _require(image_count == audit["image_calls"] <= PhaseProvider.image_limit and hits == audit["cache_hits"]
             and _nanousd(audit["cost_usd"]) == total == _nanousd(audit["committed_usd"]) <= PhaseProvider.nanousd_limit,
             "The historical totals or outstanding reservations do not reconcile.")
    return {"runId": RUN, "releaseReceiptSha256": audit["releaseReceiptSha256"], "attempts": settled,
            "imageCalls": image_count, "costNanousd": total}


def build_settlement(audit, issued, proof, successor, receipt, manifest):
    from .phase_evaluation import original_terms, message_bytes
    predecessor = base64.b64decode(PREDECESSOR_PUBLIC, validate=True)
    _require(len(successor) == 32 and successor != predecessor, "A distinct successor verifier is required.")
    signed = message_bytes(issued, original_terms(receipt, predecessor, manifest))
    try:
        # The operator client records the proof with a hash of the issued challenge.
        challenge_hash = hashlib.sha256(json.dumps(issued, sort_keys=True).encode()).hexdigest()
        _require(proof["challenge"] == challenge_hash, "Prior issuance marker and proof file differ.")
        Ed25519PublicKey.from_public_bytes(predecessor).verify(base64.b64decode(proof["proof"]["signature"],
                                                                                validate=True), signed)
    except (InvalidSignature, KeyError, TypeError, ValueError):
        raise ValueError("The original signing proof and consumed issuance marker do not match.") from None
    settled_usage(audit, receipt, manifest)
    return {"version":1, "origin":ORIGIN, "predecessorChallengeSha256":checksum(issued),
            "predecessorPublicKeySha256":_key_hash(predecessor), "successorPublicKeySha256":_key_hash(successor),
            "closedAuditSha256":checksum(audit), "audit":audit}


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
        _require(public_key == predecessor and not SETTLEMENT_PATH.exists(),
                 "A successor verifier requires a pinned phase settlement.")
        return None
    value = json.loads(SETTLEMENT_PATH.read_bytes())
    _require(isinstance(value, dict) and checksum(value) == SETTLEMENT_SHA256 and set(value) == {
        "version","origin","predecessorChallengeSha256","predecessorPublicKeySha256","successorPublicKeySha256",
        "closedAuditSha256","audit"}, "The phase settlement differs from its pinned digest.")
    _require(type(value["version"]) is int and value["version"] == 1 and value["origin"] == ORIGIN and
             _sha(value["predecessorChallengeSha256"]) and value["predecessorPublicKeySha256"] == _key_hash(predecessor)
             and public_key != predecessor and value["successorPublicKeySha256"] == _key_hash(public_key)
             and checksum(value["audit"]) == value["closedAuditSha256"], "Wrong phase settlement identity.")
    return settled_usage(value["audit"], receipt, manifest)
