"""Edition- and page-scoped decisions for whole-slide reuse of public originals."""
from __future__ import annotations

import re

from .publisher_rights import CHECKED, reviewed_terms

CC_BY = "https://creativecommons.org/licenses/by/4.0/"
OGL = "https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/"
_NOTICE = re.compile(
    r"all rights reserved|used (?:with|by) permission|reproduced (?:with|by) permission|"
    r"permission (?:is )?required|not (?:for|to be) (?:redistribut|reproduc)|"
    r"(?:image|photo|figure|map|graphic) (?:credit|courtesy)|courtesy of|"
    r"todos los derechos reservados|tous droits réservés|保留所有权利|经许可|حقوق النشر محفوظة|©",
    re.I,
)


def has_rights_notice(text, catalog_row=None):
    # Crown copyright is the usual licensor notice in the VMD OGL editions.
    # Keep it in the source, and continue detecting separate notices on the page.
    text = str(text or "")
    ogl = catalog_row and _classification(catalog_row.get("license"))[0] == "ogl-v3"
    if ogl:
        text = re.sub(r"©\s*(?:the\s+)?crown copyright(?:\s+\d{4})?\s*(?=$|[;|\n\r])", "", text, flags=re.I)
    if ogl and (
            (catalog_row.get("publisher") or "").strip().casefold() in {"uk veterinary medicines directorate", "veterinary medicines directorate"}):
        # This is the licensor's own footer in the inspected UK-VARSS layouts.
        # Require a complete credit; a joint copyright remains reviewable.
        text = re.sub(r"©\s*(?:copyright\s*)?(?:\d{4}\s+)?(?:VMD|(?:UK )?Veterinary Medicines Directorate)"
                      r"(?:\s+\d{4})?\s*(?=$|[;|\n\r])", "", text, flags=re.I)
    return bool(_NOTICE.search(text))


def native_page_rights_flags(source, original_page, memo=None, *, catalog_row=None):
    """Scan original text, chart drawings, passive annotations and inherited designs."""
    from .assembly import A, P, _parse
    if type(original_page) is not int or not 1 <= original_page <= len(source.slides):
        raise ValueError("Invalid original page for rights screen.")
    if memo is None:
        memo = {}

    def part_flags(part):
        if part not in memo:
            node = _parse(source.zip.read(part))
            found = set()
            # A copyright credit and a different text box's scientific heading
            # are separate statements. Runs within one paragraph can split words.
            text_bodies = {}
            for paragraph in node.iter(A+"p"):
                text = "".join(n.text or "" for n in paragraph.iter(A+"t"))
                text_bodies.setdefault(paragraph.getparent(), []).append(text)
            if any(has_rights_notice(" ".join(paragraphs), catalog_row) for paragraphs in text_bodies.values()):
                found.add("page-rights-notice")
            for n in node.iter():
                if not isinstance(n.tag, str):
                    continue
                local = n.tag.rsplit("}",1)[-1]
                if local == "cNvPr":  # presentation, chart drawing, or diagram drawing
                    label = " ".join(n.get(k,"") for k in ("name","descr","title"))
                elif n.tag == P+"tag":
                    label = " ".join(n.get(k,"") for k in ("name","val"))
                elif n.tag == "{http://www.w3.org/2003/InkML}annotation":
                    label = "".join(n.itertext())
                else:
                    continue
                if has_rights_notice(label, catalog_row):
                    found.add("page-rights-notice")
                if re.search(r"third.party (?:logo|mark|photo|map)|sponsor logo|partner logo", label, re.I):
                    found.add("separate-identified-mark")
            memo[part] = found
        return memo[part]

    part = source.slides[original_page-1]
    allowed = {"slideLayout","slideMaster","notesSlide","notesMaster","chart",
               "chartUserShapes","diagramData","diagramDrawing","tags","customXml"}
    flags, seen, pending = set(), set(), [part]
    while pending:
        part = pending.pop()
        if part in seen:
            continue
        seen.add(part)
        flags.update(part_flags(part))
        for kind, target, external in source.rels(part).values():
            short = kind.rsplit("/",1)[-1]
            if external or short not in allowed:
                continue
            # A master can link every layout in the deck, including pages that
            # this particular slide never uses.
            if short == "slideLayout" and part != source.slides[original_page-1]:
                continue
            pending.append(target)
    return sorted(flags)


def _approval_matches(row, page, approval):
    if not isinstance(approval, dict) or type(page) is not int or page <= 0:
        return False
    pages = approval.get("pages")
    return bool(
        row.get("id") and row.get("id") == approval.get("source_id")
        and re.fullmatch("[a-f0-9]{64}", row.get("sha256") or "")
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
        if has_rights_notice(obj.get("text"), row):
            flags.add("page-rights-notice")
    if has_rights_notice(record.get("title"), row):
        flags.add("page-rights-notice")
    return sorted(flags)


def assess_rights(catalog_row, *, original_page, approval=None, page_record=None):
    kind, url = _classification(catalog_row.get("license"))
    review = reviewed_terms(catalog_row)
    if review:
        kind, url = review.status, review.license_url
    flags = _screen(catalog_row, original_page, page_record)
    matched = _approval_matches(catalog_row, original_page, approval)
    permitted, basis = False, "publisher-edition-terms" if review else "catalogue-terms"
    reasons = []
    if matched:
        permitted = approval["decision"] == "allow"
        status = "approved-whole-slide" if permitted else "denied-whole-slide"
        basis = "documented-human-decision"
    else:
        status = kind
        if kind in {"cc-by-4.0", "ogl-v3"}:
            if review and (type(original_page) is not int or not 1 <= original_page <= review.page_count):
                reasons.append("page-outside-reviewed-edition")
            elif review and original_page in review.exclusions:
                reasons.append(review.exclusions[original_page])
            if flags is None and not reasons:
                reasons.append("page-exceptions-unchecked")
            elif flags:
                reasons.extend(flags)
            permitted = not reasons
        if not permitted and not reasons:
            reasons.append(kind)
        if permitted:
            basis = "publisher-edition-grant-and-machine-page-screen" if review else "catalogue-grant-and-machine-page-screen"
    if matched and not permitted:
        reasons.append("documented-denial")
    if review:
        notice = review.notice
    elif kind == "cc-by-4.0":
        notice = "Credit the author and publisher, link CC BY 4.0, retain supplied notices and identify design changes."
    elif kind == "ogl-v3":
        notice = "Contains public sector information licensed under the Open Government Licence v3.0. Retain publisher attribution and indicate design changes."
    else:
        notice = catalog_row.get("license") or "Whole-slide reuse terms have not been recorded."
    result = {"permitted": permitted, "rightsStatus": status, "rightsBasis": basis, "reasonCodes": reasons,
            "licenseUrl": url, "rightsNotice": notice, "sourceNotice": catalog_row.get("license") or "",
            "attribution": {k:catalog_row.get(k) or "" for k in ("author", "publisher", "title", "issued", "source_page")},
            "approvalReference": approval["reference"] if matched else None}
    if review:
        result["publisherReview"] = {"checked":CHECKED, "scope":review.scope, "evidence":list(review.evidence)}
    return result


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
