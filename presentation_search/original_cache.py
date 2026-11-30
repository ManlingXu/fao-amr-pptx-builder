"""Single-process, size-bounded cache for hash-pinned public PowerPoints."""
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock
from urllib.parse import urlsplit
from urllib.request import urlopen

from scripts.fetch_public_corpus import digest, download_deck, read_catalog


class OriginalCache:
    def __init__(self, catalogue, directory, max_bytes, opener=urlopen):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.rows = {r["id"]: r for r in read_catalog(Path(catalogue))}
        self.max_bytes = max_bytes
        self.opener = opener
        self.lock = Lock()
        self.leases = {}

    @contextmanager
    def open(self, source_id, sha256):
        row = self.rows.get(source_id)
        if not row or not sha256 or row["sha256"] != sha256 or urlsplit(row["download_url"]).scheme != "https":
            raise ValueError("No matching pinned public download for this source edition.")
        # Keep transfers inside this process coordinated. Leases stop another
        # session evicting a file while it is being read or copied into a job.
        with self.lock:
            path = self.directory / (sha256 + ".pptx")
            if not path.is_file() or digest(path) != sha256:
                with TemporaryDirectory(dir=self.directory) as folder:
                    work = Path(folder)
                    cache = work / "download"
                    cache.mkdir()
                    download_deck(row, self.opener, cache, work)
                    blob = cache / path.name
                    size = blob.stat().st_size
                    files = sorted((p for p in self.directory.glob("*.pptx") if p != path),
                                   key=lambda p: p.stat().st_mtime_ns)
                    total = size + sum(p.stat().st_size for p in files)
                    evict = []
                    for old in files:
                        if total <= self.max_bytes:
                            break
                        if old not in self.leases:
                            total -= old.stat().st_size
                            evict.append(old)
                    if total > self.max_bytes:
                        raise ValueError("The public original cache has insufficient free capacity.")
                    for old in evict:
                        old.unlink()
                    blob.replace(path)
            path.touch()
            self.leases[path] = self.leases.get(path, 0) + 1
        try:
            yield path
        finally:
            with self.lock:
                self.leases[path] -= 1
                if not self.leases[path]:
                    del self.leases[path]
