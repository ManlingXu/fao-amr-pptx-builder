import json

from fastapi.testclient import TestClient

from scripts.serve_studio import StudioHost, create_app
from test_studio_evidence import library


def test_draft_bytes_and_render_cache_are_scoped_to_the_pinned_version(tmp_path, monkeypatch):
    config, pages, _ = library(tmp_path)
    catalogue = config["evidence_catalogue"]
    records = json.loads(catalogue.read_text())
    for row in records:
        row["license"] = "CC BY 4.0"
        row["reuse_approval"] = {"decision":"allow","scope":"whole-slide","pages":[1,2,3],
                                 "source_id":row["source_id"],"source_sha256":row["sha256"],
                                 "reviewer":"Fixture author","reference":"Synthetic fixture"}
    catalogue.write_text(json.dumps(records))
    monkeypatch.delenv("PPT_STUDIO_USER_PASSWORD", raising=False)
    monkeypatch.setattr("scripts.serve_studio.MAX_PREVIEW_SNAPSHOTS", 2)
    host = StudioHost(tmp_path, tmp_path/"sessions", tmp_path/"ledger", **config)
    handles = []
    with TestClient(create_app(host,render_teams=True),base_url="http://localhost") as client:
        client.get("/api/session").raise_for_status()
        for i, page in enumerate(pages[:3]):
            selection = [{k:page[k] for k in ("source_id","source_sha256","page_number")}]
            plan = client.post("/api/chat",json={"message":"Annual survey","selection":selection}).json()
            preview = client.get(plan["preview_pptx_url"])
            preview.raise_for_status()
            handle = preview.headers["content-location"]
            assert client.head(plan["preview_pptx_url"]).headers["content-location"] == handle
            assert client.get(handle).content == preview.content
            assert handle not in handles
            if i == 0:
                original = preview.content
                pinned = next(iter(host.sessions.values())).files[(handle.split("/")[-2],"brief.pptx")]
                (pinned.parent/"rendered").mkdir()
            if i == 1:
                assert client.get(handles[0]).content == original
            handles.append(handle)
        assert client.get(handles[0]).status_code == 404
        assert not pinned.parent.exists()
        assert client.get(handles[1]).is_success
        with TestClient(client.app,base_url="http://localhost") as other:
            other.get("/api/session").raise_for_status()
            assert other.get(handles[-1]).status_code == 404
