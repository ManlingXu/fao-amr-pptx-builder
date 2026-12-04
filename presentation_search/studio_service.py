"""Session-scoped slide retrieval, dialogue, review and versioned export."""
from __future__ import annotations

import hashlib
import json
import re
import tempfile
from copy import deepcopy
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from threading import Lock
from unicodedata import normalize

from . import brief_conversation as conversation
from . import studio_model
from .brief_index import build_brief_index, order_story
from .studio_export import publish
from .native_slides import build_native
from .studio_evidence import StudioEvidence


DEFAULTS = {"count": 5, "language": "en", "audience": "General audience", "mode": "hybrid",
            "min_year": None, "template": "original", "model": "offline", "purpose":""}
_INDEX_LOCK = Lock()


@dataclass
class StudioSession:
    topic: str = ""
    cover_title: str = ""
    settings: dict = field(default_factory=lambda: dict(DEFAULTS))
    selected: list = field(default_factory=list)
    excluded: set = field(default_factory=set)
    adaptations: dict = field(default_factory=dict)
    versions: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    reply: str = ""
    model_used: bool = False
    agent_trace: list = field(default_factory=list)
    artifact_result: dict = field(default_factory=dict)
    evidence_scope: set = field(default_factory=set)
    storyline: list = field(default_factory=list)
    pinned: bool = False


@lru_cache(maxsize=2)
def _load_index(path, signature):
    return build_brief_index(path)


def _stamp(path):
    stat = path.stat()
    return path.name, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


def _settings(previous, changes):
    cfg = dict(previous)
    if changes:
        if set(changes) - set(DEFAULTS):
            raise ValueError("The request contains an unknown brief setting.")
        cfg.update(changes)
    for field, options in (("mode", ("hybrid", "compilation", "reconstruction")),
                           ("model", ("offline", "ollama", "openai")), ("template", ("original", "field", "nsa", "custom"))):
        if cfg[field] not in options:
            raise ValueError(f"Choose a supported {field}.")
    if type(cfg["count"]) is not int or not 1 <= cfg["count"] <= 20:
        raise ValueError("Choose 1–20 slides.")
    if cfg["min_year"] is not None and (type(cfg["min_year"]) is not int or not 1900 <= cfg["min_year"] <= 2099):
        raise ValueError("Enter a publication year between 1900 and 2099.")
    for key, limit in (("audience", 180), ("language", 60),("purpose",240)):
        if not isinstance(cfg[key], str) or len(cfg[key].strip()) > limit:
            raise ValueError(f"Please shorten the {key} setting.")
        cfg[key] = cfg[key].strip() or DEFAULTS[key]
    aliases = {"english": "en", "中文": "zh", "chinese": "zh", "简体中文": "zh", "zh-cn": "zh"}
    cfg["language"] = aliases.get(cfg["language"].casefold(), cfg["language"])
    return cfg


def _is_zh(value):
    return bool(re.search(r"[\u3400-\u9fff]", value))


def _discussion(row, language):
    questions = {
        "Context": ("Which part of this finding matters most in your setting?", "这项发现对本地工作最重要的部分是什么？"),
        "Policy": ("Which institutions would need to act together on this point?", "落实这一点需要哪些机构合作？"),
        "Implementation": ("Who would carry out this activity, and how would they reach the intended audience?", "由谁开展这项活动，又该如何联系目标人群？"),
        "Monitoring": ("What records would your team need to track progress?", "团队需要记录哪些信息才能跟踪进展？"),
        "Next steps": ("Which next step could your team explore first?", "团队可以先研究哪项后续行动？")}
    options = questions.get(row["stage"], questions["Context"])
    return options[language == "zh"]


def _note(row, cfg):
    audience = cfg["audience"]
    question = _discussion(row, cfg["language"])
    if cfg["language"].lower().startswith("zh"):
        return (f"向{audience}介绍这页资料。说明证据来自《{row['deck_title']}》，"
                f"与听众讨论：{question}\n{row['evidence']}")
    return (f"For {audience}: introduce the excerpt from {row['deck_title']}. "
            f"Read the evidence in context, then ask: {question}\n{row['evidence']}")


def _evidence_title(row):
    title = row["title"].strip()
    if title and not re.fullmatch(r"(?:slide|page|diapositive)\s*\d+", title, re.I):
        return title
    fragment = row["evidence"].strip().splitlines()[0]
    first = re.split(r"(?<=[.!?。！？])\s+", fragment, maxsplit=1)[0]
    if len(first) <= 100:
        return first
    short = first[:94].rsplit(" ", 1)[0].rstrip(" ,;:，；：")
    return (short or first[:94]) + "…"


BUDGET = re.compile(r"\bbudgets?\b|预算|預算|presupuesto|bilancio", re.I)
MONEY = re.compile(r"[$€£]\s*\d|(?:USD|GBP|EUR|ZMW)\s*[\d,.]+|[\d,.]+\s*(?:million|billion|thousand)?\s*(?:USD|GBP|EUR|ZMW|dollars?|euros?|kwacha|美元|欧元|元)", re.I)


def _budget_covered(topic, rows):
    years = set(re.findall(r"(?<!\d)(?:19|20)\d{2}(?!\d)", topic))
    for row in rows:
        evidence = row["evidence"]
        if BUDGET.search(evidence) and MONEY.search(evidence) and all(year in evidence for year in years):
            return True
    return False


def _method(row, settings):
    if settings["mode"] != "hybrid":
        return settings["mode"]
    # Keep source visual context on data-heavy pages. Reflow narrative pages for the intended audience.
    structured = re.search(r"\b(chart|figure|table|graph)\b|\d\s*%|mg/kg", row["body"], re.I)
    return "compilation" if structured else "reconstruction"


class StudioService:
    def __init__(self, corpus_dir, output_dir, *, evidence_manifest=None, originals_dir=None, evidence_catalogue=None,
                 evidence=None):
        self.corpus_dir = Path(corpus_dir).resolve()
        self.output_dir = Path(output_dir).resolve()
        self.evidence = evidence
        if evidence_manifest is not None:
            self.evidence = StudioEvidence(evidence_manifest, originals_dir or self.corpus_dir / "presentations",
                                           evidence_catalogue or self.corpus_dir / "verified.csv")
        mapping = self.corpus_dir / "studio-page-map.json"
        self.page_map = json.loads(mapping.read_text(encoding="utf-8")) if mapping.is_file() else {}

        self.digests = {}
        digest_file = Path(__file__).resolve().parents[1] / "studio" / "evidence.json"
        if self.page_map and digest_file.is_file():
            cards = json.loads(digest_file.read_text(encoding="utf-8"))
            self.digests = {("studio-" + c["source_id"], c["page"]): c for c in cards}

    @staticmethod
    def new_session():
        return StudioSession()

    def _native(self,state):
        return self.evidence is not None and state.settings["mode"] in ("hybrid","compilation")

    def _cover_count(self,state):
        return int(self._native(state) and state.settings["count"] >= 2)

    def _index(self):
        if self.evidence:
            return self.evidence
        manifest = self.corpus_dir / "verified.csv"
        if not manifest.is_file():
            raise ValueError("A prepared corpus with verified.csv and presentations/ is required.")
        signature = (_stamp(manifest), tuple(sorted(_stamp(p) for p in
                                                    (self.corpus_dir / "presentations").glob("*.pptx"))))
        with _INDEX_LOCK:
            return _load_index(self.corpus_dir, signature)

    def _slides(self, state):
        result = []
        for row in state.selected:
            if self.evidence:
                ar = state.settings["language"].casefold().split("-")[0] == "ar"
                note = (f"لجمهور {state.settings['audience']}، راجع المقتطفات بلغتها الأصلية."
                        if ar else f"For {state.settings['audience']}, review the excerpts in their original context.")
                result.append({"id": row["slide_id"], "title": row["title"], "body": row["evidence"],
                               "evidence": row["evidence"], "claims": deepcopy(row["claims"]), "visual": deepcopy(row["visual"]),
                               "source": row["deck_title"], "source_id": row["deck_id"], "source_sha256": row["source_hash"],
                               "page": row["slide_number"], "local_page": row["slide_number"], "format": row["format"],
                               "digest": False, "issued": row["issued"], "url": row["source_url"], "notes": note,
                               "display_language": state.settings["language"], "source_language": row["language"],
                               "title_reference":row.get("title_reference"),"role":row.get("role","content"),
                               "reuse_eligibility":row.get("reuse_eligibility"),
                               "dependency_page_ids":row.get("dependency_page_ids",[]),
                               "output_position":len(result)+1+self._cover_count(state),"reason": row["reason"],
                               "method":"complete original slide" if self._native(state) else "verified excerpts"})
                continue
            adaptation = state.adaptations.get(row["slide_id"], {})
            original_page = self.page_map.get(row["deck_id"], {}).get(str(row["slide_number"]))
            card = self.digests.get((row["deck_id"], original_page), {})
            in_chinese = state.settings["language"] == "zh"
            title = card.get("title_zh" if in_chinese else "title", _evidence_title(row))
            body = card.get("evidence_zh" if in_chinese else "evidence", row["evidence"])
            method = "reconstruction" if card and state.settings["mode"] == "hybrid" else _method(row, state.settings)
            if method == "compilation":
                title, body = row["title"], row["evidence"]
            else:
                title, body = adaptation.get("title", title), adaptation.get("body", body)
            result.append({
                "title": title, "body": body,
                "evidence": row["evidence"], "source": row["deck_title"], "page": original_page or row["slide_number"],
                "local_page": row["slide_number"], "digest": original_page is not None,
                "url": row["source_url"], "issued": row["issued"], "method": method,
                "notes": adaptation.get("notes", _note(row, state.settings)), "id": row["slide_id"],
                "discussion": _discussion(row, state.settings["language"]), "country": card.get("country", ""),
                "display_language": state.settings["language"],
                "source_language": state.settings["language"] if card and state.settings["language"] in ("en", "zh") else row.get("language", ""), "reason": row.get("reason", "")})
        return result

    def snapshot(self, state):
        if self.evidence:
            self.evidence.check_current()
        index = self._index()
        warnings = list(state.warnings)
        language = state.settings["language"]
        actual_count=len(state.selected)+(self._cover_count(state) if state.selected else 0)
        if actual_count < state.settings["count"] and state.topic:
            if self._native(state):
                requested = state.settings["count"]
                warnings.append({
                    "zh": f"请求制作 {requested} 页，已有 {actual_count} 页可以导出为可编辑的 PowerPoint。",
                    "ar": f"يمكن تصدير {actual_count} من أصل {requested} شرائح مطلوبة بصيغة قابلة للتحرير.",
                }.get(language, f"{actual_count} of {requested} requested slides are ready for editable export."))
            else:
                warnings.append(f"{actual_count} of {state.settings['count']} requested slides have evidence.")
        if BUDGET.search(state.topic) and not _budget_covered(state.topic, state.selected):
            warnings.append("未找到可核验的预算金额。" if _is_zh(state.topic) else
                            "No evidence for the requested budget amount in the selected excerpts.")
        slides = self._slides(state)
        sources_differ = any(row["source_language"] and state.settings["language"].casefold()
                             not in re.split(r"[/,; ]+", row["source_language"].casefold()) for row in slides)
        if any(s["digest"] and s["method"] == "compilation" for s in slides):
            warnings.append("Compilation uses the local bilingual digest pages; original publisher slides are linked in the source report.")
        if sources_differ and slides:
            if self._native(state):
                warnings.append({
                    "zh": "封面使用中文。引用的原始幻灯片及图表标签保留出版时的语言。",
                    "ar": "يُعرض الغلاف بالعربية من اليمين إلى اليسار. تحتفظ الشرائح الأصلية وتسميات الرسوم بلغة الناشر.",
                }.get(language, "The cover follows the selected language. Original pages and chart labels retain the publisher’s language."))
            elif self.evidence:
                warnings.append("Verified excerpts retain their original language.")
            elif not state.adaptations:
                warnings.append("Offline mode retains the original evidence language. Select Ollama or OpenAI for translated slide prose.")
            if not self._native(state) and any(row["method"] == "compilation" for row in slides):
                warnings.append("Compiled original slides and visual labels retain the source language.")
        stats = {key:index.stats[key] for key in ("decks","slides","planningCandidates","technicallyCopyable",
                                                 "nativeEligible","intendedUse","retrievalStrategy") if key in index.stats}
        stats["failed_decks"] = len(index.stats["failures"])
        storyline = []
        if self._native(state):
            output = {s["id"]:s for s in slides}
            positions = {c["evidenceId"]:i for i,c in enumerate(state.storyline,1)}
            for candidate in state.storyline:
                slide = output.get(candidate["evidenceId"])
                public = {k:v for k,v in candidate.items() if k not in ("objectIds","dependencies")}
                public["planPosition"] = positions[candidate["evidenceId"]]
                public["outputPosition"] = slide["output_position"] if slide else None
                if slide:
                    public["reuseStatus"] = "verified for this deck"
                elif public["reuseStatus"] == "eligible for reuse":
                    public["reuseStatus"] = "requires verification of original and slide dependencies"
                storyline.append(public)
            for slide in slides:
                slide["plan_position"] = positions.get(slide["id"])
                slide["selection_type"] = "planned page" if slide["plan_position"] else "editable alternative"
        return {"reply": state.reply, "topic": state.topic, "settings": dict(state.settings), "slides": slides,
                "versions": [{k: v for k, v in version.items() if k != "signature"} for version in state.versions],
                "stats": stats, "model_used": state.model_used, "agentTrace":list(state.agent_trace), "artifactAction":dict(state.artifact_result), "warnings": list(dict.fromkeys(warnings)),
                **({"evidence_mode": True} if self.evidence else {}),
                **({"native_reuse":True, "storyline":storyline,
                    "ranking_strategy":getattr(self.evidence.index, "strategy", "lexical-and-controlled-vocabulary"),
                    "cover":({"title":state.cover_title or state.topic,"audience":state.settings["audience"],
                       "output_position":1} if self._cover_count(state) and state.selected else None)}
                    if self._native(state) else {})}

    def _research_topic(self, topic):
        research_topic = topic
        if BUDGET.search(topic):
            clauses = re.split(r"[,，;；]|\band\b|以及|并且|同时", topic, flags=re.I)
            remaining = [c.strip() for c in clauses if c.strip() and not BUDGET.search(c)]
            if remaining:
                research_topic = " ".join(remaining)
        return research_topic

    def _plan(self, state, topic, count, blocked=(), *, scope=None):
        return self.evidence.storyline(self._research_topic(topic), count, blocked,
                                       state.evidence_scope if scope is None else scope, state.settings["min_year"],
                                       audience=state.settings["audience"], purpose=state.settings["purpose"])

    def _pinned_storyline(self, state):
        if not self._native(state):
            return []
        result = []
        for row in state.selected:
            page = {"source_id":row["deck_id"], "source_sha256":row["source_hash"], "page_number":row["slide_number"],
                    "page_id":row["slide_id"], "title":row["title"]}
            result.append({**self.evidence.page_citation(page), "role":row.get("role","content"),
                           "selectionReason":"Explicitly selected original page.", "objectIds":row["preferred"],
                           "dependencies":row.get("dependency_page_ids",[])})
        return result

    def _search(self, state, topic, count, blocked=(), *, scope=None, storyline=None, alternatives=True):
        research_topic = self._research_topic(topic)
        if self.evidence:
            picks = self.evidence.search(research_topic, count, blocked,
                                         state.evidence_scope if scope is None else scope, state.settings["min_year"],
                                         native=self._native(state),audience=state.settings["audience"],
                                         purpose=state.settings["purpose"],storyline=storyline,alternatives=alternatives)
            if BUDGET.search(topic) and research_topic == topic:
                picks = [r for r in picks if _budget_covered(topic, [r])]
            return picks
        pool = self._index().search(research_topic, min(120, count * 3 + len(blocked) + 10),
                                    min_year=state.settings["min_year"])
        candidates = [r for r in pool if r["slide_id"] not in blocked]
        if BUDGET.search(topic) and research_topic == topic:
            candidates = [r for r in candidates if _budget_covered(topic, [r])]
        if state.settings["model"] == "offline":
            language = state.settings["language"].casefold()
            candidates.sort(key=lambda r: language not in re.split(r"[/,; ]+", r.get("language", "").casefold()))
        selected = []
        for row in candidates[:count]:
            local_number = str(row["slide_number"])
            original = self.page_map.get(row["deck_id"], {}).get(local_number)
            digest = self.digests.get((row["deck_id"], original))
            if digest:
                # The canonical editorial statement is embedded verbatim in the local digest slide.
                row = dict(row, evidence=digest["evidence"], evidence_field="body", title=digest["title"])
            selected.append(row)
        return order_story(selected)

    def _replace_native_page(self, state, edit):
        planned = edit.planned or bool(state.storyline and not state.selected)
        sequence = state.storyline if planned else state.selected
        pos = edit.position - 1 - (0 if planned else self._cover_count(state))
        event = {"origin":"deterministic", "tool":"ReplaceSourceSlide",
                 "inputs":{"requestedPosition":edit.position, "positionType":"plan" if planned else "output"},
                 "result":{"changed":False}}
        state.agent_trace = [event]
        def decline(code, en, zh, ar):
            event["result"]["issue"] = code
            return {"en":en,"zh":zh,"ar":ar}[edit.language], False
        if not 0 <= pos < len(sequence):
            return decline("invalid_source_position", "Choose a source-slide position in the current draft.",
                           "请选择当前提纲中的资料页页码。", "اختر موضع شريحة مصدر في المسودة الحالية.")
        target = sequence[pos]
        old_id = target["evidenceId" if planned else "slide_id"]
        old_source = target["sourceId" if planned else "deck_id"]
        old_plan = next((i for i,p in enumerate(state.storyline) if p["evidenceId"] == old_id), None)
        old_output = next((i for i,p in enumerate(state.selected) if p["slide_id"] == old_id), None)
        event["result"]["previousId"] = old_id
        if old_output is not None:
            event["result"]["outputPosition"] = 1 + self._cover_count(state) + old_output
        if (any(old_id in p.get("dependencies", ()) for p in state.storyline)
                or any(old_id in p.get("dependency_page_ids", ()) for p in state.selected)):
            return decline("required_by_existing_slide", "Another retained slide requires this original for context.",
                           "保留的另一页需要此原始页作为上下文。", "تعتمد شريحة أخرى محفوظة على هذه الصفحة للسياق.")
        query = edit.query or target["pageTitle" if planned else "title"]
        named = self.evidence.edition_scope(query)
        scope = {old_source} if edit.same_edition else named or state.evidence_scope
        blocked = (state.excluded | self.evidence.blocked_native | {p["slide_id"] for p in state.selected}
                   | {p["evidenceId"] for p in state.storyline})
        # Verify candidates against the requested topic and pinned source bytes before changing either sequence.
        proposals = [] if edit.same_edition and named and old_source not in named else self._plan(state, query, 8, blocked, scope=scope)
        preceding = {p["slide_id"] for p in state.selected[:old_output]} if old_output is not None else {
            p["evidenceId"] for p in state.storyline[:old_plan]}
        proposals = self.evidence.replacement_candidates(query, proposals, preceding)
        picks = self._search(state, query, 1, blocked, scope=scope, storyline=proposals, alternatives=False) if proposals else []
        if not picks:
            return decline("no_verified_alternative", "No distinct editable original matched this replacement. The draft was retained.",
                           "未找到符合要求的其他可编辑原始页，已保留当前提纲。",
                           "لم يُعثر على صفحة أصلية بديلة مؤهلة تطابق الطلب. تم الاحتفاظ بالمسودة.")
        replacement = picks[0]
        citation = next(p for p in proposals if p["evidenceId"] == replacement["slide_id"])
        if old_output is not None:
            state.selected[old_output] = replacement
        if old_plan is not None:
            state.storyline[old_plan] = citation
        state.excluded.add(old_id)
        if named and replacement["deck_id"] not in state.evidence_scope:
            state.evidence_scope = {p["deck_id"] for p in state.selected} | {p["sourceId"] for p in state.storyline}
        event["result"].update(changed=True, replacementId=replacement["slide_id"])
        n = edit.position
        return {"en":f"Replaced {'planned page' if planned else 'slide'} {n}.", "zh":f"已替换第 {n} 页。",
                "ar":f"تم استبدال الشريحة {n}."}[edit.language], True

    def _edit_plan(self, state, action, pos, dst, match, zh):
        candidate = state.storyline[pos]
        if action == "why":
            return (f"{candidate['sourceTitle']} · {candidate['page']}\n{candidate['selectionReason']}\n"
                    f"{candidate['reuseStatus']}", False)
        if action == "move":
            state.storyline.insert(dst, state.storyline.pop(pos))
        else:
            excluded = state.excluded | {c["evidenceId"] for c in state.storyline}
            new = []
            if action == "replace":
                query = match[2].strip()
                if not conversation.Features.of(query).places:
                    places = conversation.Features.of(state.topic).places
                    query = " ".join([*(conversation.COUNTRIES[c].split("|")[0] for c in sorted(places)), query])
                scope = self.evidence.edition_scope(query) or state.evidence_scope
                new = self._plan(state, query, 1, excluded, scope=scope)
                if not new:
                    return ("未找到与要求相符的原始页。" if zh else "No original page matched the requested replacement.", False)
                state.storyline[pos] = new[0]
                if scope != state.evidence_scope:
                    state.evidence_scope = {c["sourceId"] for c in state.storyline}
            else:
                state.storyline.pop(pos)
                state.settings["count"] = max(1, state.settings["count"] - 1)
            state.excluded.add(candidate["evidenceId"])
            state.selected = [r for r in state.selected if r["slide_id"] != candidate["evidenceId"]]
            if new and new[0]["evidenceId"] not in {r["slide_id"] for r in state.selected}:
                picked = self._search(state, query, 1, excluded, scope=scope, storyline=new, alternatives=False)
                if picked:
                    state.selected.insert(min(pos, len(state.selected)), picked[0])
            state.selected = state.selected[:state.settings["count"] - self._cover_count(state)]
        # Preserve the order of editable alternatives while applying the planned order to primary pages.
        order = {c["evidenceId"]:i for i,c in enumerate(state.storyline)}
        indices = [i for i,r in enumerate(state.selected) if r["slide_id"] in order]
        rows = sorted((state.selected[i] for i in indices), key=lambda r:order[r["slide_id"]])
        for i,row in zip(indices, rows):
            state.selected[i] = row
        return ("已更新提纲。" if zh else "Updated the planned source pages.", True)

    def _edit(self, state, text, zh):
        if self._native(state):
            from .native_replacement import PointReplacement, parse_replacement
            point = parse_replacement(text)
            if point:
                return self._replace_native_page(state, point)
        length = conversation._LENGTH_CHANGE.fullmatch(text) or conversation._COUNT.fullmatch(text)
        if length:
            count = conversation._number(length[1])
            state.settings = _settings(state.settings, {"count": count})
            content_count=count-self._cover_count(state)
            if self._native(state):
                keep_plan = state.storyline[:content_count]
                if content_count > len(keep_plan):
                    blocked = state.excluded | {c["evidenceId"] for c in keep_plan}
                    keep_plan.extend(self._plan(state, state.topic, content_count-len(keep_plan), blocked))
                state.storyline = keep_plan
            keep = state.selected[:content_count]
            if content_count > len(keep):
                blocked = state.excluded | {r["slide_id"] for r in keep}
                keep.extend(self._search(state, state.topic, content_count - len(keep), blocked, storyline=state.storyline))
            state.selected = keep
            return (f"目标已调整为 {count} 页。" if zh else f"Changed the target to {count} slides."), True

        plan_edit = bool(state.storyline and (not state.selected or re.search(r"\bplanned page\b|提纲第", text, re.I)))
        if plan_edit:
            text = re.sub(r"\bplanned page\b", "page", text, flags=re.I).replace("提纲第","第")
        for action, pattern in (("why", conversation._EXPLAIN), ("move", conversation._MOVE),
                                ("delete", conversation._DELETE), ("replace", conversation._REPLACE),
                                ("replace", conversation._ARABIC_REPLACE)):
            match = pattern.fullmatch(text)
            if not match:
                continue
            if action == "replace" and self._native(state):
                language = "ar" if pattern is conversation._ARABIC_REPLACE else "zh" if zh else "en"
                return self._replace_native_page(state, PointReplacement(conversation._number(match[1]),
                                                 plan_edit, match[2].strip(), False, language))
            offset = 1 if plan_edit else 1 + self._cover_count(state)
            pos = conversation._number(match[1]) - offset
            dst = conversation._number(match[2]) - offset if action == "move" else pos
            ordered = state.storyline if plan_edit else state.selected
            if min(pos, dst) < 0 or max(pos, dst) >= len(ordered):
                return ("请输入当前提纲中的页码。" if zh else "Use a slide number from the current outline."), False
            if plan_edit:
                return self._edit_plan(state, action, pos, dst, match, zh)
            row = state.selected[pos]
            output_number=conversation._number(match[1])
            if action == "why":
                slide = self._slides(state)[pos]
                return (f"{slide['source']} · {slide['page']}\n{slide['evidence']}\n{row['reason']}", False)
            if action == "move":
                state.selected.insert(dst, state.selected.pop(pos))
                if state.storyline:
                    order = {r["slide_id"]:i for i,r in enumerate(state.selected)}
                    indices = [i for i,c in enumerate(state.storyline) if c["evidenceId"] in order]
                    candidates = sorted((state.storyline[i] for i in indices), key=lambda c:order[c["evidenceId"]])
                    for i,c in zip(indices,candidates):
                        state.storyline[i] = c
                destination=conversation._number(match[2])
                return (f"已将第 {output_number} 页移至第 {destination} 页。" if zh else f"Moved slide {output_number} to {destination}."), False
            if action == "delete":
                state.excluded.add(state.selected.pop(pos)["slide_id"])
                state.storyline = [c for c in state.storyline if c["evidenceId"] != row["slide_id"]]
                state.settings["count"] = max(1, max(len(state.storyline), len(state.selected))+self._cover_count(state))
                return (f"已移除第 {output_number} 页。" if zh else f"Removed slide {output_number}."), False
            query = match[2].strip()
            if not conversation.Features.of(query).places:
                places = conversation.Features.of(state.topic).places
                query = " ".join([*(conversation.COUNTRIES[c].split("|")[0] for c in sorted(places)), query])
            replacement_scope = self.evidence.edition_scope(query) if self.evidence else None
            blocked = state.excluded | {r["slide_id"] for r in state.selected}
            plan = self._plan(state, query, 1, blocked, scope=replacement_scope or None) if self._native(state) else None
            picks = self._search(state, query, 1, blocked, scope=replacement_scope or None, storyline=plan)
            if not picks:
                if pattern is conversation._ARABIC_REPLACE:
                    return "لم أجد شريحة مصدر مؤهلة تطابق طلب الاستبدال.", False
                return ("未找到可替换的证据。" if zh else "No eligible source slide matched that replacement."), False
            state.excluded.add(row["slide_id"])
            state.selected[pos] = picks[0]
            old_plan_position = next((i for i,c in enumerate(state.storyline) if c["evidenceId"] == row["slide_id"]),None)
            if plan and old_plan_position is not None and plan[0]["evidenceId"] not in {c["evidenceId"] for c in state.storyline}:
                state.storyline[old_plan_position] = plan[0]
            if replacement_scope:
                state.evidence_scope = {r["deck_id"] for r in state.selected}
            if pattern is conversation._ARABIC_REPLACE:
                return f"تم استبدال الشريحة {output_number}.", True
            return (f"已替换第 {output_number} 页。" if zh else f"Replaced slide {output_number}."), True
        return None

    def _adapt(self, state, reserve, feedback="", all_pages=True):
        if self._native(state) or state.settings["model"] == "offline":
            state.adaptations = {}
            return
        pending = [r for r in state.selected if all_pages or r["slide_id"] not in state.adaptations]
        if pending:
            state.adaptations.update(studio_model.adapt_pages(pending, state.topic, state.settings, feedback, reserve))
            state.model_used = True

    def _new_outline(self, state, topic, reserve, zh):
        state.cover_title = ""
        if not 1 <= len(topic) <= 500:
            raise ValueError("Please enter a topic of 1–500 characters.")
        state.topic = topic
        if self.evidence:
            state.evidence_scope = self.evidence.edition_scope(topic)
        count = state.settings["count"]-self._cover_count(state)
        state.pinned = False
        state.storyline = self._plan(state, topic, count) if self._native(state) else []
        state.selected = self._search(state, topic, count, storyline=state.storyline)
        state.adaptations = {}
        state.excluded = set()
        self._adapt(state, reserve)
        n = len(state.selected)
        if state.storyline:
            if not n:
                return (f"提纲找到 {len(state.storyline)} 个原始页。请查看每页的使用条件，当前没有可导出的页面。" if zh else
                        f"Planned {len(state.storyline)} original pages. Review their reuse status below. No page is ready for editable export.")
            return (f"提纲列出 {len(state.storyline)} 个原始页。可编辑演示稿含 {n} 个经核实可用的原始页。" if zh else
                    f"Planned {len(state.storyline)} original pages. The editable deck includes {n} verified source pages.")
        if not n:
            return ("未检索到可核验的证据。可以放宽年份或更换主题。" if zh else
                    "No verified slide matched. Broaden the topic or the publication-year filter.")
        return (f"选出 {n} 页资料。可以逐页核对来源、调整页序，然后确认导出。" if zh else
                f"Found {n} evidence-backed slides. Review the sources, revise the order, or generate the deck.")

    def _generate(self, state, template_path, zh):
        if not state.selected:
            if state.storyline:
                return ("提纲中的页面尚未通过整页复用核验。" if zh else
                        "The planned pages require clearance or original-file verification before editable export.")
            return "请先准备有来源的大纲。" if zh else "Prepare an outline with at least one source slide first."
        slides = self._slides(state)
        from .presentation_tools import presentation_signature
        signature = presentation_signature(state,slides,template_path)
        if not state.versions or state.versions[-1]["signature"] != signature:
            if len(state.versions) >= 16:
                raise ValueError("Download your existing versions and start another brief to generate more.")
            warnings = list(self.snapshot(state)["warnings"])
            version = publish(self.evidence.root if self.evidence else self.corpus_dir, self.output_dir, state.cover_title or state.topic,
                              state.selected, slides, state.settings, template_path, warnings, signature,
                              bool(state.adaptations), evidence=self.evidence)
            state.versions.append(version)
            state.warnings = warnings
        return (f"第 {len(state.versions)} 版已就绪，可下载 PPT、逐页来源和质量检查报告。" if zh else
                f"Version {len(state.versions)} is ready. Download the PowerPoint, source report and QA report.")

    def preview_native(self,state):
        if not self._native(state) or not state.selected:
            raise ValueError("No native original-slide plan is available.")
        folder=self.output_dir/"preview"
        folder.mkdir(exist_ok=True,parents=True)
        with tempfile.TemporaryDirectory(dir=folder) as temp:
            work=Path(temp)
            output=work/"full-preview.pptx"
            build_native(self.evidence,state.selected,self._slides(state),state.cover_title or state.topic,state.settings,work,output)
            output.replace(folder/"brief.pptx")
        return folder/"brief.pptx"

    def _reason(self, state, message, agent_call, template_path, *, new=False):
        from .native_agent import NativePlanner
        if hasattr(agent_call,"check_request"):
            agent_call.check_request()
        if new:
            state.cover_title = ""
            state.topic=message[:500]
            state.evidence_scope=self.evidence.edition_scope(state.topic)
            state.storyline, state.selected, state.excluded, state.adaptations = [], [], set(), {}
            state.pinned=False
        planner=NativePlanner(self,state,message,template_path)
        prior_warning_count = len(state.warnings)
        plan,gap=planner.run(agent_call)
        if any(page["evidenceId"] in self.evidence.plan_exclusions for page in plan):
            raise ValueError("A proposed original slide is unavailable for public reuse.")
        state.cover_title=planner.title
        state.agent_trace=planner.trace
        state.model_used=bool(planner.trace)
        state.storyline=plan
        state.selected=self._search(state,state.topic,len(plan),state.excluded,storyline=plan,
                                    alternatives=False) if plan else []
        if planner.artifact and state.selected:
            from .presentation_tools import execute_presentation_tool
            if planner.design:
                state.settings["template"] = planner.design
            state.artifact_result = execute_presentation_tool(
                self,state,planner.artifact,{},authorized_action=planner.artifact,
                template_path=template_path,zh=state.settings["language"]=="zh",unpublished=True)
        lang=state.settings["language"]
        if (gap or len(state.selected) < planner.remaining) and len(state.warnings) == prior_warning_count:
            warning = {
                "en": "The retrieved sources cover only part of the requested brief.",
                "zh": "检索到的来源仅涵盖本次简报的部分要求。",
                "ar": "تغطي المصادر المسترجعة جزءًا فقط من متطلبات العرض.",
            }.get(lang, "The retrieved sources cover only part of the requested brief.")
            if warning not in state.warnings:
                state.warnings.append(warning)
        if lang=="zh":
            return f"提纲包含 {len(plan)} 个带来源的原始页，已验证 {len(state.selected)} 个可编辑页。"
        if lang=="ar":
            return f"يتضمن المخطط {len(plan)} صفحات مصدرية، وتم التحقق من {len(state.selected)} صفحات قابلة للتحرير."
        return f"Planned {len(plan)} source pages. Verified {len(state.selected)} editable pages."

    def turn(self, state, message, settings=None, *, action="chat", reserve_model=None, template_path=None, selection=None,
             agent_call=None):
        if action not in ("chat", "generate") or not isinstance(message, str) or len(message) > 1600:
            raise ValueError("Use a shorter message or a supported action.")
        candidate = deepcopy(state)
        candidate.artifact_result = {}
        candidate.agent_trace = []
        candidate.settings = _settings(state.settings, settings)
        if self.evidence and self.evidence.public_session and not self._native(candidate):
            raise ValueError("Public presentations use approved original slides.")
        reasoning = self._native(candidate) and candidate.settings["model"] == "openai"
        if self.evidence and candidate.settings["model"] != "offline" and not (reasoning and agent_call is not None):
            raise ValueError("Verified original-page plans require offline mode or an authorized native agent session.")
        if selection is not None:
            if not self.evidence or action != "chat":
                raise ValueError("Pinned page selection requires an original-page outline.")
            topic = message.strip() or state.topic or "Selected original pages"
            same_format=self._native(state)==self._native(candidate)
            candidate.selected = self.evidence.selection(selection, topic, min_year=candidate.settings["min_year"],
                                                         reviewed=state.selected if same_format else (),native=self._native(candidate))
            candidate.evidence_scope = {r["deck_id"] for r in candidate.selected}
            candidate.pinned = True
            candidate.storyline = self._pinned_storyline(candidate)
            candidate.excluded, candidate.adaptations, candidate.warnings = set(), {}, []
            candidate.cover_title = ""
            candidate.topic, candidate.model_used = topic, False
            count=len(candidate.selected)
            if self._native(candidate) and (count>1 or candidate.settings["count"]>1):
                count+=1
            candidate.settings=_settings(candidate.settings,{"count":count})
            candidate.reply = f"Selected {len(candidate.selected)} original pages in the specified order."
            result = self.snapshot(candidate)
            state.__dict__.update(candidate.__dict__)
            return result
        candidate.model_used = False
        candidate.warnings = []
        text = normalize("NFKC", message).strip().rstrip("。！!？?").strip()
        if self._native(candidate) and state.topic and action=="chat":
            from .presentation_tools import parse_template_request, execute_presentation_tool
            design=parse_template_request(text)
            if design:
                candidate.settings["template"]=design
                result=execute_presentation_tool(self,candidate,"ApplyTemplate",{},authorized_action="ApplyTemplate",
                                                 template_path=template_path,zh=candidate.settings["language"]=="zh")
                candidate.reply=result["reply"]
                state.__dict__.update(candidate.__dict__)
                return self.snapshot(candidate)
        discovery = re.fullmatch(
            r"(?:(?:find|look up|search for|search) (?:original |source )?slides? (?:about|on|for)\s+"
            r"|(?:查找|搜索)(?:原始)?幻灯片[：:\s]*|ابحث عن شرائح (?:حول|عن)\s+)(.+)", text, re.I)
        if self.evidence and action == "chat" and discovery:
            citations = self.evidence.discover(discovery[1].strip(), candidate.settings["min_year"])
            result = self.snapshot(state)
            result["citations"] = citations
            result["reply"] = "\n".join(f"{r['sourceTitle']} · {r['page']} · {r['pageTitle']} ({r['reuseStatus']})"
                                         for r in citations) or "No indexed slide matched this search."
            return result
        zh = _is_zh(text) or (not text and candidate.settings["language"] == "zh")
        changed = {k for k, val in candidate.settings.items() if state.settings[k] != val}
        # A form change takes effect on export as well as on chat.
        changing_topic = action == "chat" and conversation._TOPIC_CHANGE.fullmatch(text)
        if state.selected and self._native(state)!=self._native(candidate) and not changing_topic:
            refs=[{"source_id":r["deck_id"],"source_sha256":r["source_hash"],"page_number":r["slide_number"]}
                  for r in state.selected]
            candidate.selected=self.evidence.selection(refs,candidate.topic,min_year=candidate.settings["min_year"],
                                                       native=self._native(candidate))
            candidate.storyline = self._pinned_storyline(candidate)
            if "count" not in changed:
                total=len(refs)+int(self._native(candidate) and (len(refs)>1 or state.settings["count"]>=2))
                candidate.settings=_settings(candidate.settings,{"count":total})
        if state.topic and not changing_topic and changed & {"min_year", "count", "audience", "purpose"}:
            if "min_year" in changed and candidate.pinned:
                refs = [{"source_id":r["deck_id"], "source_sha256":r["source_hash"], "page_number":r["slide_number"]}
                        for r in candidate.selected]
                if refs:
                    self.evidence.selection(refs,candidate.topic,min_year=candidate.settings["min_year"],
                                            reviewed=candidate.selected,native=self._native(candidate))
            if not candidate.pinned and ("min_year" in changed or self._native(candidate) and changed & {"audience","purpose"}):
                count = candidate.settings["count"] - self._cover_count(candidate)
                candidate.storyline = self._plan(candidate,candidate.topic,count,candidate.excluded) if self._native(candidate) else []
                candidate.selected = self._search(candidate,candidate.topic,count,candidate.excluded,storyline=candidate.storyline)
            elif "count" in changed:
                self._edit(candidate, f"change length to {candidate.settings['count']} slides", zh)
        if state.topic and not changing_topic:
            if changed & {"model", "language", "audience"}:
                self._adapt(candidate, reserve_model)
            elif changed & {"min_year", "count"}:
                self._adapt(candidate, reserve_model, all_pages=False)

        if action == "generate" or conversation._CONFIRM.fullmatch(text):
            if self._native(candidate):
                from .presentation_tools import execute_presentation_tool
                reply=execute_presentation_tool(self,candidate,"GeneratePresentation",{},authorized_action="GeneratePresentation",
                                                template_path=template_path,zh=zh)["reply"]
            else:
                reply = self._generate(candidate, template_path, zh)
        elif not text:
            reply = "设置已更新。" if zh else "Brief settings updated."
        elif not state.topic:
            topic, count = conversation._request(text)
            if count:
                candidate.settings = _settings(candidate.settings, {"count": count})
            reply = (self._reason(candidate,topic,agent_call,template_path,new=True) if reasoning else
                     self._new_outline(candidate, topic, reserve_model, zh)) if topic else (
                "你希望介绍什么主题？" if zh else "What topic should the slides cover?")
        elif conversation._TOPIC_CHANGE.fullmatch(text):
            topic = conversation._TOPIC_CHANGE.fullmatch(text)[1].strip()
            reply = (self._reason(candidate,topic,agent_call,template_path,new=True) if reasoning else
                     self._new_outline(candidate, topic, reserve_model, zh))
        elif conversation._OVERVIEW.fullmatch(text):
            if candidate.storyline:
                titles = [f"{c['pageTitle']} · {c['sourceTitle']} · {c['page']}" for c in candidate.storyline]
            else:
                titles=[s["title"] for s in self._slides(candidate)]
            if titles and not candidate.storyline and self._cover_count(candidate):
                titles.insert(0,candidate.topic)
            reply = "\n".join(f"{i}. {title}" for i,title in enumerate(titles,1))
            reply = reply or ("当前提纲为空。" if zh else "The outline is empty.")
        else:
            edit = self._edit(candidate, text, zh)
            if edit:
                reply, new_pages = edit
                if new_pages:
                    self._adapt(candidate, reserve_model, all_pages=False)
            elif text.lower() in ("apply settings", "update settings", "应用设置"):
                reply = "设置已更新。" if zh else "Brief settings updated."
            elif reasoning:
                reply = self._reason(candidate,text,agent_call,template_path)
            elif candidate.settings["model"] in ("ollama", "openai"):
                intent, value = studio_model.interpret(text, state.topic, candidate.selected, reserve_model, candidate.settings["model"])
                candidate.model_used = True
                if intent == "topic":
                    reply = self._new_outline(candidate, value, reserve_model, zh)
                elif intent == "rewrite":
                    self._adapt(candidate, reserve_model, value)
                    reply = "已按要求更新文稿。" if zh else "Revised the slide prose and presenter notes."
                elif intent == "edit":
                    edit = self._edit(candidate, value, zh)
                    reply = edit[0] if edit else ("请指明页码。" if zh else "Please specify a slide number.")
                    if edit and edit[1]:
                        self._adapt(candidate, reserve_model, all_pages=False)
                else:
                    reply = value
            elif conversation._COUNT.search(text) or re.match(r"^(?:create|prepare|build|new brief|制作|准备|做一份)", text, re.I):
                topic, count = conversation._request(text)
                if count:
                    candidate.settings = _settings(candidate.settings, {"count": count})
                reply = self._new_outline(candidate, topic, reserve_model, zh)
            else:
                reply = ("可输入“为什么选第2页”“把第2页移到第1页”“删除第2页”或“主题改为……”。"
                         if zh else "Try “explain slide 2”, “move slide 2 to slide 1”, “remove slide 2” or “topic: …”.")
        candidate.reply = reply
        result = self.snapshot(candidate)
        state.__dict__.update(candidate.__dict__)
        return result
