"""Versioned, read-only HTTP actions for a provisioned evidence manifest."""
from __future__ import annotations

from pathlib import Path
from threading import Lock
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Path as PathParam, Query
from pydantic import BaseModel, Field

from .evidence_search import EvidenceIndex, MAX_RESULTS


class EvidenceLocation(BaseModel):
    page_id: str
    source_id: str
    source_sha256: str = Field(description="SHA-256 of the exact source file")
    page_number: int = Field(ge=1, description="One-based page number in the source edition")
    title: str
    kind: Literal["pptx", "pdf"]
    document_id: str | None = None
    section_id: str | None = None
    section_title: str | None = None
    source_uri: str | None = None
    language: str | None = None
    source_languages: list[str] | None = None
    issued: str | None = Field(default=None, description="Publication year or ISO date at source precision")
    part: str | None = Field(default=None, description="Original archive-relative PowerPoint slide part")


class EvidenceMatch(BaseModel):
    object_id: str
    kind: str
    text: str = Field(description="Exact excerpt of the extracted object's text")
    start: int = Field(ge=0, description="Zero-based Unicode code point offset")
    end: int = Field(ge=0, description="Exclusive Unicode code point offset")
    matched_fields: list[str]
    matched_concepts: list[str] = Field(description="Controlled vocabulary and place aliases found in this object")
    part: str | None = None
    asset_sha256: str | None = None


class EvidenceHit(EvidenceLocation):
    score: float = Field(description="Lexical and controlled-concept ranking score within this snapshot")
    matched_fields: list[str] = Field(description="Matched page metadata fields")
    matched_objects: list[EvidenceMatch] = Field(description="Up to three matching source objects")


class EvidenceSearchResponse(BaseModel):
    strategy: Literal["lexical-concept-v1"]
    results: list[EvidenceHit]


class EvidenceExcerpt(BaseModel):
    field: str
    text: str


class EvidenceObject(BaseModel):
    object_id: str
    kind: str
    text: str
    part: str | None = None
    excerpts: list[EvidenceExcerpt] | None = None
    shape_id: str | None = None
    bounds: list[float] | None = None
    asset_sha256: str | None = None
    asset_hash_scope: str | None = None
    asset_mime_type: str | None = None
    chart: dict | None = None
    table: dict | None = None
    locator: dict | None = None


class EvidencePage(EvidenceLocation):
    objects: list[EvidenceObject]


def evidence_router(path: Path | None, auth):
    """Authorize every action with the same configured Identity as slide retrieval."""
    router = APIRouter(prefix="/api/v1/evidence", tags=["Evidence"], dependencies=[auth])
    lock = Lock()
    index = None
    stamp = None

    def snapshot():
        nonlocal index, stamp
        if path is None:
            raise HTTPException(503, "Evidence index is not configured")
        try:
            with lock:
                stat = path.stat()
                version = (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)
                if stamp != version:
                    index = EvidenceIndex.from_manifest(path)
                    stamp = version
                return index
        except (OSError, ValueError, RecursionError):
            raise HTTPException(503, "Evidence index is unavailable") from None

    errors = {
        401: {"description": "Missing or invalid credentials"},
        403: {"description": "Access denied by the configured identity policy"},
        503: {"description": "The approved evidence index is unavailable"},
    }

    @router.get("/search", operation_id="SearchEvidencePages", summary="Search approved evidence pages",
                response_model=EvidenceSearchResponse, response_model_exclude_unset=True, responses=errors)
    def search(q: Annotated[str, Query(min_length=1, max_length=1000)],
               limit: Annotated[int, Query(ge=1, le=MAX_RESULTS)] = 10,
               source_id: Annotated[str | None, Query(max_length=160)] = None,
               kind: Literal["pptx", "pdf"] | None = None,
               object_kind: Literal["text", "notes", "chart", "table", "image"] | None = None,
               language: Annotated[str | None, Query(min_length=1, max_length=64)] = None,
               min_year: Annotated[int | None, Query(ge=1000, le=9999)] = None):
        """Rank original pages by words, CJK characters, metadata and controlled multilingual AMR concepts.
        Use the original object and its source page to verify a claim. A minimum year admits only dated publications."""
        store = snapshot()
        try:
            return store.search(q, limit=limit, source_id=source_id, kind=kind,
                                object_kind=object_kind, language=language, min_year=min_year)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None

    @router.get("/pages/{page_id}", operation_id="GetEvidencePage", summary="Get an original evidence page",
                response_model=EvidencePage, response_model_exclude_unset=True,
                responses={**errors, 404: {"description": "Unknown page in the current index"}})
    def page(page_id: Annotated[str, PathParam(min_length=1, max_length=256, pattern=r"^[a-zA-Z0-9_.:-]+$")]):
        """Retrieve the source edition, original page number and extracted object records.
        Chart/table structures and image digests are returned when recorded in the source manifest."""
        try:
            return snapshot().get_page(page_id)
        except KeyError:
            raise HTTPException(404, "Evidence page not found") from None

    return router
