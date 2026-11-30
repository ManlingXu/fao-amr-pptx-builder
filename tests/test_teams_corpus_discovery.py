from fastapi.testclient import TestClient

from scripts.serve_studio import StudioHost, create_app
from test_studio_evidence import library


def test_search_can_find_rights_held_pages_without_changing_the_deck(tmp_path):
    kw, _, _ = library(tmp_path)
    host = StudioHost(tmp_path, tmp_path / "sessions", tmp_path / "ledger", **kw)
    with TestClient(create_app(host), base_url="http://localhost") as client:
        client.get("/api/session")
        result = client.post("/api/chat", json={"message": "Find original slides about participating farms"})
        assert result.status_code == 200
        data = result.json()
        assert data["citations"] and data["slides"] == [] and not data["topic"]
        assert all(c["sourceSha256"] and c["page"] and c["sourceUrl"] for c in data["citations"])
        assert all(c["reuseStatus"] == "rights review required" for c in data["citations"])
