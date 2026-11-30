"""Edition- and page-scoped decisions for whole-slide reuse of public originals."""
from __future__ import annotations

import re
from datetime import date

from .demo_permissions import CONTROLLED_DEMO, PUBLIC_USE, load_demo_register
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
_RESTRICTED_REUSE = re.compile(
    r"\b(?:all rights reserved|no derivatives)\b|"
    r"\b(?:no|never|cannot|can.t|must not|do not|may not|not (?:for|to be|permitted to))\s+"
    r"(?:copy|copied|copying|duplicat|shar|distribut|redistribut|reproduc|re[ -]?us|adapt|modif|alter|changes|"
    r"public(?:ation| display| dissemination| distribution))|"
    r"\b(?:copying|reproduction|redistribution|distribution|modification|adaptation|reuse)\s+"
    r"(?:is |are )?(?:not (?:allowed|permitted|authori[sz]ed)|prohibited|forbidden)|"
    r"\b(?:prohibits?|forbids?)\s+(?:copying|reproduction|redistribution|distribution|modification|adaptation|reuse)|"
    r"todos los derechos reservados|tous droits réservés|禁止.{0,6}(?:复制|转载|转发)|"
    r"保留所有权利|حقوق النشر محفوظة",
    re.I,
)
_OWNERSHIP_OR_CONTACT = re.compile(
    r"(?:©|copyright(?:\s*©)?)\s*[\w ,&'’.-]+|"
    r"(?:contact|ask|consult) (?:the )?(?:author|publisher|rights holder|copyright owner) for permission\.?",
    re.I,
)
_PAGE_RESTRICTION = re.compile(
    r"\b(?:do not|never|may not|must not|cannot|no)\s+"
    r"(?:copy(?:ing)?|shar(?:e|ing)|distribut(?:e|ion)|redistribut(?:e|ion)|reproduc(?:e|tion)|"
    r"adapt(?:ation)?|modif(?:y|ication)|re-?use)\b"
    r"(?:\s*[,.;:!]?\s*$|\s+(?:(?:this|these|the|our|any|original)\s+)?"
    r"(?:contents?|materials?|slides?|presentation|figures?|graphics?|files?|deck|document|artwork|images?)\b)|"
    r"\b(?:redistribution|reproduction|distribution|copying|reuse|re-use)\s+"
    r"(?:of (?:this|these|the) (?:slides?|materials?|presentation) )?(?:is |are )?"
    r"(?:prohibited|forbidden|not (?:allowed|permitted|authori[sz]ed))\b|"
    r"禁止.{0,6}(?:复制|转载|转发)",
    re.I,
)
_NONCOMMERCIAL_PERMISSION = re.compile(
    r"(?:non[ -]?commercial (?:use|reuse|reproduction) (?:permitted|allowed|authori[sz]ed)|"
    r"(?:use|reuse|reproduction)(?: is)? (?:permitted|allowed|authori[sz]ed) for non[ -]?commercial "
    r"(?:use|purposes))(?: (?:with|subject to) (?:attribution|acknowledgement|credit))?\.?",
    re.I,
)
_OTHER_PURPOSE = re.compile(
    r"\b(?:educat\w*|teach\w*|train\w*|classrooms?|pupils?|students?|personal|academic|"
    r"local use|research|quality improvement|commonwealth|members?|employees?|institutions?|"
    r"school\w*|share[ -]?alike|no derivatives)\b",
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
    return bool(_NOTICE.search(text) or _PAGE_RESTRICTION.search(text))


def page_notice_flag(text, row):
    """Distinguish a simple ownership credit from separate rights or conditions."""
    if not has_rights_notice(text, row):
        return None
    credit = " ".join(str(text).split()).casefold()
    for field in ("publisher", "author"):
        owner = " ".join(((row or {}).get(field) or "").split()).casefold()
        if owner and re.fullmatch(r"(?:copyright\s*)?©\s*(?:\d{4}\s+)?" + re.escape(owner)
                                  + r"(?:\s+\d{4})?\.?", credit):
            return "source-" + field + "-ownership"
    return "page-rights-notice"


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
            for paragraphs in text_bodies.values():
                if flag := page_notice_flag(" ".join(paragraphs), catalog_row):
                    found.add(flag)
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
                if flag := page_notice_flag(label, catalog_row):
                    found.add(flag)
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
        and approval.get("intended_use", PUBLIC_USE) == PUBLIC_USE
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
    if "limited to figures and tables" in text or re.search(r"\b(?:figures?|tables?|assets?) only\b", text):
        return "asset-only", ""
    if ("local use" in text or re.search(r"\bnon[ -]?commercial\b", text) or "for training" in text
            or re.search(r"\b(?:personal|classroom|teaching|educational|institutional) use only\b", text)
            or re.search(r"\bonly for (?:educators|students|teachers|training|teaching|personal use)\b", text)):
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
        if flag := page_notice_flag(obj.get("text"), row):
            flags.add(flag)
    if flag := page_notice_flag(record.get("title"), row):
        flags.add(flag)
    return sorted(flags)


def has_demo_publisher_grant(row):
    """Whether an explicit catalogue grant warrants screening this edition's pages."""
    return bool(row.get("id") and re.fullmatch(r"[a-f0-9]{64}", row.get("sha256") or "")
                and not reviewed_terms(row) and _NONCOMMERCIAL_PERMISSION.fullmatch((row.get("license") or "").strip()))


def assess_rights(catalog_row, *, original_page, approval=None, page_record=None,
                  intended_use=PUBLIC_USE, demo_register=None):
    if intended_use not in (PUBLIC_USE, CONTROLLED_DEMO):
        raise ValueError("Unknown whole-slide intended use.")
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
            "approvalReference": approval["reference"] if matched else None, "intendedUse": intended_use,
            "reviewStatus": ("permitted" if permitted else "denied" if status == "denied-whole-slide" else "review-required")}
    if review:
        result["publisherReview"] = {"checked":CHECKED, "scope":review.scope, "evidence":list(review.evidence)}
    if intended_use == CONTROLLED_DEMO:
        if not isinstance(page_record, dict) or not isinstance(page_record.get("rights_flags"), list):
            flags = None
        _apply_demo_decision(result, catalog_row, original_page, kind, review, flags, demo_register)
    return result


def _apply_demo_decision(result, row, page, kind, review, flags, register):
    """Keep narrower published conditions and concrete page holds in force."""
    key = row.get("id"), row.get("sha256"), page
    entry = register.get(key) if register and type(page) is int else None
    today = date.today()
    if result["rightsStatus"] == "denied-whole-slide":
        return
    active = entry and entry.reviewed_on <= today and (entry.expires_on is None or today <= entry.expires_on)
    if active and entry.decision == "deny":
        result.update(permitted=False, reviewStatus="denied", rightsStatus="denied-controlled-demo",
                      rightsBasis="controlled-demo-register", reasonCodes=["documented-denial"],
                      approvalReference=entry.reference)
        return
    if review and (type(page) is not int or not 1 <= page <= review.page_count):
        holds = ["page-outside-reviewed-edition"]
    elif review and page in review.exclusions:
        holds = [review.exclusions[page]]
    elif flags is None:
        holds = ["page-exceptions-unchecked"]
    else:
        holds = list(flags)
        if active and entry.decision == "allow":
            authority = " ".join(entry.authority.split()).casefold()
            for field in ("publisher", "author"):
                owner = " ".join((row.get(field) or "").split()).casefold()
                marker = "source-" + field + "-ownership"
                if marker in holds and owner and owner == authority:
                    holds.remove(marker)
    if holds:
        result.update(permitted=False, reviewStatus="review-required",
                      reasonCodes=list(dict.fromkeys([*result["reasonCodes"], *holds])))
        return

    # Historic public approvals may document scope separately. A controlled
    # demonstration must still respect the current catalogue and page evidence.
    notice = result["sourceNotice"].strip()
    if _RESTRICTED_REUSE.search(notice):
        result.update(permitted=False, reviewStatus="denied", reasonCodes=["explicit-reuse-restriction"])
        return
    if has_demo_publisher_grant(row):
        result.update(permitted=True, reviewStatus="permitted", rightsStatus="noncommercial-publisher-grant",
                      rightsBasis="catalogue-grant-and-machine-page-screen", reasonCodes=[],
                      rightsNotice=f"FAO internal noncommercial demonstration. {notice}")
        return
    reviewed_nc_use = (kind == "purpose-limited" and entry and entry.source_notice == result["sourceNotice"]
                       and not review and re.search(r"\bnon[ -]?commercial\b", notice, re.I)
                       and not _OTHER_PURPOSE.search(notice))
    if kind == "asset-only" or (kind == "purpose-limited" and not reviewed_nc_use):
        # A noncommercial purpose alone establishes neither educational/institutional
        # eligibility nor the right to export an entire slide, including exceptions.
        result.update(permitted=False, reviewStatus="review-required",
                      reasonCodes=[kind, "controlled-demo-conditions-unresolved"])
        return
    if result["permitted"] or not entry:
        return
    if entry.source_notice is not None and entry.source_notice != result["sourceNotice"]:
        result["reasonCodes"].append("catalogue-notice-changed")
        return
    # An unclassified statement may be an ownership notice, a pointer to a
    # rights holder, or bespoke terms. Bind the actual wording reviewed.
    if kind == "individual-terms" and entry.source_notice is None and not _OWNERSHIP_OR_CONTACT.fullmatch(notice):
        result["reasonCodes"].append("original-notice-review-required")
        return
    if not active:
        result["reasonCodes"].append("demo-permission-outside-validity")
        return
    result.update(permitted=True, reviewStatus="permitted", rightsStatus="approved-controlled-demo",
                  rightsBasis="controlled-demo-register", reasonCodes=[], approvalReference=entry.reference,
                  rightsNotice=" ".join(filter(None, ("FAO internal noncommercial demonstration.",
                                                     notice, entry.conditions))))
    if entry.evidence_sha256:
        result["demoEvidenceSha256"] = entry.evidence_sha256


def assess_reuse(catalog_row, *, byte_verified, original_page, page_count, native_supported, approval=None,
                 page_record=None, intended_use=PUBLIC_USE, demo_register=None):
    rights = assess_rights(catalog_row, original_page=original_page, approval=approval, page_record=page_record,
                           intended_use=intended_use, demo_register=demo_register)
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
