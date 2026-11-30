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
