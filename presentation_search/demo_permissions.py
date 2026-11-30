"""Operator-owned records for controlled FAO noncommercial whole-slide demonstrations."""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from types import MappingProxyType


PUBLIC_USE = "public"
CONTROLLED_DEMO = "fao-internal-noncommercial-demo"


@dataclass(frozen=True)
class DemoDecision:
    decision: str
    source_notice: str | None
    reviewer: str
    authority: str
    reference: str
    evidence_sha256: str | None
    conditions: str
    reviewed_on: date
    expires_on: date | None


def _date(value):
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise ValueError("A register date must use YYYY-MM-DD.")
    return date.fromisoformat(value)


def load_demo_register(path=None, *, watched_files=None):
    """Load at startup from private server storage. Verify the retained evidence offline."""
    entries = {}
    if path is None:
        return MappingProxyType(entries)
    path = Path(path).resolve(strict=True)
    if watched_files is not None:
        watched_files[path] = path.stat()
    with path.open(encoding="utf-8-sig") as stream:
        register = json.load(stream)
    if (not isinstance(register, dict) or type(register.get("version")) is not int
            or register["version"] != 1 or not isinstance(register.get("decisions"), list)):
        raise ValueError("Unsupported demo permission register.")
    for entry in register["decisions"]:
        if not isinstance(entry, dict):
            raise ValueError("Invalid demo permission record.")
        pages = entry.get("pages")
        for key in ("source_id", "source_sha256", "authority", "reviewer", "reference", "conditions"):
            if not isinstance(entry.get(key), str) or not entry[key].strip():
                raise ValueError(f"Missing demo permission field {key}.")
        if (entry.get("scope") != "whole-slide" or entry.get("intended_use") != CONTROLLED_DEMO
                or entry.get("decision") not in ("allow", "deny")
                or ("source_notice" in entry and not isinstance(entry["source_notice"], str))
                or not re.fullmatch(r"[a-f0-9]{64}", entry["source_sha256"])
                or not isinstance(pages, list) or not pages
                or any(type(page) is not int or page < 1 for page in pages)):
            raise ValueError("Invalid demo permission scope, digest, decision or original pages.")
        reviewed_on = _date(entry.get("reviewed_on"))
        expires_on = _date(entry["expires_on"]) if "expires_on" in entry else None
        if expires_on and expires_on < reviewed_on:
            raise ValueError("Demo permission expiry precedes review.")
        digest = None
        if "evidence_file" in entry or "evidence_sha256" in entry:
            if (not isinstance(entry.get("evidence_file"), str) or not entry["evidence_file"].strip()
                    or not isinstance(entry.get("evidence_sha256"), str)
                    or not re.fullmatch(r"[a-f0-9]{64}", entry["evidence_sha256"])):
                raise ValueError("Supply both a local evidence file and its SHA-256.")
            relative = Path(entry["evidence_file"])
            if relative.is_absolute() or relative.drive or ".." in relative.parts:
                raise ValueError("The evidence file must be inside the private register directory.")
            evidence = (path.parent / relative).resolve(strict=True)
            if not evidence.is_relative_to(path.parent) or not evidence.is_file():
                raise ValueError("Invalid demo permission evidence file.")
            if watched_files is not None:
                watched_files.setdefault(evidence, evidence.stat())
            with evidence.open("rb") as stream:
                digest = hashlib.file_digest(stream, "sha256").hexdigest()
            if digest != entry["evidence_sha256"]:
                raise ValueError("Demo permission evidence digest mismatch.")
        decision = DemoDecision(entry["decision"], entry.get("source_notice"), entry["reviewer"],
                                entry["authority"], entry["reference"], digest, entry["conditions"],
                                reviewed_on, expires_on)
        for page in pages:
            key = entry["source_id"], entry["source_sha256"], page
            if key in entries:
                raise ValueError("Overlapping demo permission records need a single current decision.")
            entries[key] = decision
    return MappingProxyType(entries)
