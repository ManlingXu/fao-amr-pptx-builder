import hashlib
import json

import pytest
from presentation_search.evidence_disk import build_search_db, open_evidence_index
from test_evidence_disk import records


def test_learned_ranking_is_index_bound_and_preserves_every_original_locator(tmp_path):
    source = tmp_path / "pages.json"
    source.write_text(json.dumps({"schema_version":1,"pages":records()}))
    db = tmp_path / "search.sqlite"
    build_search_db(source,db)
    baseline = open_evidence_index(db)
    query="poultry"
    original = baseline.search(query)
    assert original["results"]
    vectors={row["page_id"]:[0,1] for row in records()}
    vectors[original["results"][0]["page_id"]]=[1,0]
    model=tmp_path/"ranker.json"
    params={"version":1,"database_sha256":hashlib.sha256(db.read_bytes()).hexdigest(),"dimensions":2,
            "terms":{"poultry":[1.0,[127,0]]},"pages":{k:[127*a for a in v] for k,v in vectors.items()}}
    model.write_text(json.dumps(params))
    learned=open_evidence_index(db,semantic_model=model)
    response=learned.search(query)
    assert response["strategy"]=="fts5-lsa-rerank-v1"
    assert response["results"][0]["semanticSimilarity"]==1.0
    assert {s["page_id"] for s in response["results"]}=={s["page_id"] for s in original["results"]}
    assert learned.search("unknownoutofvocabulary")["results"]==[]
    params["database_sha256"]="0"*64
    model.write_text(json.dumps(params))
    with pytest.raises(ValueError,match="digest"):
        open_evidence_index(db,semantic_model=model)
