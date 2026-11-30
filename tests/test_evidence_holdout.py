from pathlib import Path

import pytest

pytest.importorskip("numpy")
from scripts.compare_evidence_retrieval import (CorpusVectors, check_labels, fuse, metrics,
                                               read_holdout, split_query)


def test_corpus_vector_order_and_out_of_vocabulary_abstention():
    pages = [
        {"source_id": "a", "page_number": 1, "title": "Copper budget", "objects": []},
        {"source_id": "b", "page_number": 2, "title": "Regional workshop", "objects": []},
    ]
    for latent in (False, True):
        model = CorpusVectors(pages, latent=latent)
        assert model.search("workshop")[0] == ("b", 2)
        assert model.search("galaxy") == []


def test_rrf_counts_one_vote_per_ranker_and_multi_target_metrics_are_strict():
    a, b, c = ("a", 1), ("b", 1), ("c", 1)
    assert fuse([[a, b, c], [b, c, a]])[:2] == [b, a]
    assert metrics({a, b}, [a, c])["recall_at_5"] == 0.5
    assert metrics({a, b}, [a, c])["all_at_5"] == 0
    assert split_query("milk budget and animal sales and rules") == ["milk budget", "animal sales and rules"]
    assert split_query("milk and") == []


def test_frozen_targets_require_the_named_page_and_text_witness():
    report = {"cases": [{"id": "t", "targets": [{"source_id": "s", "page_number": 1, "witness": "public finance"}]}]}
    page = {"source_id": "s", "page_number": 1, "objects": [{"kind": "text", "text": "Public finance and spend"}]}
    assert check_labels(report, [page]) == 1
    with pytest.raises(ValueError):
        check_labels(report, [{**page, "page_number": 2}])
    path = Path(__file__).resolve().parents[1] / "examples/evidence_pilot/holdout-v1.json"
    assert len(read_holdout(path)["cases"]) == 22
