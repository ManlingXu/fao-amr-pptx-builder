import json
from pathlib import Path

from fastapi.testclient import TestClient

from presentation_search.api import create_app
from presentation_search.config import Settings
from presentation_search.search import SearchIndex


SEARCH = "/api/v1/evidence/search"
DETAIL = "/api/v1/evidence/pages/"
AUTH = {"X-API-Key": "synthetic-fixture"}


def client_for(tmp_path, path):
    settings = Settings(auth_mode="api_key", copilot_api_key=AUTH["X-API-Key"],
                        evidence_index_path=path, drafts_path=tmp_path / "drafts")
    return TestClient(create_app(index=SearchIndex(), settings=settings))


def test_api_protects_index_and_sanitizes_unavailable_manifest(tmp_path):
    path = tmp_path / "private-evidence.json"
    client = client_for(tmp_path, path)
    for route in (SEARCH + "?q=chart", DETAIL + "missing"):
        assert client.get(route).status_code == 401
        response = client.get(route, headers=AUTH)
        assert response.status_code == 503
        assert path.name not in response.text
    path.write_text('{"schema_version":1,"pages":[]}', encoding="utf-8")
    assert client.get(SEARCH, params={"q": "chart"}, headers=AUTH).json()["results"] == []
    assert client.get(DETAIL + "missing", headers=AUTH).status_code == 404
    path.write_text('{"schema_version":1,"pages":[{}]}', encoding="utf-8")
    assert client.get(SEARCH, params={"q": "chart"}, headers=AUTH).status_code == 503
    assert client.get(SEARCH, params={"q": "chart"}, headers={"X-API-Key": "wrong"}).status_code == 401


def test_api_search_and_object_detail_across_replaced_manifest(tmp_path):
    path = tmp_path / "index.json"
    page_id = "ev1-" + "a" * 64 + ":p3"
    page = {"page_id": page_id, "source_id": "public-report", "source_sha256": "f" * 64,
            "title": "Survey", "kind": "pdf", "page_number": 3, "language": "en", "issued": 2024,
            "objects": [{"object_id": page_id + ":o2", "text": "Annual trend", "kind": "text"}]}
    path.write_text(json.dumps({"schema_version": 1, "pages": [page]}), encoding="utf-8")
    client = client_for(tmp_path, path)
    response = client.get(SEARCH, params={"q": "trend", "language": "en", "kind": "pdf"}, headers=AUTH)
    assert response.status_code == 200
    hit, = response.json()["results"]
    assert hit["matched_objects"][0]["object_id"] == page_id + ":o2"
    assert client.get(SEARCH, params={"q": "trend", "min_year": 2025}, headers=AUTH).json()["results"] == []
    assert client.get(SEARCH, params={"q": "trend", "min_year": 99}, headers=AUTH).status_code == 422
    detail = client.get(DETAIL + hit["page_id"], headers=AUTH)
    assert detail.status_code == 200 and detail.json() == {**page, "issued": "2024"}
    assert client.get(SEARCH, params={"q": "   "}, headers=AUTH).status_code == 422
    assert client.get(SEARCH, params={"q": "x", "limit": 51}, headers=AUTH).status_code == 422
    replacement = tmp_path / "next.json"
    replacement.write_text('{"schema_version":1,"pages":[]}', encoding="utf-8")
    replacement.replace(path)
    assert client.get(DETAIL + hit["page_id"], headers=AUTH).status_code == 404


def test_read_only_connector_matches_runtime_routes_parameters_and_shapes(tmp_path):
    client = client_for(tmp_path, None)
    assert client.get(SEARCH, params={"q": "report"}, headers=AUTH).status_code == 503
    schema = client.get("/openapi.json").json()
    spec_path = Path(__file__).resolve().parents[1] / "integrations/copilot-studio/evidence-api-key.swagger.json"
    spec = json.loads(spec_path.read_text(encoding="utf-8"))
    assert set(spec["paths"]) == {SEARCH, DETAIL + "{page_id}"}
    assert spec["security"] == [{"ApiKey": []}]
    assert spec["securityDefinitions"]["ApiKey"]["name"] == "X-API-Key"
    for path, actions in spec["paths"].items():
        assert list(actions) == ["get"]
        remote = schema["paths"][path]["get"]
        assert remote["operationId"] == actions["get"]["operationId"]
        runtime_params = {p["name"] for p in remote["parameters"] if p["in"] != "header"}
        assert runtime_params == {p["name"] for p in actions["get"]["parameters"]}
        model = remote["responses"]["200"]["content"]["application/json"]["schema"]["$ref"].split("/")[-1]
        assert actions["get"]["responses"]["200"]["schema"]["$ref"] == "#/definitions/" + model
    for name, definition in spec["definitions"].items():
        assert set(definition["properties"]) == set(schema["components"]["schemas"][name]["properties"])
