import base64
import hashlib
import http.client
import json
import threading

import pytest


def digest(blob):
    return hashlib.sha256(blob).hexdigest()


def test_blueprint_is_a_separate_free_service_with_secret_reference():
    from pathlib import Path
    deploy = Path(__file__).resolve().parents[1] / "deploy/render"
    blueprint = (deploy / "native-staging.repo.yaml").read_text()
    assert blueprint.count("  - type: web") == 1
    assert "plan: free" in blueprint and "envVarKey: OPENAI_API_KEY" in blueprint
    assert "dockerfilePath: ./deploy/render/Dockerfile.staging" in blueprint
    docker = (deploy / "Dockerfile.staging").read_text()
    assert "ARG OPENAI_API_KEY" not in docker and "ARG PPT_STAGE_CAPSULE_KEY" not in docker


def fixtures(tmp_path):
    release, pilot = tmp_path / "release", tmp_path / "pilot"
    release.mkdir()
    pilot.mkdir()
    records = {}
    for name in ("search.sqlite", "coverage.json", "verified.csv"):
        blob = ("sensitive corpus " + name).encode()
        (release / name).write_bytes(blob)
        records[name] = {"sha256": digest(blob), "bytes": len(blob)}
    receipt = {"releaseFiles": records}
    semantic = tmp_path / "ranker.json"
    semantic.write_text(json.dumps({"database_sha256": records["search.sqlite"]["sha256"]}))
    pins = {}
    for page in range(1, 13):
        stem = "a" * 64 + "-p" + str(page)
        blobs = {"png": b"fixture image " + str(page).encode(), "json": b'{"ok":true}'}
        for ext, blob in blobs.items():
            (pilot / (stem + "." + ext)).write_bytes(blob)
        pins[stem] = {"imageSha256": digest(blobs["png"]), "objectiveSha256": digest(blobs["json"])}
    return release, semantic, pilot, receipt, pins


def test_only_exact_verified_members_survive_authenticated_unpack(tmp_path):
    from scripts.stage_capsule import seal, unpack
    release, semantic, pilot, receipt, pins = fixtures(tmp_path)
    key = base64.b64encode(b"z" * 32).decode()
    blob = tmp_path / "sealed"
    record = seal(release, semantic, pilot, receipt, pins, key, blob)
    assert b"sensitive corpus" not in blob.read_bytes()
    for bad_key, bad_digest in [(base64.b64encode(b"b" * 32).decode(), record["manifest_sha256"]), (key, "c" * 64)]:
        with pytest.raises(ValueError):
            unpack(blob, tmp_path / "refused", receipt, pins, bad_key, record["capsule_sha256"], bad_digest)
        assert not (tmp_path / "refused").exists()
    unpack(blob, tmp_path / "ready", receipt, pins, key, record["capsule_sha256"], record["manifest_sha256"])
    assert (tmp_path / "ready/release/search.sqlite").read_bytes() == (release / "search.sqlite").read_bytes()
    assert len(list((tmp_path / "ready/pilot").iterdir())) == 24
    (release / "verified.csv").write_bytes(b"changed")
    with pytest.raises(ValueError):
        seal(release, semantic, pilot, receipt, pins, key, tmp_path / "bad")


def test_transfer_only_accepts_one_bounded_authenticated_digest(tmp_path):
    from scripts.stage_transfer import server
    from scripts.stage_capsule import MAGIC
    blob = MAGIC + b"x" * 80
    token = "fixture-" * 8
    srv = server(("127.0.0.1", 0), tmp_path / "sealed", token, digest(blob))
    thread = threading.Thread(target=srv.serve_forever)
    thread.start()
    def request(method, name, data=b"", auth=None):
        conn = http.client.HTTPConnection(*srv.server_address, timeout=5)
        try:
            conn.request(method, name, data, {"Authorization": "Bearer " + auth} if auth else {})
            res = conn.getresponse()
            return res.status, res.read()
        finally:
            conn.close()
    try:
        route = "/stage-capsule/" + digest(blob)
        assert request("GET", "/healthz")[0] == 200
        assert request("PUT", route, blob)[0] == 403
        assert request("PUT", route, b"wrong", token)[0] == 400
        assert request("GET", route)[0] == 404
        assert request("PUT", route, blob, token)[0] == 201
        assert request("GET", route) == (200, blob)
        assert request("PUT", route, blob, token)[0] == 204
        assert request("GET", "/stage-capsule/" + "f" * 64)[0] == 404
    finally:
        srv.shutdown()
        srv.server_close()
        thread.join()
