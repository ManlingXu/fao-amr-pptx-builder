import json
import shutil
from threading import Event, Thread

import pytest

from presentation_search import knowledge_cards as cards


BUNDLE = cards.PILOT_DIR / "bundle"


def locator(index):
    s = cards.load_pilot()[index]
    return s["sourceId"], s["sha256"], s["originalSlide"]


def reply(**kwargs):
    assert kwargs["png_bytes"].startswith(b"\x89PNG")
    assert kwargs["evidence"]["locator"]["sourceId"]
    assert kwargs["model"] == cards.PILOT_MODEL
    return {"visualKinds": ["text"], "layout": "two-column", "role": "context",
            "visualDescription": "Simulated observation.", "readingGuidance": "Simulated guidance.",
            "caveats": [], "visuallySupportedFields": ["f1"]}


def test_offline_pilot_holds_original_source_fields_and_separates_model_observations(tmp_path):
    store = cards.KnowledgeCardStore(tmp_path)
    stats = cards.annotate_pilot(BUNDLE, store, cards.PILOT_MODEL)
    assert stats == {"total": 12, "calls": 0, "offline": 12, "pending": 0, "cached": 0}
    kinds = set()
    for i in range(12):
        stored = store.lookup(*locator(i))
        objective = stored["objective"]
        kinds.update(objective["modalities"])
        assert objective["rights"]["permitted"] and objective["rights"]["licenseUrl"]
        assert stored["visualAnnotation"] is None
        field, = objective["checkedFields"]
        obj = next(o for o in objective["objects"] if o["object_id"] == field["objectId"])
        assert field["excerpt"] in " ".join(obj["text"].split())
        tool = store.lookup_tool_card(*locator(i))
        assert "objects" not in tool and "attribution" not in tool and "notes" not in tool
    assert kinds == {"chart", "table", "text", "notes", "image"}
    assert store.lookup("other", "0" * 64, 1) is None
    assert store.lookup(locator(0)[0], "0" * 64, locator(0)[2]) is None


def test_cached_vision_skips_dispatch_after_restart_and_invalidates_changed_prompt(tmp_path, monkeypatch):
    store = cards.KnowledgeCardStore(tmp_path)
    stats = cards.annotate_pilot(BUNDLE, store, cards.PILOT_MODEL, reply, max_calls=2)
    assert (stats["calls"], stats["offline"]) == (2, 10)
    reopened = cards.KnowledgeCardStore(tmp_path)
    rest = cards.annotate_pilot(BUNDLE, reopened, cards.PILOT_MODEL, reply)
    assert rest["calls"] == 10 and rest["cached"] == 2
    assert cards.annotate_pilot(BUNDLE, reopened, cards.PILOT_MODEL, reply)["cached"] == 12
    full = reopened.lookup(*locator(0))
    assert full["visualAnnotation"]["readingGuidance"] == "Simulated guidance."
    saved = reopened.export_observations()
    assert len(saved) == 12 and saved[0]["cacheIdentity"] == full["cacheIdentity"]
    assert saved[0]["status"] == "model-observed-unreviewed"
    assert saved[0]["visualAnnotation"] == full["visualAnnotation"]
    tool = reopened.lookup_tool_card(*locator(0))
    assert tool["visualAnnotation"]["status"] == "model-observed-unreviewed"
    assert "Simulated" not in json.dumps(tool)
    assert tool["renderInspection"]["imageSha256"] == full["cacheIdentity"]["imageSha256"]
    monkeypatch.setattr(cards, "VISION_INSTRUCTIONS", cards.VISION_INSTRUCTIONS + " Revision.")
    assert reopened.lookup(*locator(0))["visualAnnotation"] is None
    assert cards.annotate_pilot(BUNDLE, reopened, cards.PILOT_MODEL, reply, max_calls=1)["calls"] == 1


@pytest.mark.parametrize("suffix", [".png", ".json"])
def test_tampering_on_last_page_fails_before_first_dispatch(tmp_path, suffix):
    bundle = tmp_path / "bundle"
    shutil.copytree(BUNDLE, bundle)
    (bundle / (cards.file_stem(cards.load_pilot()[-1]) + suffix)).write_bytes(b"modified data")
    with pytest.raises(ValueError, match="digest"):
        cards.annotate_pilot(bundle, cards.KnowledgeCardStore(tmp_path / "store"), cards.PILOT_MODEL,
                             lambda **kw: pytest.fail("unverified source was dispatched"))


def test_invalid_annotation_remains_reserved_after_dispatch(tmp_path):
    store = cards.KnowledgeCardStore(tmp_path)
    with pytest.raises(ValueError, match="schema"):
        cards.annotate_pilot(BUNDLE, store, cards.PILOT_MODEL, lambda **kw: {"unsafe": True})
    result = cards.annotate_pilot(BUNDLE, store, cards.PILOT_MODEL, reply)
    assert (result["pending"], result["calls"]) == (1, 11)
    assert store.lookup_tool_card(*locator(0))["visualAnnotation"] is None


def test_overlapping_calls_reserve_each_paid_input_once(tmp_path):
    store = cards.KnowledgeCardStore(tmp_path)
    sent, resume = Event(), Event()
    results = []

    def wait_for_peer(**kwargs):
        sent.set()
        assert resume.wait(10)
        return reply(**kwargs)

    runner = Thread(target=lambda: results.append(cards.annotate_pilot(
        BUNDLE, store, cards.PILOT_MODEL, wait_for_peer, max_calls=1)))
    runner.start()
    try:
        assert sent.wait(10)
        other = cards.annotate_pilot(BUNDLE, store, cards.PILOT_MODEL, reply)
        assert other["calls"] == 11 and other["pending"] == 1
    finally:
        resume.set()
        runner.join(10)
    assert results[0]["calls"] == 1
    assert cards.annotate_pilot(BUNDLE, store, cards.PILOT_MODEL, reply)["cached"] == 12


def test_calls_beyond_the_bounded_pilot_and_unpinned_model_are_rejected(tmp_path):
    store = cards.KnowledgeCardStore(tmp_path)
    for model, maximum in [(cards.PILOT_MODEL, 13), ("another-model", 12)]:
        with pytest.raises(ValueError):
            cards.annotate_pilot(BUNDLE, store, model, reply, max_calls=maximum)
