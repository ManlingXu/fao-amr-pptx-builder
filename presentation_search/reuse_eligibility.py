"""Edition- and page-scoped decisions for whole-slide reuse of public originals."""
from __future__ import annotations

import re

CC_BY = "https://creativecommons.org/licenses/by/4.0/"
OGL = "https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/"
_NOTICE = re.compile(
    r"all rights reserved|used (?:with|by) permission|reproduced (?:with|by) permission|"
    r"permission (?:is )?required|not (?:for|to be) (?:redistribut|reproduc)|"
    r"(?:image|photo|figure|map|graphic) (?:credit|courtesy)|courtesy of|"
    r"todos los derechos reservados|tous droits réservés|保留所有权利|经许可|حقوق النشر محفوظة|©",
    re.I,
)


def has_rights_notice(text):
    # Crown copyright is the usual licensor notice in the VMD OGL editions.
    # Keep it in the source, and continue detecting separate notices on the page.
    text = re.sub(r"©\s*(?:the\s+)?crown copyright(?:\s+\d{4})?", "", str(text or ""), flags=re.I)
    return bool(_NOTICE.search(text))


def _approval_matches(row, page, approval):
    if not isinstance(approval, dict) or type(page) is not int or page <= 0:
        return False
    pages = approval.get("pages")
    return bool(
        row.get("id") and row.get("id") == approval.get("source_id")
        and re.fullmatch("[a-f0-9]{64}", row.get("sha256", ""))
        and row["sha256"] == approval.get("source_sha256")
        and approval.get("scope") == "whole-slide"
        and approval.get("decision") in {"allow", "deny"}
        and isinstance(pages, list) and all(type(p) is int and p > 0 for p in pages) and page in pages
        and all(isinstance(approval.get(k), str) and approval[k].strip() for k in ("reviewer", "reference"))
    )


def _classification(value):
    text = " ".join((value or "").casefold().split())
    if re.fullmatch(r"cc[ -]by[ -]4\.0", text) or text.rstrip("/") == CC_BY.rstrip("/"):
        return "cc-by-4.0", CC_BY
    if text in {"open government licence v3.0 except where otherwise stated", "open government licence v3.0",
                "ogl-uk-3.0", OGL.rstrip("/"), OGL}:
        return "ogl-v3", OGL
    if not text:
        return "missing-terms", ""
    if "limited to figures and tables" in text:
        return "asset-only", ""
    if "local use" in text or "non-commercial" in text or "for training" in text:
        return "purpose-limited", ""
    return "individual-terms", ""


def _screen(row, page, record):
    if not isinstance(record, dict) or record.get("source_id") != row.get("id") or record.get("page_number") != page or (
            not row.get("sha256") or record.get("source_sha256") != row["sha256"]):
        return None
    flags = set(record.get("rights_flags") or [])
    if record.get("kind") != "pptx":
        flags.add("non-native-source")
    for obj in record.get("objects", []):
        if has_rights_notice(obj.get("text")):
            flags.add("page-rights-notice")
    if has_rights_notice(record.get("title")):
        flags.add("page-rights-notice")
    return sorted(flags)


def assess_rights(catalog_row, *, original_page, approval=None, page_record=None):
    kind, url = _classification(catalog_row.get("license"))
    flags = _screen(catalog_row, original_page, page_record)
    matched = _approval_matches(catalog_row, original_page, approval)
    permitted, basis = False, "catalogue-terms"
    reasons = []
    if matched:
        permitted = approval["decision"] == "allow"
        status = "approved-whole-slide" if permitted else "denied-whole-slide"
        basis = "documented-human-decision"
    else:
        status = kind
        if kind in {"cc-by-4.0", "ogl-v3"}:
            if flags is None:
                reasons.append("page-exceptions-unchecked")
            elif flags:
                reasons.extend(flags)
            else:
                permitted = True
        if not permitted and not reasons:
            reasons.append(kind)
        if permitted:
            basis = "catalogue-grant-and-machine-page-screen"
    if matched and not permitted:
        reasons.append("documented-denial")
    if kind == "cc-by-4.0":
        notice = "Credit the author and publisher, link CC BY 4.0, retain supplied notices and identify design changes."
    elif kind == "ogl-v3":
        notice = "Contains public sector information licensed under the Open Government Licence v3.0. Retain publisher attribution and indicate design changes."
    else:
        notice = catalog_row.get("license") or "Whole-slide reuse terms have not been recorded."
    return {"permitted": permitted, "rightsStatus": status, "rightsBasis": basis, "reasonCodes": reasons,
            "licenseUrl": url, "rightsNotice": notice, "sourceNotice": catalog_row.get("license") or "",
            "attribution": {k:catalog_row.get(k) or "" for k in ("author", "publisher", "title", "issued", "source_page")},
            "approvalReference": approval["reference"] if matched else None}


def assess_reuse(catalog_row, *, byte_verified, original_page, page_count, native_supported, approval=None, page_record=None):
    rights = assess_rights(catalog_row, original_page=original_page, approval=approval, page_record=page_record)
    if byte_verified is not True:
        technical = "original-bytes-unverified"
    elif type(page_count) is not int or type(original_page) is not int or not 1 <= original_page <= page_count:
        technical = "page-unverified"
    elif native_supported is None:
        technical = "native-copy-unchecked"
    elif native_supported is not True:
        technical = "native-copy-unsupported"
    else:
        technical = "native-copy-supported"
    reasons = list(rights["reasonCodes"])
    if technical != "native-copy-supported":
        reasons.append(technical)
    return {**rights, "searchable": True, "nativeReuse": rights["permitted"] and technical == "native-copy-supported",
            "technicalStatus": technical, "reasonCodes": reasons}
