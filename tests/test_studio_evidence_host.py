import json
import sqlite3

import pytest

from scripts.serve_studio import Budget, StudioHost
from fastapi.testclient import TestClient
from scripts.serve_studio import create_app


def test_index_shared_between_sessions_and_replacement_requires_new_plan(tmp_path):
    manifest = tmp_path / "pages.json"
    sources = tmp_path / "sources.json"
    manifest.write_text('{"schema_version":1,"pages":[]}', encoding="utf-8")
    sources.write_text("[]", encoding="utf-8")
    host = StudioHost(tmp_path, tmp_path / "sessions", tmp_path / "ledger",
                      evidence_manifest=manifest, evidence_catalogue=sources, originals_dir=tmp_path)
    _, a = host.new("user")
    _, b = host.new("user")
    assert a.state is not b.state
    assert a.service.evidence is b.service.evidence
    manifest.write_text(json.dumps({"schema_version": 1, "pages": []}, indent=4), encoding="utf-8")
    with pytest.raises(ValueError, match="changed"):
        a.service.snapshot(a.state)
    _, c = host.new("user")
    assert c.service.evidence is not a.service.evidence


def test_every_budget_connection_is_closed(tmp_path, monkeypatch):
    opened = []
    connect = sqlite3.connect

    def track(path):
        db = connect(path)
        opened.append(db)
        return db

    monkeypatch.setattr(sqlite3, "connect", track)
    budget = Budget(tmp_path / "ledger.sqlite")
    assert budget.reserve("offline fixture", 12)
    assert budget.usage()["model_calls"] == 1
    for db in opened:
        with pytest.raises(sqlite3.ProgrammingError):
            db.execute("SELECT 1")


def test_render_teams_staging_serves_actual_assets_and_offline_binding(tmp_path):
    host = StudioHost(tmp_path, tmp_path / "sessions", tmp_path / "ledger")
    with pytest.raises(ValueError, match="evidence"):
        create_app(host, render_teams=True)
    host.evidence_config = {"evidence_manifest": "configured"}
    with TestClient(create_app(host, render_teams=True), base_url="http://localhost") as client:
        from scripts.serve_studio import ROOT
        assert client.get("/").content == (ROOT / "deploy/render/vendor/studio/dist/index.html").read_bytes()
        assert "NATIVE_TEAMS" in client.get("/edition.js").text
        assert client.get("/api/live/turn").status_code == 404


def test_release_readiness_is_sessionless_and_declines_empty_indexes(tmp_path, monkeypatch):
    manifest = tmp_path / "pages.json"
    catalogue = tmp_path / "sources.json"
    manifest.write_text('{"schema_version":1,"pages":[]}')
    catalogue.write_text('[]')
    host = StudioHost(tmp_path, tmp_path / "sessions", tmp_path / "ledger",
                      evidence_manifest=manifest, evidence_catalogue=catalogue, originals_dir=tmp_path)
    with TestClient(create_app(host, render_teams=True), base_url="http://localhost") as client:
        assert client.get("/internal/ready").status_code == 503
        monkeypatch.setattr(host, "evidence", lambda: type("Loaded", (), {"pages":{"p":1}})())
        assert client.get("/internal/ready").status_code == 204
        assert not host.sessions and not list(host.workspace.iterdir())
        assert host.budget.usage()["model_calls"] == 0
