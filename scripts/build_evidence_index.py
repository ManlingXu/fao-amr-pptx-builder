"""Build the provider-neutral page index offline, with resumable per-edition extraction."""
from __future__ import annotations

import argparse
from contextlib import closing
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path, PureWindowsPath
import re
import sqlite3
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from presentation_search.brief_index import read_verified_manifest
from presentation_search.evidence_ingest import extract_pages
from presentation_search.evidence_metadata import publication_year
from presentation_search.providers.base import MAX_LIBRARY_FILES, read_bounded

# Bump when normalized record semantics change. Old immutable shards remain reusable
# by the version that produced them.
EXTRACTION_REVISION = 1


@dataclass(frozen=True)
class DocumentInput:
    source_id: str
    path: Path
    sha256: str | None
    source_uri: str | None
    language: str | None
    pages: tuple[int, ...] | None
    issued: str | None
    source_languages: tuple[str, ...]


def _inside(root, relative):
    if not isinstance(relative, str) or not relative or Path(relative).is_absolute() or PureWindowsPath(relative).drive:
        raise ValueError("A source file must be relative to the originals directory")
    if ".." in PureWindowsPath(relative).parts or ".." in Path(relative).parts:
        raise ValueError("Source paths must stay inside the originals directory")
    base = root.resolve(strict=True)
    path = (base / relative).resolve(strict=True)
    if not path.is_relative_to(base) or path.suffix.lower() not in {".pdf", ".pptx"}:
        raise ValueError("Source must be a PPTX or PDF inside the originals directory")
    return path


def _inputs(rows, root):
    if not isinstance(rows, list) or len(rows) > MAX_LIBRARY_FILES:
        raise ValueError("Invalid document list or document count")
    result, seen = [], set()
    for row in rows:
        key = row.get("source_id") if isinstance(row, dict) else None
        if not isinstance(key, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,119}", key):
            raise ValueError("Invalid source_id")
        if key.casefold() in seen:
            raise ValueError("Duplicate source_id: " + key)
        seen.add(key.casefold())
        digest = row.get("sha256")
        if digest is not None and (not isinstance(digest, str) or not re.fullmatch(r"[a-f0-9]{64}", digest)):
            raise ValueError("Invalid edition digest for " + key)
        pages = row.get("pages")
        if pages is not None and (not isinstance(pages, list) or not pages or
                any(type(p) is not int or p < 1 for p in pages) or len(set(pages)) != len(pages)):
            raise ValueError("Invalid or repeated page numbers for " + key)
        tags = row.get("source_languages") or []
        if not isinstance(tags, list) or any(not isinstance(t, str) or not re.fullmatch(
                r"[a-zA-Z]{2,8}(?:-[a-zA-Z0-9]{1,8})*", t) for t in tags):
            raise ValueError("Invalid source languages for " + key)
        issued = row.get("issued") or None
        if issued is not None:
            publication_year(issued)
            issued = str(issued)
        result.append(DocumentInput(key, _inside(root, row.get("file")), digest, row.get("source_uri"),
                                    row.get("language") or None, tuple(sorted(pages)) if pages else None,
                                    issued, tuple(tags)))
    return result


def local_inputs(manifest, root):
    """Operator-supplied local files. Explicit source IDs survive folder moves."""
    return _inputs(json.loads(manifest.read_text(encoding="utf-8-sig")), root)


def public_inputs(manifest, root, selection=None):
    """Use the existing downloader's verified.csv and its publisher edition digests."""
    rows = read_verified_manifest(manifest)
    by_id = {r["id"]: r for r in rows}
    if selection is not None and (not isinstance(selection, dict) or not selection or set(selection) - by_id.keys()):
        raise ValueError("Pilot selection contains missing or unknown verified sources")
    values = []
    for key in (selection if selection is not None else by_id):
        row = by_id[key]
        selected = selection[key] if selection is not None else {}
        if selection is not None and (not isinstance(selected, dict) or selected.get("sha256") != row["sha256"]
                                      or not selected.get("pages")):
            raise ValueError("Selected pages must specify the verified edition digest for " + key)
        languages = [tag.strip() for tag in (row.get("language") or "").split("/") if tag.strip()]
        language = "mul" if len(languages) > 1 else next(iter(languages), None)
        values.append({"source_id": key, "file": key + ".pptx", "sha256": row["sha256"],
                       "source_uri": row["source_page"], "language": language, "issued": row.get("issued"),
                       "source_languages": languages, "pages": selected.get("pages")})
    return _inputs(values, root)


def build_index(sources, output, cache, *, max_new_sources=None):
    """Publish one complete manifest atomically. An incomplete batch updates only its cache."""
    if max_new_sources is not None and max_new_sources < 1:
        raise ValueError("Batch size must be positive")
    if output.resolve() == cache.resolve() or any(s.path.resolve() in {output.resolve(), cache.resolve()} for s in sources):
        raise ValueError("Output, cache and original files must be distinct")
    cache.parent.mkdir(parents=True, exist_ok=True)
    output.parent.mkdir(parents=True, exist_ok=True)
    counters = {"parsed": 0, "reused": 0, "pages": 0, "published": False}
    with closing(sqlite3.connect(cache, timeout=30)) as db:
        db.execute("CREATE TABLE IF NOT EXISTS shards (key TEXT PRIMARY KEY, body BLOB NOT NULL, digest TEXT NOT NULL)")
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=output.parent, delete=False) as stream:
            temporary = Path(stream.name)
        try:
            with temporary.open("w", encoding="utf-8", newline="\n") as stream:
                stream.write('{"schema_version":1,"pages":[')
                for s in sources:
                    digest = hashlib.sha256(read_bounded(s.path)).hexdigest()
                    if s.sha256 and s.sha256 != digest:
                        raise ValueError("Source edition digest changed: " + s.source_id)
                    key = json.dumps([EXTRACTION_REVISION, s.source_id, digest, s.path.suffix.lower(),
                                      s.source_uri, s.language, s.pages, s.issued, s.source_languages], ensure_ascii=False)
                    row = db.execute("SELECT body, digest FROM shards WHERE key=?", (key,)).fetchone()
                    if row and hashlib.sha256(row[0]).hexdigest() == row[1]:
                        pages = json.loads(row[0])
                        counters["reused"] += 1
                    else:
                        if max_new_sources is not None and counters["parsed"] >= max_new_sources:
                            return counters
                        pages = extract_pages(s.path, s.source_id, expected_sha256=digest,
                                              page_numbers=s.pages, source_uri=s.source_uri, language=s.language)
                        for page in pages:
                            if s.issued:
                                page["issued"] = s.issued
                            if s.source_languages:
                                page["source_languages"] = list(s.source_languages)
                        blob = json.dumps(pages, ensure_ascii=False, separators=(",", ":")).encode()
                        with db:
                            db.execute("INSERT OR REPLACE INTO shards VALUES (?,?,?)",
                                       (key, blob, hashlib.sha256(blob).hexdigest()))
                        counters["parsed"] += 1
                    for page in pages:
                        if counters["pages"]:
                            stream.write(",")
                        json.dump(page, stream, ensure_ascii=False, separators=(",", ":"))
                        counters["pages"] += 1
                stream.write("]}\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, output)
            counters["published"] = True
            return counters
        finally:
            temporary.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    provider = parser.add_mutually_exclusive_group(required=True)
    provider.add_argument("--verified-csv", type=Path)
    provider.add_argument("--local-manifest", type=Path)
    parser.add_argument("--originals", type=Path, required=True)
    parser.add_argument("--selection", type=Path, help="Pinned source/page selection for a verified corpus")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--cache", type=Path, required=True)
    parser.add_argument("--max-new-sources", type=int)
    args = parser.parse_args()
    try:
        if args.local_manifest and args.selection:
            parser.error("Local manifests contain their own page selections")
        selected = json.loads(args.selection.read_text(encoding="utf-8")) if args.selection else None
        sources = (local_inputs(args.local_manifest, args.originals) if args.local_manifest else
                   public_inputs(args.verified_csv, args.originals, selected))
        reserved = [p.resolve() for p in (args.local_manifest, args.verified_csv, args.selection) if p]
        if args.out.resolve() in reserved or args.cache.resolve() in reserved:
            parser.error("Output and cache must be distinct from input manifests")
        print(json.dumps(build_index(sources, args.out, args.cache, max_new_sources=args.max_new_sources)))
    except (ValueError, OSError, sqlite3.Error) as exc:
        parser.exit(2, str(exc) + "\n")


if __name__ == "__main__":
    main()
