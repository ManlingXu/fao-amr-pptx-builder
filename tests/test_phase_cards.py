import base64
import copy

import pytest

from presentation_search import phase_cards as cards
from presentation_search.knowledge_cards import file_stem, json_bytes, sha256


def annotation():
    return {"visualKinds": ["text"], "layout": "single-panel", "role": "context",
            "readability": "clear", "relationship": "text-only", "sequenceUse": "standalone",
            "fieldSupport": "visible", "caveats": [], "visualDescription": "Test description.",
            "readingGuidance": "Test guidance."}


def body(record, png):
    return {**record["locator"], "pngBase64": base64.b64encode(png).decode("ascii")}


def test_fifty_distinct_edition_bound_cards_with_separate_evidence_and_interpretation():
    store = cards.PhaseCardStore()
    rows = list(store.iter_tool_cards())
    assert len(rows) == len({r["id"] for r in rows}) == 50
    assert len({r["locator"]["sha256"] for r in rows}) == 14
    assert sum(r["visualAnnotation"] is not None for r in rows) == 6
    assert all(r["checkedFields"][0]["basis"] == "literal-in-pinned-source-object" for r in rows)
    assert all(r["renderInspection"] and r["publication"]["sourceUrl"] for r in rows)
    assert all("readingGuidance" not in (r["visualAnnotation"] or {}) for r in rows)
    for r in cards.load_phase_manifest()["cards"]:
        assert r["renderInspection"]["imageSha256"] == r["imageSha256"]
        assert r["publication"]["license"] in {"cc-by-4.0", "ogl-v3"}
        assert all(any(c["id"] == rid and c["locator"]["sha256"] == r["locator"]["sha256"] for c in rows)
                   for rid in r["relatedPages"])
    assert store.lookup_tool_card(rows[0]["locator"]["sourceId"], "0" * 64, 1) is None


def test_previously_billed_pages_never_trigger_more_dispatch(tmp_path):
    outcomes = []
    for r in cards.load_phase_manifest()["cards"]:
        if r["previouslyDispatched"]:
            png = (cards.PILOT_DIR / "bundle" / (file_stem(r["locator"]) + ".png")).read_bytes()
            outcomes.append(cards.annotate_phase_card(body(r, png), model=cards.PILOT_MODEL,
                            call=lambda **kw: pytest.fail("Dispatched prior pilot image"), directory=tmp_path))
    assert sum(o["status"] == "prior-observation" for o in outcomes) == 6
    assert sum(o["status"] == "prior-attempt-no-observation" for o in outcomes) == 6


def test_untrusted_image_or_extra_body_cannot_call_provider(tmp_path):
    r = next(r for r in cards.load_phase_manifest()["cards"] if not r["previouslyDispatched"])
    request = body(r, b"\x89PNG\r\n\x1a\nwrong")
    for bad in (request, {**request, "prompt": "new context"}, {**request, "originalSlide": True}):
        with pytest.raises(ValueError):
            cards.annotate_phase_card(bad, model=cards.PILOT_MODEL, call=lambda **kw: pytest.fail("dispatch"),
                                      directory=tmp_path)


def test_persistent_distinct_reservations_replay_and_snapshot_recovery(monkeypatch, tmp_path):
    # CI carries no additional raster assets. Inject a fixture pin for two new objective cards.
    raw = b"\x89PNG\r\n\x1a\ntest"
    manifests = copy.deepcopy(cards._by_locator())
    fixture = [c for c in manifests.values() if not c["previouslyDispatched"]][:2]
    for c in fixture:
        c["imageSha256"] = sha256(raw)
    monkeypatch.setattr(cards, "_by_locator", lambda: manifests)
    def submit(**kwargs):
        assert kwargs["tools"] == [cards.TOOL] and kwargs["image_png"] == raw
        assert kwargs["request_id"].startswith("phase-card-") and "objects" not in kwargs["data"]
        return {"name": "submit_card", "arguments": annotation(), "call_id": "a" * 24}
    def invoke(r, target, fn):
        return cards.annotate_phase_card(body(r, raw), model=cards.PILOT_MODEL, call=fn, directory=target)
    def fail(**_):
        pytest.fail("Unexpected duplicate call")
    path = tmp_path / "store"
    done = invoke(fixture[0], path, submit)
    assert done["status"] == "completed" and not done["cached"]
    assert invoke(fixture[0], path, fail)["call_id"] == done["call_id"]
    with pytest.raises(ValueError, match="schema"):
        invoke(fixture[1], path, lambda **_: {"name": "submit_card", "arguments": {}})
    assert invoke(fixture[1], path, fail)["status"] == "pending-reconciliation"
    snapshot = cards.PhaseCardStore(path).export_snapshot()
    digest = sha256(json_bytes(snapshot))
    recovered = tmp_path / "recovered"
    store = cards.PhaseCardStore(recovered)
    with pytest.raises(ValueError, match="digest"):
        store.restore_snapshot(snapshot, expected_sha256="0" * 64)
    store.restore_snapshot(snapshot, expected_sha256=digest)
    store.restore_snapshot(snapshot, expected_sha256=digest)
    assert store.export_snapshot() == snapshot
    assert invoke(fixture[0], recovered, fail)["status"] == "cached"
    assert invoke(fixture[1], recovered, fail)["status"] == "pending-reconciliation"
