import csv
import hashlib
import io
from pathlib import Path

import pytest

from presentation_search.original_cache import OriginalCache


def test_pinned_original_cache_checks_bytes_and_reuses_only_matching_editions(tmp_path):
    data = (Path(__file__).parents[1] / "data/presentations/One_Health_Methodology.pptx").read_bytes()
    sha = hashlib.sha256(data).hexdigest()
    catalog = tmp_path / "public.csv"
    with catalog.open("w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["id", "title", "source_page", "download_url", "sha256"])
        writer.writerow(["source", "Example", "https://example.org/page", "https://example.org/file", sha])
    calls = []

    def fetch(request, *, timeout):
        calls.append(request.full_url)
        response = io.BytesIO(data)
        response.headers = {}
        return response

    cache = OriginalCache(catalog, tmp_path / "cache", len(data), opener=fetch)
    with cache.open("source", sha) as path:
        assert path.read_bytes() == data
        with cache.open("source", sha) as same:
            assert same == path
    assert calls == ["https://example.org/file"]
    with pytest.raises(ValueError, match="pinned"):
        with cache.open("source", "0" * 64):
            pytest.fail("wrong edition")
    assert len(calls) == 1


def test_publisher_failure_eviction_and_restart(tmp_path, monkeypatch):
    from urllib.error import HTTPError

    originals = sorted((Path(__file__).parents[1] / "data/presentations").glob("*.pptx"))[:2]
    data = {str(i): p.read_bytes() for i, p in enumerate(originals)}
    assert len(data) == 2
    checksums = {i: hashlib.sha256(blob).hexdigest() for i, blob in data.items()}
    path = tmp_path / "catalog.csv"
    with path.open("w", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["id","title","source_page","download_url","sha256"])
        for i in data:
            writer.writerow([i, "Offline training", "https://example.org/page", "https://example.org/" + i, checksums[i]])

    clock = [1000.0]
    monkeypatch.setattr("presentation_search.original_cache.monotonic", lambda: clock[0])
    calls = []
    failures = {"1"}
    def fetch(request, *, timeout):
        i = request.full_url.rsplit("/", 1)[-1]
        calls.append(i)
        if i in failures:
            raise HTTPError(request.full_url, 403, "Restricted", {}, None)
        response = io.BytesIO(data[i])
        response.headers = {}
        return response

    directory = tmp_path / "cache"
    size = max(map(len, data.values()))
    cache = OriginalCache(path, directory, size, opener=fetch)
    with cache.open("0", checksums["0"]) as first:
        with pytest.raises(HTTPError):
            with cache.open("1", checksums["1"]):
                pytest.fail("unavailable publisher should decline the request")
        with pytest.raises(ValueError, match="temporarily unavailable"):
            with cache.open("1", checksums["1"]):
                pytest.fail("the same publisher should not be retried immediately")
        assert calls == ["0","1"]
        failures.clear()
        clock[0] += 61
        with pytest.raises(ValueError, match="capacity"):
            with cache.open("1", checksums["1"]):
                pytest.fail("leased file should remain available")
        assert first.read_bytes() == data["0"]
    with cache.open("1", checksums["1"]) as second:
        assert not first.exists()
        assert second.read_bytes() == data["1"]
    previous_calls = len(calls)
    with OriginalCache(path, directory, size, opener=fetch).open("1", checksums["1"]):
        assert len(calls) == previous_calls
    with OriginalCache(path, tmp_path / "cold", size, opener=fetch).open("1", checksums["1"]):
        assert len(calls) == previous_calls + 1
    assert list(directory.iterdir()) == [second]
