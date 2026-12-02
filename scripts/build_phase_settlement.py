"""Reconcile a closed phase audit and write a successor-bound receipt without accessing credentials."""
import argparse
import json
from pathlib import Path

from presentation_search.acceptance_evaluation import RELEASE, public_bytes
from presentation_search.evaluation_continuation import canonical, checksum
from presentation_search.phase_continuation import build_settlement
from presentation_search.phase_evaluation import CARD_MANIFEST
from scripts.acceptance_grant import _exclusive, _paths


def publish_settlement(issued_marker, output, result):
    """Reserve one child of the original issued key; an identical interrupted write can resume."""
    if not issued_marker.name.endswith(".issued"):
        raise ValueError("Use the original operator key's .issued file.")
    _, checked_marker = _paths(issued_marker.with_name(issued_marker.name[:-7]))
    if checked_marker != issued_marker.resolve() or not checked_marker.is_file():
        raise ValueError("Missing protected issuance marker.")
    successor_marker = checked_marker.with_name(checked_marker.name + ".continued")
    binding = canonical({"settlementSha256":checksum(result), "successorPublicKeySha256":result["successorPublicKeySha256"]})
    try:
        _exclusive(successor_marker, binding)
    except FileExistsError:
        if successor_marker.read_bytes() != binding:
            raise ValueError("A different continuation has already consumed this closed phase.") from None
    raw = canonical(result) + b"\n"
    try:
        _exclusive(output, raw)
    except FileExistsError:
        if output.read_bytes() != raw:
            raise ValueError("A different settlement already exists at the requested path.") from None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("audit", "issued", "proof", "next-public-key", "out"):
        parser.add_argument("--" + name, required=True, type=Path)
    parser.add_argument("--previous-public-key", type=Path,
                        help="Public verifier used by a predecessor whose ledger already included a carry.")
    opts = parser.parse_args()
    audit, issued, proof = (json.loads(path.read_text("utf-8-sig")) for path in (opts.audit, opts.issued, opts.proof))
    result = build_settlement(audit, issued, proof, public_bytes(opts.next_public_key), RELEASE / "receipt.json",
                              CARD_MANIFEST, previous_public=public_bytes(opts.previous_public_key)
                              if opts.previous_public_key else None)
    publish_settlement(opts.issued, opts.out, result)
    print("Canonical settlement SHA256", checksum(result))
    print("Prior attempts, image attempts, known USD, committed USD", audit["calls"], audit["image_calls"],
          audit["cost_usd"], audit["committed_usd"])


if __name__ == "__main__":
    main()
