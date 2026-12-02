"""Open an immutable evidence snapshot or build a compact SQLite/FTS5 search database."""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import tempfile
import zlib
from contextlib import closing
from functools import lru_cache
from pathlib import Path
from threading import Lock

from .evidence_metadata import publication_year
from .evidence_search import EvidenceIndex, MAX_RESULTS, _aliases, _field, _fold, _snapshot, _terms

DISK_STRATEGY = "fts5-lexical-concept-v1"
_SCHEMA = """
CREATE TABLE header(version INTEGER NOT NULL);
INSERT INTO header VALUES(1);
CREATE TABLE pages(id INTEGER PRIMARY KEY, page_id TEXT UNIQUE NOT NULL, source_id TEXT NOT NULL,
    digest TEXT NOT NULL, ordinal INTEGER NOT NULL, kind TEXT NOT NULL, section_id TEXT, issued TEXT,
    year INTEGER, languages TEXT NOT NULL, kinds TEXT NOT NULL, payload BLOB NOT NULL,
    UNIQUE(source_id, digest, ordinal));
CREATE VIRTUAL TABLE page_terms USING fts5(title, body, meta, content='');
CREATE TABLE decks(id INTEGER PRIMARY KEY, source_id TEXT NOT NULL, digest TEXT NOT NULL, title TEXT,
    publisher TEXT, kind TEXT, page_count INTEGER, UNIQUE(source_id,digest));
CREATE VIRTUAL TABLE deck_terms USING fts5(title, body, meta, content='');
"""


class _JSONStream:
    """Read one JSON member at a time, allowing whitespace and arbitrary header order."""
    def __init__(self, stream):
        self.stream, self.buf, self.eof = stream, "", False
        self.decoder = json.JSONDecoder()

    def more(self):
        chunk = self.stream.read(256 * 1024)
        self.buf += chunk
        self.eof = not chunk

    def peek(self):
        self.buf = self.buf.lstrip()
        while not self.buf and not self.eof:
            self.more()
            self.buf = self.buf.lstrip()
        return self.buf[:1]

    def take(self, char):
        if self.peek() != char:
            raise ValueError("Invalid evidence manifest structure")
        self.buf = self.buf[1:]

    def value(self):
        self.peek()
        while True:
            try:
                value, end = self.decoder.raw_decode(self.buf)
                if end < len(self.buf) or self.eof:
                    self.buf = self.buf[end:]
                    return value
            except json.JSONDecodeError:
                if self.eof:
                    raise ValueError("Truncated or invalid evidence manifest") from None
            self.more()


def _manifest_pages(stream):
    reader = _JSONStream(stream)
    reader.take("{")
    keys, version = set(), None
    while reader.peek() != "}":
        k = reader.value()
        if not isinstance(k,str) or k in keys:
            raise ValueError("Invalid manifest header")
        keys.add(k)
        reader.take(":")
        if k == "pages":
            reader.take("[")
            while reader.peek() != "]":
                yield reader.value()
                if reader.peek() == "]":
                    break
                reader.take(",")
                if reader.peek() == "]":
                    raise ValueError("Trailing comma after page")
            reader.take("]")
        else:
            value = reader.value()
            if k == "schema_version":
                version = value
        if reader.peek() == "}":
            break
        reader.take(",")
        if reader.peek() == "}":
            raise ValueError("Trailing comma after member")
    reader.take("}")
    if reader.peek() or "pages" not in keys or type(version) is not int or version != 1:
        raise ValueError("Unsupported evidence manifest")


def _encoded(term):
    # Single ASCII FTS token, including for controlled aliases and unsegmented CJK.
    return "x" + term.encode("utf-8").hex()


def _fts_text(terms):
    return " ".join(_encoded(t) for t in sorted(terms) if len(t) <= 256)


def _query(query):
    if not isinstance(query,str) or not 1 <= len(query.strip()) <= 1000:
        raise ValueError("Query must contain 1 to 1000 characters")
    normalized = _fold(query.strip())
    terms = _terms(normalized) | {"@" + name for name,_ in _aliases(normalized)}
    if not any(c.isalnum() for c in normalized):
        raise ValueError("Query must include a letter or number")
    return " OR ".join(_fts_text(terms).split())


def _format(kinds):
    return "\x1f" + "\x1f".join(sorted(set(kinds))) + "\x1f"


def build_search_db(manifest, output, sources=None):
    """Build from version-1 page JSON and atomically replace the completed snapshot."""
    source, target = Path(manifest), Path(output)
    if source.resolve() == target.resolve():
        raise ValueError("Use a distinct output database")
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=target.name+".",suffix=".partial",dir=target.parent)
    os.close(fd)
    temporary = Path(name)
    decks = {}
    page_count = 0
    try:
        with closing(sqlite3.connect(temporary)) as db, source.open(encoding="utf-8-sig") as stream:
            db.executescript(_SCHEMA)
            with db:
                for raw in _manifest_pages(stream):
                    page = _snapshot(raw)
                    sid, digest = page["source_id"], page["source_sha256"]
                    source_row = (sources or {}).get(sid, {})
                    if source_row and source_row.get("sha256") != digest:
                        raise ValueError("Catalogue and page source edition disagree")
                    key = sid, digest
                    deck = decks.setdefault(key, {"body":set(), "count":0, "meta":source_row, "kind":page["kind"]})
                    deck["count"] += 1
                    body = set()
                    for obj in page["objects"]:
                        body.update(_field(obj["text"])[1])
                        body.update(_field(obj["kind"])[1])
                    title = _field(page["title"])[1]
                    meta = _field(" ".join(str(page.get(k,"") or "") for k in
                                          ("source_id","section_title","language","kind")))[1]
                    deck["body"].update(title | body)
                    langs = [page.get("language",""), *page.get("source_languages",())]
                    issued = page.get("issued")
                    payload = zlib.compress(json.dumps(page,ensure_ascii=False,separators=(",",":")).encode(),3)
                    row = db.execute("INSERT INTO pages(page_id,source_id,digest,ordinal,kind,section_id,issued,"
                                     "year,languages,kinds,payload) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                                     (page["page_id"],sid,digest,page["page_number"],page["kind"],
                                      page.get("section_id"),issued,publication_year(issued) if issued else None,
                                      _format(t.casefold() for t in langs),_format(o["kind"] for o in page["objects"]),payload))
                    db.execute("INSERT INTO page_terms(rowid,title,body,meta) VALUES(?,?,?,?)",
                               (row.lastrowid,_fts_text(title),_fts_text(body),_fts_text(meta)))
                    page_count += 1
                for (sid,digest), deck in sorted(decks.items()):
                    meta = deck["meta"]
                    title, publisher = meta.get("title") or sid, meta.get("publisher") or ""
                    row = db.execute("INSERT INTO decks(source_id,digest,title,publisher,kind,page_count) "
                                     "VALUES(?,?,?,?,?,?)",(sid,digest,title,publisher,deck["kind"],deck["count"]))
                    attrs = " ".join(str(meta.get(k) or "") for k in ("topic","series","publisher","language"))
                    db.execute("INSERT INTO deck_terms(rowid,title,body,meta) VALUES(?,?,?,?)",
                               (row.lastrowid,_fts_text(_field(title)[1]),_fts_text(deck["body"]),
                                _fts_text(_field(sid+" "+attrs)[1])))
                db.execute("INSERT INTO page_terms(page_terms) VALUES('optimize')")
                db.execute("INSERT INTO deck_terms(deck_terms) VALUES('optimize')")
        os.replace(temporary,target)
    except sqlite3.IntegrityError as exc:
        raise ValueError("Duplicate or invalid indexed location") from exc
    finally:
        temporary.unlink(missing_ok=True)
    return {"pages":page_count,"decks":len(decks),"bytes":target.stat().st_size}


def _stamp(path):
    s = path.stat()
    return s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns,s.st_ctime_ns


class DiskEvidenceIndex:
    """FTS5 candidates followed by the existing object-attributed page reranker."""
    def __init__(self,path,stamp,model=None):
        from .semantic_ranker import SemanticRanker
        self.semantic = SemanticRanker(model,path) if model else None
        self.strategy = "fts5-lsa-rerank-v1" if self.semantic else DISK_STRATEGY
        self.path, self.stamp = path, stamp
        with self._connect() as db:
            if db.execute("SELECT version FROM header").fetchone() != (1,):
                raise ValueError("Unsupported evidence database")

    def _connect(self):
        if _stamp(self.path) != self.stamp:
            raise ValueError("Evidence database changed; reopen the snapshot")
        return closing(sqlite3.connect(self.path.as_uri()+"?mode=ro",uri=True))

    def locations(self):
        with self._connect() as db:
            rows = db.execute("SELECT page_id,source_id,digest,ordinal,kind,section_id,issued FROM pages ORDER BY id")
            names = ("page_id","source_id","source_sha256","page_number","kind","section_id","issued")
            for row in rows:
                yield {k:v for k,v in zip(names,row) if v is not None}

    def get_page(self,page_id):
        with self._connect() as db:
            row = db.execute("SELECT payload FROM pages WHERE page_id=?",(page_id,)).fetchone()
        if row is None:
            raise KeyError(page_id)
        return json.loads(zlib.decompress(row[0]))

    def search(self, query, *, limit=10,source_id=None,kind=None,object_kind=None,language=None,
               min_year=None,eligible_page_ids=None):
        expr = _query(query)
        if type(limit) is not int or not 1 <= limit <= MAX_RESULTS:
            raise ValueError("Limit must be between 1 and 50")
        if kind is not None and kind not in ("pptx","pdf"):
            raise ValueError("Kind must be pptx or pdf")
        if min_year is not None and (type(min_year) is not int or not 1000 <= min_year <= 9999):
            raise ValueError("Minimum publication year must be a four-digit year")
        if not expr:
            return {"strategy":DISK_STRATEGY,"results":[]}
        where,params = ["page_terms MATCH ?"],[expr]
        for predicate,value in (("p.source_id = ?",source_id),("p.kind = ?",kind),("p.year >= ?",min_year),
                                ("instr(p.languages,?) > 0",_format([language.casefold()]) if language else None),
                                ("instr(p.kinds,?) > 0",_format([object_kind]) if object_kind else None)):
            if value is not None:
                where.append(predicate)
                params.append(value)
        if eligible_page_ids is not None:
            where.append("p.page_id IN (SELECT value FROM json_each(?))")
            params.append(json.dumps(list(eligible_page_ids)))
        clause = " AND ".join(where)
        sql = ("SELECT p.payload FROM page_terms JOIN pages p ON p.id=page_terms.rowid WHERE " + clause +
               " ORDER BY bm25(page_terms,3,1,.6),p.source_id,p.ordinal,p.page_id LIMIT ?")
        with self._connect() as db:
            rows = db.execute(sql, [*params,max(64,limit*2)])
            reranker = EvidenceIndex(json.loads(zlib.decompress(payload)) for payload, in rows)
        result = reranker.search(query,limit=MAX_RESULTS if self.semantic else limit,object_kind=object_kind)
        used = self.semantic and self.semantic.rerank(query,result["results"])
        result["results"] = result["results"][:limit]
        result["strategy"] = self.strategy if used else DISK_STRATEGY
        return result

    def search_decks(self,query,*,limit=10):
        if type(limit) is not int or not 1 <= limit <= MAX_RESULTS:
            raise ValueError("Limit must be between 1 and 50")
        expr = _query(query)
        if not expr:
            return []
        places = {"@" + name for name, _ in _aliases(_fold(query)) if name.startswith("place:")}
        if places:
            place_expr = " OR ".join(_fts_text(places).split())
            expr = f"({expr}) AND ({place_expr})"
        sql = ("SELECT d.source_id,d.digest,d.title,d.publisher,d.kind,d.page_count FROM deck_terms "
               "JOIN decks d ON d.id=deck_terms.rowid WHERE deck_terms MATCH ? "
               "ORDER BY bm25(deck_terms,4,1,2),source_id,digest LIMIT ?")
        with self._connect() as db:
            names=("source_id","source_sha256","title","publisher","kind","page_count")
            return [dict(zip(names,row)) for row in db.execute(sql,(expr,limit))]


_load_lock = Lock()


@lru_cache(maxsize=2)
def _open(path,stamp,model,model_stamp):
    if path.suffix.casefold() in (".sqlite",".sqlite3",".db"):
        return DiskEvidenceIndex(path,stamp,model)
    return EvidenceIndex.from_manifest(path)


def open_evidence_index(path, *, semantic_model=None):
    path = Path(path).resolve(strict=True)
    model = Path(semantic_model).resolve(strict=True) if semantic_model else None
    if model and path.suffix.casefold() not in (".sqlite",".sqlite3",".db"):
        raise ValueError("A trained semantic model requires its matching SQLite release.")
    with _load_lock:
        # An equal-size rewrite can share the previous timestamps on Windows.
        # Bind the cached vectors to the model bytes even on that filesystem.
        model_digest = None
        if model:
            with model.open("rb") as stream:
                model_digest = hashlib.file_digest(stream, "sha256").digest()
        return _open(path, _stamp(path), model, model_digest)
