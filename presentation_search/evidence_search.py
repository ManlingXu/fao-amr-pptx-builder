"""Read-only lexical retrieval over versioned PPTX/PDF page records."""
from __future__ import annotations

import json
import re
import unicodedata
from collections import defaultdict
from copy import deepcopy
from math import isfinite, log
from pathlib import Path

from .brief_index import GEO, GEO_RE, STOP, TERM_RE, VOCAB, WIDE
from .evidence_metadata import publication_year, validate_source_uri


STRATEGY = "lexical-concept-v1"
MAX_RESULTS = 50
_SOURCE_ID = re.compile(r"[a-zA-Z0-9_.-]{1,160}")
_OPAQUE_ID = re.compile(r"[a-zA-Z0-9_.:-]{1,256}")
_SHA256 = re.compile(r"[0-9a-f]{64}")
_CJK = r"\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af\uf900-\ufaff\U00020000-\U0002fa1f"
_RUN = re.compile(rf"[{_CJK}]+|(?:(?![{_CJK}])[^\W_])+")
_CJK_START = re.compile(rf"[{_CJK}]")
_STOP = STOP | set("about page pages there does do answer tell from who when where why between "
                   "de del la le les des du el y et en para por los las un une sur dans que "
                   "al una unas unos lo como cual cuales quien quienes".split())
_LANG = re.compile(r"[A-Za-z]{2,8}(?:-[A-Za-z0-9]{1,8})*")
_METADATA = {"title": 3.0, "section_title": 1.5, "source_id": 1.0, "language": 0.5, "kind": 0.5}
_OBJECT_FIELDS = (
    "object_id", "kind", "text", "excerpts", "asset_sha256", "asset_hash_scope", "part",
    "shape_id", "bounds", "chart", "table", "locator", "asset_mime_type",
)
_PAGE_FIELDS = (
    "page_id", "source_id", "source_sha256", "document_id", "section_id", "section_title",
    "page_number", "title", "source_uri", "language", "kind", "part", "issued", "source_languages",
)


def _fold(text):
    return "".join(ch for ch in unicodedata.normalize("NFKD", text.casefold())
                   if not unicodedata.combining(ch))


def _terms(folded, *, indexing=False):
    terms = set()
    for run in _RUN.findall(folded):
        if _CJK_START.match(run):
            if indexing or len(run) == 1:
                terms.update(run)
            terms.update(run[i:i + 2] for i in range(len(run) - 1))
        elif run not in _STOP:
            terms.add(run)
    return terms


def _aliases(folded):
    for match in TERM_RE.finditer(folded):
        yield VOCAB[match.group()], match.start()
    # Thai Nguyen is the Vietnamese province, not a reference to Thailand.
    masked = re.sub(r"\bthai nguyen\b", lambda m: " " * len(m.group()), folded)
    for match in GEO_RE.finditer(masked):
        yield "place:" + GEO[match.group()], match.start()


def _field(text):
    folded = _fold(text)
    concepts = {"@" + name for name, _ in _aliases(folded)}
    return folded, _terms(folded, indexing=True) | concepts


def _matches(pattern, value):
    return isinstance(value, str) and pattern.fullmatch(value)


def _check_part(part):
    if (not isinstance(part, str) or not part.startswith("ppt/") or "\\" in part or ":" in part
            or any(p in ("", ".", "..") for p in part.split("/"))):
        raise ValueError("Invalid package part")


def _object_detail(obj):
    item = {k: deepcopy(obj[k]) for k in _OBJECT_FIELDS if obj.get(k) is not None}
    for name in ("shape_id", "asset_hash_scope", "asset_mime_type"):
        if name in item and not isinstance(item[name], str):
            raise ValueError("Invalid object metadata")
    for name in ("table", "chart", "locator"):
        if name in item and not isinstance(item[name], dict):
            raise ValueError("Invalid structured object")
    if "locator" in item:
        loc = {k: v for k, v in item["locator"].items() if k in ("page_object", "form_depth")}
        if any(type(v) is not int for v in loc.values()):
            raise ValueError("Invalid PDF object locator")
        item["locator"] = loc
    if "bounds" in item:
        bounds = item["bounds"]
        if (not isinstance(bounds, list) or len(bounds) != 4
                or not all(type(v) in (int, float) and isfinite(v) for v in bounds)):
            raise ValueError("Invalid object bounds")
    if "excerpts" in item:
        excerpts = item["excerpts"]
        if not isinstance(excerpts, list) or any(not isinstance(e, dict) or
                not all(isinstance(e.get(k), str) for k in ("field", "text")) for e in excerpts):
            raise ValueError("Invalid source excerpt")
        item["excerpts"] = [{"field": e["field"], "text": e["text"]} for e in excerpts]
    return item


def _snapshot(record):
    if not isinstance(record, dict):
        raise ValueError("Invalid evidence page")
    page = {k: deepcopy(record[k]) for k in _PAGE_FIELDS if record.get(k) is not None}
    if not (_matches(_OPAQUE_ID, page.get("page_id")) and _matches(_SOURCE_ID, page.get("source_id"))
            and _matches(_SHA256, page.get("source_sha256")) and page.get("kind") in ("pdf", "pptx")
            and type(page.get("page_number")) is int and page["page_number"] > 0
            and isinstance(page.get("title"), str)):
        raise ValueError("Invalid page identity, digest, number, title or format")
    if any(not isinstance(v, str) for k, v in page.items() if k not in ("page_number", "issued", "source_languages")):
        raise ValueError("Invalid page metadata")
    if "issued" in page:
        publication_year(page["issued"])
        page["issued"] = str(page["issued"])
    if "source_languages" in page:
        tags = page["source_languages"]
        if not isinstance(tags, list) or not all(_matches(_LANG, tag) for tag in tags):
            raise ValueError("Invalid source language tags")
    if page.get("source_uri"):
        validate_source_uri(page["source_uri"])
    if "part" in page:
        _check_part(page["part"])
    if not isinstance(record.get("objects"), list):
        raise ValueError("Invalid evidence objects")
    objects = []
    identifiers = set()
    for obj in record["objects"]:
        if not isinstance(obj, dict) or not _matches(_OPAQUE_ID, obj.get("object_id")):
            raise ValueError("Invalid evidence object identity")
        if obj["object_id"] in identifiers or not isinstance(obj.get("text"), str):
            raise ValueError("Duplicate object identity or invalid evidence text")
        if not _matches(_SOURCE_ID, obj.get("kind")):
            raise ValueError("Invalid evidence object kind")
        if "part" in obj:
            _check_part(obj["part"])
        if "asset_sha256" in obj and not _matches(_SHA256, obj["asset_sha256"]):
            raise ValueError("Invalid asset digest")
        identifiers.add(obj["object_id"])
        objects.append(_object_detail(obj))
    return {**page, "objects": objects}


def _excerpt(text, phrase, query_terms, matched_concepts):
    """Choose an exact slice of the original text, including around late Unicode matches."""
    width = 480
    if len(text) <= width:
        return 0, len(text)
    # Map case-folded / decomposed characters back to their source offsets.
    chars, offsets = [], []
    for pos, char in enumerate(text):
        folded = _fold(char)
        chars.append(folded)
        offsets.extend([pos] * len(folded))
    folded = "".join(chars)
    match = folded.find(phrase)
    if match < 0:
        positions = [folded.find(term) for term in query_terms]
        positions.extend(pos for name, pos in _aliases(folded) if name in matched_concepts)
        match = min((pos for pos in positions if pos >= 0), default=0)
    anchor = offsets[match] if offsets else 0
    start = max(0, min(anchor - 80, len(text) - width))
    return start, start + width


class EvidenceIndex:
    """A model-free snapshot. IDs, original location and source text come from ingestion."""

    def __init__(self, pages):
        self._pages = {}
        self._fields = {}
        self._postings = defaultdict(set)
        for raw in pages:
            page = _snapshot(raw)
            page_id = page["page_id"]
            if page_id in self._pages:
                raise ValueError("Duplicate evidence page identity")
            meta = {k: _field(page[k]) for k in _METADATA if page.get(k)}
            objects = [(_field(obj["text"]), _field(obj["kind"])) for obj in page["objects"]]
            for _, terms in [*meta.values(), *(f for pair in objects for f in pair)]:
                for term in terms:
                    self._postings[term].add(page_id)
            self._pages[page_id] = page
            self._fields[page_id] = meta, objects

    @classmethod
    def from_manifest(cls, path: Path):
        with Path(path).open(encoding="utf-8") as stream:
            manifest = json.load(stream)
        if (not isinstance(manifest, dict) or type(manifest.get("schema_version")) is not int
                or manifest["schema_version"] != 1 or not isinstance(manifest.get("pages"), list)):
            raise ValueError("Unsupported evidence manifest")
        return cls(manifest["pages"])

    def get_page(self, page_id):
        return deepcopy(self._pages[page_id])

    def locations(self):
        """Iterate edition-bound original locations without loading object payloads."""
        for page in self._pages.values():
            yield {k: page[k] for k in ("page_id", "source_id", "source_sha256", "page_number", "kind",
                                        "section_id", "issued") if k in page}

    def search(self, query, *, limit=10, source_id=None, kind=None, object_kind=None, language=None, min_year=None,
               eligible_page_ids=None):
        if not isinstance(query, str) or not 1 <= len(query.strip()) <= 1000:
            raise ValueError("Query must contain 1 to 1000 characters")
        if type(limit) is not int or not 1 <= limit <= MAX_RESULTS:
            raise ValueError("Limit must be between 1 and 50")
        if kind is not None and kind not in ("pptx", "pdf"):
            raise ValueError("Kind must be pptx or pdf")
        if min_year is not None and (type(min_year) is not int or not 1000 <= min_year <= 9999):
            raise ValueError("Minimum publication year must be a four-digit year")
        phrase = _fold(query.strip())
        terms = _terms(phrase)
        if not _RUN.search(phrase):
            raise ValueError("Query must include a letter or number")
        concepts = {"@" + name for name, _ in _aliases(phrase)}
        # Sorting terms fixes summation order across Python hash seeds and processes.
        weights = {term: 1 + log((1 + len(self._pages)) / (1 + len(self._postings.get(term, ()))))
                   for term in sorted(terms | concepts)}
        candidates = set().union(*(self._postings.get(term, ()) for term in weights))
        if eligible_page_ids is not None:
            candidates.intersection_update(eligible_page_ids)

        def score(field):
            folded, field_terms = field
            lexical = sum(weights[t] for t in sorted(terms & field_terms))
            controlled = sum(weights[t] * (0.55 if t[1:] in WIDE else 1.25)
                             for t in sorted(concepts & field_terms))
            return lexical * (1.5 if phrase in folded else 1.0) + controlled

        ranked = []
        for page_id in candidates:
            page = self._pages[page_id]
            if source_id is not None and page["source_id"] != source_id:
                continue
            if kind is not None and page["kind"] != kind:
                continue
            if min_year is not None and ("issued" not in page or publication_year(page["issued"]) < min_year):
                continue
            languages = (page.get("language", ""), *page.get("source_languages", ()))
            if language is not None and all(tag.casefold() != language.casefold() for tag in languages):
                continue
            if object_kind is not None and not any(o["kind"] == object_kind for o in page["objects"]):
                continue
            meta, fields = self._fields[page_id]
            meta_scores = {k: score(field) * _METADATA[k] for k, field in meta.items()}
            page_concepts = set().union(*(concepts & field[1] for field in meta.values()))
            matches = []
            for obj, (body, label) in zip(page["objects"], fields):
                if object_kind is not None and obj["kind"] != object_kind:
                    continue
                body_score, label_score = score(body), score(label)
                if body_score or label_score:
                    object_concepts = concepts & (body[1] | label[1])
                    page_concepts.update(object_concepts)
                    fields_matched = [name for name, value in (("text", body_score), ("kind", label_score)) if value]
                    matches.append((body_score + label_score * 0.5, obj, fields_matched,
                                    sorted(t[1:] for t in object_concepts)))
            matches.sort(key=lambda item: (-item[0], item[1]["object_id"]))
            total = sum(meta_scores.values()) + (matches[0][0] if matches else 0.0)
            if total:
                # Rerank fused candidates by query concept coverage and explicit geography.
                if concepts:
                    total *= 1 + len(page_concepts) / len(concepts)
                    places = {tag for tag in concepts if tag.startswith("@place:")}
                    if places and not places & page_concepts:
                        total *= 0.4
                sort_key = (-total, page["source_id"], page["page_number"], page_id)
                ranked.append((sort_key, page, [k for k, value in meta_scores.items() if value], matches))
        ranked.sort(key=lambda hit: hit[0])
        hits = []
        for key, page, matched_fields, matches in ranked[:limit]:
            hit = {k: deepcopy(v) for k, v in page.items() if k != "objects"}
            matched_objects = []
            for _, obj, fields_matched, matched_concepts in matches[:3]:
                start, end = _excerpt(obj["text"], phrase, terms, matched_concepts)
                match = {k: obj[k] for k in ("object_id", "kind", "part", "asset_sha256") if k in obj}
                match.update(text=obj["text"][start:end], start=start, end=end,
                             matched_fields=fields_matched, matched_concepts=matched_concepts)
                matched_objects.append(match)
            hit.update(score=round(-key[0], 6), matched_fields=matched_fields, matched_objects=matched_objects)
            hits.append(hit)
        return {"strategy": STRATEGY, "results": hits}
