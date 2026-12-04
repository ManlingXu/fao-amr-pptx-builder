"""Build extractive Studio plans against pinned original pages, entirely offline."""
from __future__ import annotations

import json
import os
from contextlib import nullcontext
from copy import copy
import re
from collections import defaultdict
from io import BytesIO
from zipfile import ZipFile, ZIP_DEFLATED
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path, PureWindowsPath

from .brief_index import read_verified_manifest
from .evidence_ingest import extract_pages, read_visual_asset
from .evidence_metadata import publication_year, validate_source_uri
from .edition_scope import explicit_title_scope
from .evidence_disk import open_evidence_index
from datetime import date
from .demo_permissions import CONTROLLED_DEMO, PUBLIC_USE, load_demo_register
from .reuse_eligibility import assess_reuse, assess_rights, has_demo_publisher_grant, native_page_rights_flags
from .assembly import _Source, _Draft


_ARABIC_TERMS = {
    "الترصد": "surveillance", "المراقبة": "monitoring", "الرصد": "surveillance",
    "مبيعات": "sales", "استهلاك": "consumption", "استخدام": "use",
    "المضادات الحيوية": "antibiotics", "مضادات الميكروبات": "antimicrobial",
    "الدواجن": "poultry", "الأبقار": "cattle", "الخنازير": "pigs", "المزارع": "farms",
    "المملكة المتحدة": "United Kingdom", "المقاومة": "resistance", "مقاومة": "resistance",
    "حوكمة": "governance", "تنسيق": "coordination", "جمع البيانات": "data collection",
    "مواءمة البيانات": "data harmonisation", "توحيد البيانات": "data harmonisation",
    "توعية": "awareness outreach", "الصحة الواحدة": "One Health",
    "الماشية": "livestock", "بيطري": "veterinary",
}
_YEAR = r"(?:19|20)\d{2}"
_VARSS = r"(?:UK[\s‐‑–—-]*)?VARSS"
_REPORT_YEAR = re.compile(rf"\b{_VARSS}[\s‐‑–—-]*(?:(?:report|edition|تقرير|لعام|عام)\s*)?({_YEAR})\b|\b({_YEAR})\s+{_VARSS}\b", re.I)
_AR_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
_OUTCOMES = tuple(re.compile(p, re.I) for p in (
    r"\bmortalit\w*\b|\bdeaths?\b|\bfatalit\w*\b|الوفيات",
    r"\bhospitali[sz]ations?\b|\bhospital admissions?\b",
    r"\b(?:income|profits?|revenue)\b|الدخل",
    r"\b(?:adverse (?:events?|reactions?)|side effects?)\b",
    r"\b(?:vaccin(?:ation|e) coverage|immuni[sz]ation coverage)\b",
    r"\b(?:budgets?|expenditure|costs?)\b|预算|الميزانية",
))
_PERCENT = re.compile(r"(?<![\d.])(\d+(?:[.,]\d+)?)\s*(?:%|٪|percent\b|per cent\b)", re.I)
_PLACEHOLDER = re.compile(r"(?:slide|page|diapositive)\s*\d+", re.I)
_CREDIT = re.compile(r"^(?:©|https?://|(?:sources?|references?)\s*:|UK[- ]?VARSS report\b)", re.I)
_SALES = re.compile(r"\bsales?\b|\bsold\b|\bventas\b|مبيعات|销售", re.I)
_KNOWLEDGE_CHECK = re.compile(r"\bknowledge[ -]+checks?\b|知识测验|知識測驗|اختبار المعرفة", re.I)


def _supports_request(query, claims):
    """Require a claimed outcome/percentage to occur together in an original passage."""
    outcomes = [p for p in _OUTCOMES if p.search(query)]
    amounts = {n.replace(",", ".") for n in _PERCENT.findall(query)}
    if not amounts and not outcomes:
        return True
    for claim in claims:
        text = claim["text"].translate(_AR_DIGITS)
        available = {n.replace(",", ".") for n in _PERCENT.findall(text)}
        if all(p.search(text) for p in outcomes) and amounts <= available:
            return True
    return False


def _expanded(query):
    normalized = query.translate(_AR_DIGITS)
    # Keep the authored query intact and accept optional vowel marks on the same
    # Arabic terms. The English pivots use words already stored in the FTS index.
    arabic = re.sub(r"[\u0640\u064b-\u0652\u0670]", "", normalized)
    pivots = dict.fromkeys(english for ar, english in _ARABIC_TERMS.items() if ar in arabic)
    if _KNOWLEDGE_CHECK.search(arabic):
        pivots["quiz"] = None
    return " ".join([normalized, *pivots]).strip()


def _ref(obj, field, value, start=0, end=None):
    end = len(value) if end is None else end
    return {"object_id": obj["object_id"], "kind": obj["kind"], "field": field,
            "excerpt": value[start:end], "start": start, "end": end}


def _relevance(text, query):
    terms = {w for w in re.findall(r"[^\W_]{3,}", query.casefold())
             if w not in {"the","and","about","with","report","slide","slides","what","for","was"}}
    return sum(w in text.casefold() for w in terms)


def _heading(page, query):
    title = page["title"].strip()
    words = [o for o in page["objects"] if o["kind"] == "text"]
    if not _PLACEHOLDER.fullmatch(title):
        for obj in words:
            if obj["text"].strip() == title:
                start = obj["text"].find(title)
                return title, _ref(obj, "text", obj["text"], start, start+len(title))
        return title, None
    # Keep navigation labels stable when a different brief selects the same original.
    # Publisher text order is available even in snapshots without title placeholders.
    for obj in words:
        text = obj["text"].strip()
        if (not 2 <= len(text) <= 104 or "\n" in text or _CREDIT.match(text) or _PLACEHOLDER.fullmatch(text)
                or re.match(r"^(?:(?:question|answer|correct answer|问题|答案|السؤال|الإجابة)\s*[:：\d]|[A-D][).]\s)", text, re.I)
                or text[-1] in ".!?。！？,;:" or not any(ch.isalpha() for ch in text)):
            continue
        start = obj["text"].find(text)
        return text, _ref(obj, "text", obj["text"], start, start+len(text))
    for obj in page["objects"]:
        if obj["kind"] == "chart" and obj["chart"].get("title"):
            text = obj["chart"]["title"]
            return text, _ref(obj, "title", text)
    return title, None


def _plain(obj, title, query):
    value = obj["text"]
    lines = sorted(re.finditer(r"[^\n]+", value), key=lambda m: _relevance(m.group(), query), reverse=True)
    for m in lines:
        line = m.group().strip()
        if len(line) < 12 or line.casefold() == title.strip().casefold() or _CREDIT.match(line):
            continue
        if len(line) > 310:
            # Keep complete sentences and preserve the source offsets.
            sentence = re.match(r".{12,309}?[.!?。！？](?:\s|$)", line)
            if not sentence:
                continue
            line = sentence.group().rstrip()
        start = m.start() + m.group().find(line)
        return {"text": line, "basis": "verbatim", "references": [_ref(obj, "text", value, start, start + len(line))]}


def _display_number(value, fmt):
    if not fmt or not re.fullmatch(r"(?:#,##)?0(?:\.0{1,6})?%?", fmt):
        return value
    digits = len(fmt.rstrip("%").partition(".")[2])
    try:
        raw = Decimal(value) * (100 if fmt.endswith("%") else 1)
        rounded = raw.quantize(Decimal(1).scaleb(-digits), rounding=ROUND_HALF_UP)
        return f"{rounded:{',' if ',' in fmt else ''}.{digits}f}" + ("%" if fmt.endswith("%") else "")
    except InvalidOperation:
        return value


def _chart_claim(obj, query):
    chart = obj["chart"]
    fields = {e["field"]: e["text"] for e in obj["excerpts"]}
    ranked = sorted(enumerate(chart.get("series", [])),
                    key=lambda item: bool(item[1].get("name") and item[1]["name"].casefold() in query.casefold()),
                    reverse=True)
    for i, series in ranked:
        points = series.get("points", [])
        if not points or not series["name"]:
            continue
        donor = (series.get("category_source") or {}).get("series_index", i)
        refs = []
        def field(k):
            refs.append(_ref(obj, k, fields[k]))
            return fields[k]
        heading = field(f"series.{i}.name")
        labels = []
        for axis in series["axis_ids"]:
            if fields.get(f"axes.{axis}.title"):
                labels.append(field(f"axes.{axis}.title"))
        if labels:
            heading += " (" + " · ".join(labels) + ")"
        values = []
        fmt = series.get("number_format")
        if fmt:
            refs.append(_ref(obj, f"chart.series.{i}.number_format", fmt))
        for p in ([points[0], points[-1]] if len(points) > 1 else points):
            idx = p["index"]
            category = field(f"series.{donor}.category.{idx}")
            value = field(f"series.{i}.value.{idx}")
            values.append(f"{category} = {_display_number(value, fmt)}")
        return {"text": heading + "\n" + " · ".join(values), "basis": "native_transcription", "references": refs}


def _table_claim(obj, query):
    rows = obj["table"]["rows"]
    if len(rows) < 2:
        return
    candidates = list(enumerate(rows[1:], 2))
    terms = set(re.findall(r"\w{3,}", query.casefold()))
    candidates.sort(key=lambda pair: sum(t in " ".join(pair[1]).casefold() for t in terms), reverse=True)
    for r, row in candidates:
        pairs, refs = [], []
        for c, (label, value) in enumerate(zip(rows[0], row), 1):
            if label.strip() and value.strip() and len(label) + len(value) <= 140:
                pairs.append(f"{label} = {value}")
                refs.extend((_ref(obj, f"r1c{c}", label), _ref(obj, f"r{r}c{c}", value)))
        if len(pairs) >= 2:
            return {"text": " · ".join(pairs[:4]), "basis": "native_transcription", "references": refs[:8]}


def _claims(page, preferred, query):
    # Titles, pictures and search scores alone cannot supply a factual passage.
    priority = {k: i for i, k in enumerate(preferred)}
    title, _ = _heading(page,query)
    ordered = sorted(page["objects"], key=lambda o: (priority.get(o["object_id"], 4),
                     {"chart": 0, "table": 1, "text": 2, "notes": 3}.get(o["kind"], 4)))
    result = []
    for obj in ordered:
        kind = obj["kind"]
        if kind == "chart":
            claim = _chart_claim(obj, query)
        elif kind == "table":
            claim = _table_claim(obj, query)
        elif kind in {"text", "notes"}:
            claim = _plain(obj, title, query)
        else:
            continue
        if result and preferred and obj["object_id"] not in priority and not _relevance(obj["text"], query):
            continue
        if claim and len(claim["text"]) <= 440 and all(c["text"] != claim["text"] for c in result):
            if sum(len(c["text"]) for c in result) + len(claim["text"]) <= 470:
                result.append(claim)
        if len(result) == 2:
            break
    return result


class StudioEvidence:
    def __init__(self, manifest, originals_dir, catalogue, *, public_session=False):
        self.root = Path(originals_dir).resolve(strict=True)
        self.original_cache = None
        if public_catalogue := os.getenv("PPT_STUDIO_PUBLIC_CATALOGUE"):
            from .original_cache import OriginalCache
            cache = os.environ["PPT_STUDIO_ORIGINAL_CACHE"]
            self.original_cache = OriginalCache(public_catalogue, cache,
                                               int(os.getenv("PPT_STUDIO_CACHE_MIB", "384")) * 1024**2)
        catalogue = Path(catalogue)
        self.collection_inputs = (Path(manifest), catalogue)
        coverage_path=os.getenv("PPT_STUDIO_REUSE_COVERAGE")
        self.coverage_path = Path(coverage_path) if coverage_path else None
        if coverage_path:
            self.collection_inputs += (self.coverage_path,)
        semantic_model = os.getenv("PPT_STUDIO_SEMANTIC_MODEL")
        if semantic_model:
            self.collection_inputs += (Path(semantic_model),)
        self.collection_stamp = tuple(self.file_stamp(path.stat()) for path in self.collection_inputs)
        if catalogue.suffix.casefold() == ".csv":
            rows = [dict(row, source_id=row["id"], file=row["id"] + ".pptx", source_uri=row["source_page"])
                    for row in read_verified_manifest(catalogue)]
        else:
            rows = json.loads(catalogue.read_text(encoding="utf-8-sig"))
        self.sources = {}
        for row in rows:
            key = row["source_id"]
            if (not re.fullmatch(r"[A-Za-z0-9][\w.\-]{0,119}", key, re.ASCII) or key in self.sources
                    or not re.fullmatch(r"[0-9a-f]{64}", row.get("sha256", ""))):
                raise ValueError("The source catalogue requires unique identifiers and pinned SHA-256 editions.")
            if row.get("source_uri"):
                validate_source_uri(row["source_uri"])
            self.sources[key] = {**row,"id":key,"source_page":row.get("source_uri") or row.get("source_page") or ""}
        self.index = open_evidence_index(manifest,semantic_model=semantic_model)
        self.pages = {}
        self.coverage={}
        self.release_active=bool(coverage_path)
        if coverage_path:
            coverage=json.loads(Path(coverage_path).read_text(encoding="utf-8"))
            if coverage.get("schemaVersion")!=1:
                raise ValueError("Unsupported native reuse coverage manifest.")
            for sid,doc in coverage["sources"].items():
                if self.sources.get(sid,{}).get("sha256")==doc.get("sourceSha256"):
                    for entry in doc["pages"]:
                        key=(sid,entry["page"])
                        if key in self.coverage:
                            raise ValueError("Duplicate original page in native reuse coverage.")
                        self.coverage[key]=(doc,entry)
        for page in self.index.locations():
            key = (page["source_id"], page["source_sha256"], page["page_number"])
            if key in self.pages or self.sources.get(key[0], {}).get("sha256") != key[1]:
                raise ValueError("Page manifest and trusted source catalogue disagree on an edition or page.")
            self.pages[key] = page["page_id"]
        self._configure_policy(public_session)

    def policy_view(self, *, public_session):
        """Share pinned source bytes, search and cache leases; recalculate every use decision."""
        view = copy(self)
        view._configure_policy(public_session)
        return view

    def _configure_policy(self, public_session):
        self.public_session = public_session
        self.intended_use = PUBLIC_USE if public_session else os.getenv("PPT_STUDIO_USE_CONTEXT", PUBLIC_USE)
        if self.intended_use not in (PUBLIC_USE, CONTROLLED_DEMO):
            raise ValueError("Unknown intended use for whole-slide reuse.")
        register = os.getenv("PPT_STUDIO_DEMO_PERMISSIONS") if self.intended_use == CONTROLLED_DEMO else None
        watched = {}
        self.demo_register = load_demo_register(register, watched_files=watched)
        self.timed_decisions = any(d.expires_on or d.reviewed_on > date.today() for d in self.demo_register.values())
        self.inputs = self.collection_inputs + tuple(watched)
        self.stamp = (self.collection_stamp + tuple(self.file_stamp(s) for s in watched.values())
                      + ((date.today(),) if self.timed_decisions else ()))
        self.blocked_native = set()
        for key, page_id in self.pages.items():
            decision = self.release_decision(key[0], key[2])
            if decision is not None or public_session:
                # Anonymous plans need a positive, edition-bound release decision.
                if not decision or not decision["nativeReuse"]:
                    self.blocked_native.add(page_id)
                continue
            rec=self.sources[key[0]]
            base=assess_rights(rec,original_page=key[2],approval=rec.get("reuse_approval"))
            if (key not in self.demo_register and not base["permitted"]
                    and not (self.intended_use == CONTROLLED_DEMO and has_demo_publisher_grant(rec))
                    and "page-exceptions-unchecked" not in base["reasonCodes"]):
                self.blocked_native.add(page_id)
        self.plan_exclusions = self.blocked_native if public_session else frozenset()
        self.stats = {"decks": len({k[0] for k in self.pages}), "slides": len(self.pages), "failures": [],
                      "retrievalStrategy":getattr(self.index,"strategy","hybrid-lexical-concept"),
                      "planningCandidates":len(self.pages) - len(self.plan_exclusions), "intendedUse":self.intended_use}
        if self.release_active:
            self.stats["technicallyCopyable"] = sum(
                doc.get("byteVerified") is True and type(doc.get("pageCount")) is int
                and 1 <= page <= doc["pageCount"] and entry["technicalStatus"] == "native-copy-supported"
                for (source,page), (doc,entry) in self.coverage.items()
                if (source,doc["sourceSha256"],page) in self.pages)
            self.stats["nativeEligible"] = len(self.pages) - len(self.blocked_native)
        self.check_current()

    @staticmethod
    def file_stamp(stats):
        return stats.st_dev, stats.st_ino, stats.st_size, stats.st_mtime_ns, stats.st_ctime_ns

    def _stamp(self):
        return tuple(self.file_stamp(path.stat()) for path in self.inputs) + ((date.today(),) if self.timed_decisions else ())

    def is_current(self):
        try:
            return self.stamp == self._stamp()
        except OSError:
            return False

    def check_current(self):
        if not self.is_current():
            raise ValueError("The evidence collection changed. Start a new session and review the source selection.")

    def operator_approval(self, source, n):
        """Only edition- and page-scoped decisions from server configuration."""
        meta=self.sources[source]
        approval=meta.get("reuse_approval")
        status=assess_rights(meta,original_page=n,approval=approval)["rightsStatus"]
        if status in {"approved-whole-slide","denied-whole-slide"}:
            return approval
        covered=self.coverage.get((source,n))
        return covered[1].get("reuseApproval") if covered else None

    def current_rights(self, source, n, page):
        return assess_rights(self.sources[source], original_page=n, page_record=page,
                             approval=self.operator_approval(source,n), intended_use=self.intended_use,
                             demo_register=self.demo_register)

    def release_decision(self, source, n):
        baseline = self._public_release_decision(source, n)
        if baseline is None or self.intended_use == PUBLIC_USE:
            return baseline
        matched = self.coverage.get((source,n))
        if not matched:
            return dict(baseline, intendedUse=self.intended_use, reviewStatus="review-required")
        doc, entry = matched
        meta = self.sources[source]
        # Only a rights scan of the pinned original can clear page exceptions.
        screen = None
        if isinstance(entry.get("rightsFlags"),list) and doc.get("byteVerified") is True:
            screen = dict(source_id=source, source_sha256=meta["sha256"], page_number=n,
                          kind="pptx", rights_flags=entry["rightsFlags"])
        decision = self.current_rights(source,n,screen)
        technical = baseline["technicalStatus"]
        supported = (doc.get("byteVerified") is True and type(doc.get("pageCount")) is int
                     and 1 <= n <= doc["pageCount"] and technical == "native-copy-supported")
        if entry["rightsStatus"] == "denied-whole-slide":
            decision.update(permitted=False, reviewStatus="denied", reasonCodes=["documented-denial"])
        elif (screen is None and baseline["nativeReuse"] and entry["rightsStatus"] in {"cc-by-4.0","ogl-v3"}
              and set(decision["reasonCodes"]) == {"page-exceptions-unchecked"}):
            # Compatibility with the previously shipped public, page-screened release.
            decision = dict(baseline, intendedUse=self.intended_use, reviewStatus="permitted")
        if not supported and technical not in decision["reasonCodes"]:
            decision["reasonCodes"] = [*decision["reasonCodes"], technical]
        return dict(decision, nativeReuse=decision["permitted"] and supported,
                    searchable=True, technicalStatus=technical)

    def _public_release_decision(self, source, n):
        """One edition/page decision for curation, explicit pins, preview and export."""
        if not self.release_active:
            return None
        meta=self.sources[source]
        local=assess_rights(meta,original_page=n,approval=self.operator_approval(source,n))
        matched=self.coverage.get((source,n))
        if not matched:
            return dict(local,nativeReuse=False,searchable=True,technicalStatus="coverage-unavailable",
                        reasonCodes=["page-coverage-unavailable"])
        doc,entry=matched
        technical=entry["technicalStatus"]
        supported=(doc.get("byteVerified") is True and type(doc.get("pageCount")) is int
                   and 1<=n<=doc["pageCount"] and technical=="native-copy-supported")
        status=entry["rightsStatus"]
        # A local, scoped human decision can release an ordinary review hold.
        # A recorded denial, missing technical coverage or failed copy is binding.
        if local["rightsStatus"]=="denied-whole-slide":
            result=dict(local)
            allowed=False
        elif local["rightsStatus"]=="approved-whole-slide" and status!="denied-whole-slide":
            result=dict(local)
            allowed=True
        else:
            result={**local, **{k:doc[k] for k in ("attribution","sourceNotice","licenseUrl","rightsNotice") if k in doc},
                    **{k:entry[k] for k in ("rightsStatus","rightsBasis","reasonCodes","approvalReference") if k in entry}}
            allowed=(entry["nativeReuse"] is True and status in {"cc-by-4.0","ogl-v3"}
                     and local["rightsStatus"]==status)
            if status=="approved-whole-slide":
                allowed=False
                result["reasonCodes"]=["missing-scoped-operator-approval"]
        result.update(nativeReuse=allowed and supported,permitted=allowed,searchable=True,technicalStatus=technical,
                      reviewStatus="permitted" if allowed else "denied" if status=="denied-whole-slide" else "review-required")
        if not supported and technical not in result["reasonCodes"]:
            result["reasonCodes"]=[*result["reasonCodes"],technical]
        return result

    def path(self, source_id):
        self.check_current()
        name = self.sources[source_id]["file"]
        win = PureWindowsPath(name)
        path = (self.root / name).resolve(strict=True)
        if win.drive or win.root or ".." in win.parts or not path.is_relative_to(self.root) or path.suffix.lower() not in (".pptx", ".pdf"):
            raise ValueError("Original file must be inside the trusted originals directory.")
        return path

    def open_source(self, source_id):
        try:
            return nullcontext(self.path(source_id))
        except FileNotFoundError:
            if self.original_cache is None:
                raise ValueError("The pinned original file is unavailable.") from None
            return self.original_cache.open(source_id, self.sources[source_id]["sha256"])

    def page_citation(self, page, query=""):
        """Locator metadata only. Opening a citation never grants copy permission."""
        sid, ordinal = page["source_id"], page["page_number"]
        meta = self.sources[sid]
        decision = self.release_decision(sid, ordinal)
        if decision:
            status = ("eligible for reuse" if decision["nativeReuse"] else
                      ", ".join(decision["reasonCodes"]) or decision["rightsStatus"])
        else:
            decision = self.current_rights(sid, ordinal, None)
            status = "rights review required" if page["page_id"] in self.blocked_native else "reuse verification required"
        title = page["title"]
        if _PLACEHOLDER.fullmatch(title.strip()):
            title, _ = _heading(self.index.get_page(page["page_id"]), query)
        return {"sourceTitle":meta.get("title") or sid, "sourceUrl":meta.get("source_uri") or meta.get("source_page"),
                "page":ordinal, "pageTitle":title, "sourceId":sid, "sourceSha256":page["source_sha256"],
                "evidenceId":page["page_id"], "reuseStatus":status, "rightsStatus":decision["rightsStatus"],
                "technicalStatus":decision.get("technicalStatus", "unverified"),
                "reviewStatus":decision.get("reviewStatus"), "intendedUse":decision.get("intendedUse"),
                "reasonCodes":list(decision.get("reasonCodes", []))}

    def discover(self, query, min_year=None):
        self.check_current()
        scope = self.edition_scope(query)
        allowed = {pid for (sid, _, _), pid in self.pages.items() if sid in scope} if scope else None
        hits = self.index.search(_expanded(query), limit=5, min_year=min_year, eligible_page_ids=allowed)
        return [self.page_citation(page, query) for page in hits["results"]]

    def edition_scope(self, query):
        query = query.translate(_AR_DIGITS)
        scope = {k for k in self.sources if re.search(r"(?<![\w-])"+re.escape(k)+r"(?![\w-])", query, re.I)}
        # Preserve even an unknown explicitly named ID. An empty lookup must
        # report the missing edition instead of widening to a global search.
        scope.update(s.casefold() if s.casefold() in self.sources else s.casefold().rstrip(".") for s in re.findall(
            r"\b(?:source[_ ]id|edition[_ ]id)\s*[:=]\s*([a-z0-9][a-z0-9._-]{0,119})", query, re.I))
        named = explicit_title_scope(query, self.sources)
        if named:
            return scope or named
        years = {next(v for v in match.groups() if v) for match in _REPORT_YEAR.finditer(query)}
        if years:
            scope.update("vmd-uk-varss-" + year for year in years)
        return scope

    def _read(self, source, digest, numbers, *, native=False):
        meta = self.sources[source]
        with self.open_source(source) as path:
            rows = extract_pages(path, source, expected_sha256=digest, page_numbers=numbers,
                                 source_uri=meta.get("source_uri") or None)
            if native and path.suffix.casefold()==".pptx":
                with ZipFile(path) as archive:
                    probe=_Source(archive)
                    flags_memo={}
                    for row in rows:
                        n=row["page_number"]
                        release=self.release_decision(source,n)
                        if release is not None and not release["nativeReuse"]:
                            row["reuse_eligibility"]=release
                            continue
                        approval=self.operator_approval(source,n)
                        row["rights_flags"]=native_page_rights_flags(probe,n,flags_memo,catalog_row=meta)
                        try:
                            single=_Source(archive)
                            selected=single.select(n)
                            with ZipFile(BytesIO(),"w",compression=ZIP_DEFLATED) as output:
                                _Draft(output,native_reuse=True).finish([(single,selected)],[single])
                            support=True
                        except (ValueError,KeyError,TypeError):
                            support=False
                        row["reuse_eligibility"]=assess_reuse(meta,byte_verified=True,original_page=n,
                            page_count=len(probe.slides),native_supported=support,approval=approval,page_record=row,
                            intended_use=self.intended_use,demo_register=self.demo_register)
        for row in rows:
            if row["page_id"] != self.pages.get((source, digest, row["page_number"])):
                raise ValueError("The selected page identity differs from its original.")
        return {p["page_number"]: p for p in rows}

    def _row(self, page, preferred, query, *, native=False):
        sid, n = page["source_id"], page["page_number"]
        rec = self.sources[sid]
        indexed = self.index.get_page(page["page_id"])
        claims = _claims(page, preferred, query)
        if not claims and not native:
            return None
        visual = None
        for obj in page["objects"]:
            if obj["kind"] != "image" or obj.get("asset_mime_type") not in {"image/png", "image/jpeg"}:
                continue
            permit = next((a for a in rec.get("approved_images", []) if a.get("page_number") == n
                           and a.get("asset_sha256") == obj["asset_sha256"] and a.get("credit") and a.get("license")), None)
            if permit:
                visual = {k: obj[k] for k in ("object_id", "asset_sha256", "asset_mime_type")}
                visual.update(credit=permit["credit"], license=permit["license"])
                break
        body = "\n\n".join(c["text"] for c in claims)
        title, title_ref = _heading(page, query)
        return {"slide_id": page["page_id"], "deck_id": sid, "source_hash": page["source_sha256"],
                "slide_number": n, "deck_title": rec.get("title") or sid, "title": title, "title_reference": title_ref,
                "evidence": body, "body": body, "stage": "Context", "reason": "Selected passages verified against the pinned original.",
                "source_url": rec.get("source_uri") or "", "issued": str(rec.get("issued") or indexed.get("issued") or ""),
                "language": indexed.get("language") or rec.get("language") or "",
                "format": page["kind"], "claims": claims, "visual": visual, "preferred": preferred, "query": query}

    def selection(self, selected, query, *, strict=True, limit=None, min_year=None, reviewed=(), native=False,
                  copy_holds=None):
        if not isinstance(selected, list) or not 1 <= len(selected) <= (20 if strict else 50):
            raise ValueError("Select between one and twenty original pages.")
        groups, keys = defaultdict(list), []
        for ref in selected:
            if not isinstance(ref, dict):
                raise ValueError("Each selection needs a source, SHA-256 and original page.")
            key = (ref.get("source_id"), ref.get("source_sha256"), ref.get("page_number"))
            if (not all(isinstance(k, str) for k in key[:2]) or type(key[2]) is not int
                    or key in keys or key not in self.pages):
                raise ValueError("Unknown, repeated or mismatched edition and original page.")
            if strict and native and self.pages[key] in self.blocked_native:
                release=self.release_decision(key[0],key[2])
                reason=", ".join(release["reasonCodes"]) if release else "catalogue rights"
                raise ValueError("Whole-slide reuse unavailable for this page: "+reason)
            if min_year is not None:
                issued = self.sources[key[0]].get("issued") or self.index.get_page(self.pages[key]).get("issued")
                if not issued or publication_year(issued) < min_year:
                    raise ValueError("A selected page is outside the requested publication year range.")
            groups[key[:2]].append(key[2])
            keys.append(key)
        originals={}
        for key,numbers in groups.items():
            try:
                originals[key]=self._read(*key,numbers,native=native)
            except (OSError,ValueError):
                if strict or not native:
                    raise
                originals[key]={}
        existing = {r["slide_id"]: r for r in reviewed}
        rows = []
        for ref, (source, digest, n) in zip(selected, keys):
            page = originals[(source, digest)].get(n)
            if not page:
                if copy_holds is not None:
                    copy_holds[self.pages[(source,digest,n)]] = ("original-file verification required", {})
                continue
            previous = existing.get(page["page_id"])
            preferred = [m["object_id"] for m in ref.get("matched_objects", [])] if not strict else []
            if previous:
                row = self._row(page, previous["preferred"], previous["query"], native=native)
                if row:
                    row.update({k:previous[k] for k in ("reason","role","dependency_page_ids") if k in previous})
                    if native:
                        row["reuse_eligibility"]=page.get("reuse_eligibility",{})
                if row != previous:
                    raise ValueError("The reviewed original evidence is no longer available.")
            else:
                row = self._row(page, preferred, query, native=native)
            if native and page["kind"] != "pptx":
                if strict:
                    raise ValueError("Select a PPTX original for native reuse, or choose Reconstruction for PDF evidence.")
                continue
            if native and not page["reuse_eligibility"]["nativeReuse"]:
                if copy_holds is not None:
                    decision = page["reuse_eligibility"]
                    copy_holds[page["page_id"]] = (", ".join(decision.get("reasonCodes", [])) or "whole-slide review required", decision)
                if strict:
                    raise ValueError("Whole-slide reuse unavailable for this page: "+
                                     ", ".join(page["reuse_eligibility"]["reasonCodes"]))
                continue
            if native and row and not previous:
                row["reuse_eligibility"]=page["reuse_eligibility"]
                row["role"] = ref.get("role","content") if not strict else "content"
                row["dependency_page_ids"] = ref.get("dependency_page_ids",[]) if not strict else []
                if not strict:
                    row["reason"] = ref.get("selection_reason",row["reason"])
            if row and (strict or _supports_request(query, row["claims"])):
                rows.append(row)
            elif strict:
                raise ValueError(f"No quotable original field found on page {n} of {source}.")
            if limit and len(rows) == limit:
                break
        return rows

    def _curate(self, query, count, blocked, scope, min_year, audience, purpose):
        from .slide_curation import curate_slides
        def supports(pid, hit):
            preferred = [m["object_id"] for m in hit["matched_objects"]]
            return _supports_request(query, _claims(self.index.get_page(pid), preferred, query))
        constrained = _PERCENT.search(query) or any(p.search(query) for p in _OUTCOMES)
        return curate_slides(self.index, query, limit=count, source_ids=scope or None, min_year=min_year,
                             audience=audience, purpose=purpose, blocked_page_ids=set(blocked) | self.plan_exclusions,
                             sources=self.sources,
                             supports_page=supports if constrained else None)["slides"]

    def storyline(self, topic, count, blocked, scope, min_year, *, audience="", purpose=""):
        query = _expanded(topic)
        hits = self._curate(query, count, blocked, scope or self.edition_scope(query), min_year, audience, purpose)
        return [{**self.page_citation(hit, query), "role":hit["role"], "selectionReason":hit["selection_reason"],
                 "dependencies":hit["dependency_page_ids"],
                 "objectIds":[m["object_id"] for m in hit["matched_objects"]]} for hit in hits]

    def replacement_candidates(self, topic, proposals, preceding):
        # A page included for narrative context is a replacement only if it also
        # matches the new topic and its dependencies already precede the slot.
        eligible = {row["evidenceId"]: row for row in proposals
                    if set(row.get("dependencies", [])) <= preceding}
        if not eligible:
            return []
        hits = self.index.search(_expanded(topic), limit=len(eligible), eligible_page_ids=set(eligible))["results"]
        return [eligible[hit["page_id"]] for hit in hits]

    def search(self, topic, count, blocked, scope, min_year, *, native=False, audience="", purpose="",
               storyline=None, alternatives=True):
        query = _expanded(topic)
        scope = scope or self.edition_scope(query)
        if native:
            if storyline is None:
                storyline = self.storyline(topic, count, blocked, scope, min_year, audience=audience, purpose=purpose)
            if not storyline:
                return []
            unavailable=set(blocked)|self.blocked_native
            selected=[]
            holds = {}
            # Verify the full-library plan first. Use a separate, explicitly labelled
            # copyable alternative only for automatic briefs with a remaining slot.
            priority = [{"source_id":c["sourceId"], "source_sha256":c["sourceSha256"], "page_number":c["page"],
                         "page_id":c["evidenceId"], "role":c["role"], "selection_reason":c["selectionReason"],
                         "matched_objects":[{"object_id":oid} for oid in c["objectIds"]],
                         "dependency_page_ids":c["dependencies"]} for c in storyline if c["evidenceId"] not in unavailable]
            while len(selected)<count:
                if priority:
                    hits, priority = priority, []
                elif alternatives:
                    hits=self._curate(query,count-len(selected),unavailable,scope,min_year,audience,purpose)
                else:
                    break
                if not hits:
                    break
                unavailable.update(h["page_id"] for h in hits)
                batch=self.selection(hits,query,strict=False,min_year=min_year,native=True,copy_holds=holds)
                available={r["slide_id"] for r in selected}
                for row in batch:
                    if set(row.get("dependency_page_ids",())) <= available:
                        selected.append(row)
                        available.add(row["slide_id"])
                        if len(selected) == count:
                            break
            for candidate in storyline:
                if candidate["evidenceId"] in holds:
                    candidate["reuseStatus"], decision = holds[candidate["evidenceId"]]
                    candidate.update({k:decision[k] for k in ("reasonCodes","technicalStatus","rightsStatus","reviewStatus","intendedUse")
                                      if k in decision})
            return selected
        results = []
        for source in sorted(scope) if scope else [None]:
            if source and source not in self.sources:
                continue
            results.extend(self.index.search(query, limit=50, source_id=source, min_year=min_year)["results"])
        hits = [r for r in sorted(results, key=lambda r: -r["score"]) if r["page_id"] not in blocked]
        # Require an object hit for unscoped topical searches; an explicit report may
        # legitimately match its catalogue title rather than a repeated slide label.
        eligible = []
        for hit in hits:
            matches = hit["matched_objects"]
            if not scope and not any("text" in m["matched_fields"] for m in matches):
                continue
            tentative = _claims(self.index.get_page(hit["page_id"]), [m["object_id"] for m in matches], query)
            if _SALES.search(query):
                heading, _ = _heading(self.index.get_page(hit["page_id"]),query)
                if not _SALES.search(" ".join([heading, *(c["text"] for c in tentative)])):
                    continue
            if tentative and _supports_request(query, tentative):
                eligible.append(hit)
                if len(eligible) >= count:
                    break
        if not eligible:
            return []
        return self.selection(eligible[:50], query, strict=False, limit=count, min_year=min_year)

    def verify(self, rows):
        groups = defaultdict(list)
        for row in rows:
            groups[(row["deck_id"],row["source_hash"])].append(row["slide_number"])
        originals = {key:self._read(*key, numbers) for key, numbers in groups.items()}
        for row in rows:
            page = originals[(row["deck_id"],row["source_hash"])][row["slide_number"]]
            fresh = self._row(page, row["preferred"], row["query"])
            if fresh != row:
                raise ValueError("The selected evidence fields or visual differ from the original.")
            visual = row["visual"]
            if visual:
                with self.open_source(row["deck_id"]) as path:
                    image = read_visual_asset(path, page, visual["object_id"])
                yield image
            else:
                yield None

    def preview_picture(self, row):
        page = self.index.get_page(row["slide_id"])
        with self.open_source(row["deck_id"]) as path:
            return read_visual_asset(path, page, row["visual"]["object_id"])
