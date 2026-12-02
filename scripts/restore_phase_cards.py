"""Rehydrate the settled, edition-pinned public visual observations on a Free staging boot."""
import json
import os

from presentation_search.phase_cards import MANIFEST, PhaseCardStore

SNAPSHOT = MANIFEST.with_name("phase-settled-observations.json")
SNAPSHOT_SHA256 = "f61b805737a01b74156c686d4204452d3752eb567c7cde1e3864192baf98d28a"


def restore(directory):
    records = PhaseCardStore(directory)
    records.restore_snapshot(json.loads(SNAPSHOT.read_bytes()), expected_sha256=SNAPSHOT_SHA256)
    return len(records.export_observations())


if __name__ == "__main__":
    print("Available public visual observations:", restore(os.environ["PPT_AGENT_CARDS"]))
