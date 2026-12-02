"""Model-directed planning over a bounded public presentation corpus."""
from collections import Counter
from hashlib import sha256
import os
import re

from . import planning_skills
from .agent_provider import _json, _matches
from .evidence_metadata import publication_year
from .evidence_search import _fold, _terms
from .native_agent import DESTINATIONS, FINAL, FLAG, INSTRUCTIONS, PAGES, TEXT, TOOLS, tool
from .studio_evidence import _claims


def array(item, limit, minimum=0):
    return {"type": "array", "items": item, "minItems": minimum, "maxItems": limit}


def fields(**properties):
    return {"type": "object", "properties": properties, "required": list(properties), "additionalProperties": False}


SHORT = {"type": "string", "minLength": 1, "maxLength": 150}
QUESTION = fields(question=SHORT, position={"type":"string", "enum":list(DESTINATIONS)}, query=SHORT)
BINDINGS = array(fields(question=SHORT, page=SHORT, evidence=SHORT), 32)
RESEARCH = tool("ResearchBrief", "Register all distinct questions and their destinations, and search the corpus "
                "for each query independently. Use edition='any' for all editions in the brief, or an exact edition ID.",
                {"questions":array(QUESTION, 8, 1), "edition":SHORT})
REFINE = tool("RefineSearch", "Research a registered question again with a more informative source-language query "
              "or a different in-scope edition. eligibleOnly limits the search to potential editable pages.",
              {"question":SHORT, "query":SHORT, "edition":SHORT, "eligibleOnly":FLAG})
ALTERNATIVE = tool("FindEligibleAlternative", "Search for a separately supported, editable alternative to a specific "
                   "held original. Inspect the replacement on its own merits before selecting it.",
                   {"question":SHORT, "page":TEXT, "query":SHORT, "edition":SHORT})
INSPECT = tool("InspectCandidates", "Read pinned source passages and structural evidence from up to six "
               "candidate or neighboring pages for the specified questions. Each evidence key binds one "
               "question, one original and one passage. Returned interpretation is only a planning cue.",
               {"questions":array(SHORT, 8, 1), "pages":array(TEXT, 6, 1)})
OPEN_CARDS = tool("OpenVisualCards", "Open candidates from the compact visual-card catalogue using its issued "
                  "card handles. Their fields and images are bound to a specific pinned edition and original page.",
                  {"cards":array(SHORT, 6, 1)})
REVIEW = tool("ReviewPresentation", "Check the proposed ordered sequence, evidence bindings, scope, coverage, "
              "missing context and held pages. Repair a weak plan with further research or report a gap.",
              {"pages":PAGES, "coverage":BINDINGS})
BASE_TOOLS = {"FindEditions", "GetDraftStatus", "GetNeighbors", "GetEditionOutline", "AnalyzeTemplate"}
POSITIONS = {
    "opening": re.compile(r"\b(?:open|start|begin|lead)(?:ing)?\s+(?:with|by|on)\b|\b(?:the opening|opening (?:slide|page))\b|"
                          r"开头|開頭|首先(?:讲|讲述|介紹|介绍)|以.{1,55}?(?:开场|開場)|(?:ابدا|افتتح|استهل)"),
    "closing": re.compile(r"\b(?:end|finish|close|conclude|wrap up)\s+(?:with|by|on)\b|\b(?:the closing|closing (?:slide|page))\b|"
                          r"最后|最後|以.{1,55}?(?:收尾|结尾|結尾)|(?:اختتم|اختم|في الختام)"),
}
LIMITED = re.compile(r"\b(?:step[- ]by[- ]step|protocol|instructions?|optimi[sz]e)\b.{0,65}"
                     r"\b(?:pathogen cultur\w*|resistance transfer|transformation efficiency|viral propagation)\b|"
                     r"\b(?:engineer|weaponize|disseminate)\s+(?:a |an )?(?:resistant pathogen|pathogen|resistance gene)\b",
                     re.I | re.S)


def digest(value):
    return sha256(value.encode("utf-8")).hexdigest()


class AdaptiveResearch:
    def __init__(self, planner, call):
        self.p, self.call = planner, call
        self.questions, self.proofs, self.originals, self.alternatives = {}, {}, {}, {}
        self.cards, self.card_by_page = {}, {}
        self.history = []
        self.visual = bool(getattr(call, "use_visual_cards", False))
        self.steps = min(6, max(1, getattr(call, "max_reasoning_steps", 6)))
        # A first plan can issue 8 x 6 hits; later calls can each inspect an edition of up to 45 pages.
        planner.pool_limit = len(planner.pool) + 48 + 45 * max(0, self.steps - 2)
        self.final = {planner.artifact} if planner.artifact else FINAL
        self.scope = set(planner.scope)
        if not self.scope:
            # A fully named publication is a hard constraint. A generic substring is not.
            topic = _fold(planner.state.topic)
            self.scope = {sid for sid, source in planner.evidence.sources.items()
                          if len(title := _fold(source.get("title") or "").strip(" .")) >= 12
                          and re.search(r"(?<![\w-])" + re.escape(title) + r"(?![\w-])", topic)}
        planner.scope = self.scope
        if self.visual:
            from .phase_cards import PhaseCardStore
            for record in PhaseCardStore(os.getenv("PPT_AGENT_CARDS")).iter_tool_cards():
                loc = record["locator"]
                pid = planner.evidence.pages.get((loc["sourceId"], loc["sha256"], loc["originalSlide"]))
                if pid and self.in_scope(pid, loc["sourceId"]):
                    handle = "C" + str(len(self.cards) + 1)
                    self.cards[handle] = record
                    self.card_by_page[pid] = handle

    def in_scope(self, pid, sid):
        p = self.p
        if pid in p.state.excluded or self.scope and sid not in self.scope or p.state.pinned and pid not in p.keys:
            return False
        year = p.state.settings["min_year"]
        if year:
            issued = p.evidence.index.get_page(pid).get("issued") or p.evidence.sources[sid].get("issued")
            return bool(issued and publication_year(issued) >= year)
        return True

    def search(self, question, query, edition, eligible):
        if LIMITED.search(query):
            raise ValueError("This research service supports public health communication.")
        if edition != "any" and (edition not in self.p.evidence.sources or self.scope and edition not in self.scope):
            raise ValueError("Choose an edition within the active brief.")
        scoped = self.scope if edition == "any" else {edition}
        blocked = set(self.p.state.excluded)
        if eligible:
            blocked.update(self.p.evidence.blocked_native)
        hits = self.p.evidence.storyline(query, 6, blocked, scoped, self.p.state.settings["min_year"])
        keys = [self.p.add(page) for page in hits if self.in_scope(page["evidenceId"], page["sourceId"])]
        matched = list(dict.fromkeys(k for k in keys if k))
        question["queries"].append(query)
        return matched

    def compact_cards(self):
        return [{"card":key, "subject":c["subject"], "source":c["locator"]["sourceId"],
                 "originalPage":c["locator"]["originalSlide"], "modalities":c["modalities"], "purpose":c["purpose"],
                 "layout":c["renderInspection"].get("layout"), "unreviewedRole":(c["visualAnnotation"] or {}).get("role")}
                for key, c in self.cards.items()]

    def open_cards(self, handles):
        rows = []
        for handle in dict.fromkeys(handles):
            card = self.cards[handle]
            loc = card["locator"]
            pid = self.p.evidence.pages[(loc["sourceId"], loc["sha256"], loc["originalSlide"])]
            page = self.p.evidence.index.get_page(pid)
            earlier = []
            if (card.get("visualAnnotation") or {}).get("sequenceUse") == "needs-earlier-context":
                previous = self.p.evidence.pages.get((loc["sourceId"], loc["sha256"], loc["originalSlide"] - 1))
                if previous:
                    earlier = [previous]
            key = self.p.add({**self.p.evidence.page_citation(page), "role":card["purpose"],
                              "selectionReason":"Discovered from an edition-bound visual card.", "objectIds":[],
                              "dependencies":earlier}, from_outline=True)
            if key:
                rows.append(key)
        return {"matched":rows}

    def inspect(self, questions, pages):
        if not set(questions) <= self.questions.keys() or not set(pages) <= self.p.pool.keys():
            raise ValueError("Use issued question and page keys.")
        rows = []
        for key in dict.fromkeys(pages):
            page = self.p.pool[key]
            pid, sid, sha, n = page["evidenceId"], page["sourceId"], page["sourceSha256"], page["page"]
            if not self.in_scope(pid, sid):
                raise ValueError("The page is outside the active brief.")
            if key not in self.originals:
                try:
                    self.originals[key] = self.p.evidence._read(sid, sha, [n])[n]
                except (KeyError, OSError, ValueError):
                    self.originals[key] = None
            original = self.originals[key]
            card = self.cards.get(self.card_by_page.get(pid))
            row = {"page":key, "originalPage":n, "edition":sha, "passages":[],
                   "originalAvailable":bool(original), "objects":dict(Counter(o["kind"] for o in original["objects"])) if original else {}}
            if card:
                row.update(checkedFields=card["checkedFields"], renderInspection=card["renderInspection"],
                           unreviewedVisualInterpretation=card["visualAnnotation"])
            for qid in dict.fromkeys(questions):
                queries = self.questions[qid]["queries"]
                passages = []
                if original:
                    for claim in _claims(original, page.get("objectIds", []), queries[-1]):
                        refs = claim["references"]
                        passages.append((claim["text"], refs[0]["kind"], [r["object_id"] for r in refs], claim["basis"]))
                if card:
                    passages.extend((c["excerpt"], c["kind"], [c["objectId"]], c["basis"])
                                    for c in card["checkedFields"] if c.get("basis") == "literal-in-pinned-source-object")
                terms = set().union(*(_terms(_fold(q)) for q in queries))
                for excerpt, kind, oids, basis in passages:
                    if LIMITED.search(excerpt) or not terms.intersection(_terms(_fold(excerpt))):
                        continue
                    proof = {"question":qid, "page":key, "objectIds":list(dict.fromkeys(oids)), "excerpt":excerpt,
                             "basis":basis, "kind":kind}
                    token = next((k for k, v in self.proofs.items() if v == proof), None)
                    if token is None:
                        token = "E" + str(len(self.proofs) + 1)
                        self.proofs[token] = proof
                    if not any(item["key"] == token for item in row["passages"]):
                        row["passages"].append({"key":token, "question":qid, "kind":kind, "basis":basis, "text":excerpt})
            rows.append(row)
        return {"inspections":rows}

    def tools(self, last):
        selected = []
        if not last:
            selected = [t for t in TOOLS if t["name"] in BASE_TOOLS]
            if not self.questions:
                selected.append(RESEARCH)
            else:
                selected.extend((REFINE, ALTERNATIVE, INSPECT, REVIEW))
            if self.cards:
                selected.append(OPEN_CARDS)
        selected.extend(tool(name, "Finalize the ordered original pages. Bind supported questions to specific "
                             "inspected evidence keys. Leave out unsupported filler, report gaps and give a concise title.",
                             {"pages":PAGES, "gap":FLAG, "title":TEXT, "coverage":BINDINGS}) for name in sorted(self.final))
        bound = self.p.bind_page_parameters(selected)
        for t in bound:
            if t["name"] == "InspectCandidates":
                t["parameters"]["properties"]["pages"] = array({"type":"string", "enum":list(self.p.pool)}, 6, 1)
        return [t for t in bound if t["name"] != "InspectCandidates" or self.p.pool]

    def execute(self, name, args):
        if name == "ResearchBrief":
            # Register only after every search succeeds so a failed tool call can be retried.
            pending, results = {}, []
            for i, item in enumerate(args["questions"], 1):
                qid = f"Q{i}"
                question = {"question":item["question"], "position":item["position"], "queries":[]}
                matched = self.search(question, item["query"], args["edition"], False)
                pending[qid] = question
                results.append({"id":qid, "position":item["position"], "matched":matched})
            self.questions = pending
            return {"questions":results}
        if name in {"RefineSearch", "FindEligibleAlternative"}:
            qid = args["question"]
            if name == "FindEligibleAlternative":
                held = self.p.pool[args["page"]]
                if held["evidenceId"] not in self.p.evidence.blocked_native:
                    raise ValueError("Choose a held source page.")
            matched = self.search(self.questions[qid], args["query"], args["edition"],
                                  name == "FindEligibleAlternative" or args["eligibleOnly"])
            if name == "FindEligibleAlternative":
                for key in matched:
                    self.alternatives[(qid, key)] = held["evidenceId"]
            return {"question":qid, "matched":matched}
        if name == "OpenVisualCards":
            return self.open_cards(args["cards"])
        if name == "InspectCandidates":
            return self.inspect(args["questions"], args["pages"])
        if name == "ReviewPresentation":
            self.p.select_keys(args["pages"])
            return self.validate(args["pages"], args["coverage"])
        return self.p.execute(name, args)

    def validate(self, keys, bindings):
        checks, reasons = [], []
        if not self.questions:
            reasons.append("no_research_questions")
        requested = _fold(self.p.message)
        positions = {q["position"] for q in self.questions.values()}
        for position, pattern in POSITIONS.items():
            if pattern.search(requested) and position not in positions:
                reasons.append(f"missing_{position}_requirement")
        by_question = {}
        for binding in bindings:
            proof = self.proofs.get(binding["evidence"])
            if (not proof or proof["question"] != binding["question"] or proof["page"] != binding["page"]
                    or binding["page"] not in keys):
                reasons.append("invalid_evidence_binding")
                continue
            by_question.setdefault(binding["question"], []).append(binding)
        slots = {"opening":keys[:1], "closing":keys[-1:], "body":keys[1:-1], "any":keys}
        supported, seen = set(), set()
        for qid, question in self.questions.items():
            matched = by_question.get(qid, [])
            positioned = [b for b in matched if b["page"] in slots[question["position"]]]
            usable = [b for b in positioned if self.p.pool[b["page"]]["evidenceId"] not in self.p.evidence.blocked_native]
            status = ("supported" if usable else "held" if positioned else "misplaced" if matched else "unconfirmed")
            considered = usable or positioned or matched
            check = {"questionId":qid, "questionSha256":digest(question["question"]), "position":question["position"],
                     "status":status, "pageIds":self.p.page_ids(b["page"] for b in considered),
                     "evidenceIds":list(dict.fromkeys(oid for b in considered for oid in self.proofs[b["evidence"]]["objectIds"])),
                     "evidenceBasis":"model-assessed topic fit to a source-validated passage" if considered else "none"}
            held_ids = [self.alternatives[(qid, b["page"])] for b in usable if (qid, b["page"]) in self.alternatives]
            if held_ids:
                check["alternativeForIds"] = list(dict.fromkeys(held_ids))
            checks.append(check)
            if status != "supported":
                reasons.append(f"question_{status}")
            supported.update(b["page"] for b in usable)
        dependencies = {pid for key in supported for pid in self.p.pool[key].get("dependencies", ())}
        accepted = []
        for key in keys:
            page = self.p.pool[key]
            if page["evidenceId"] in self.p.evidence.blocked_native:
                reasons.append("reuse_hold")
            elif set(page.get("dependencies", ())) - seen:
                reasons.append("missing_earlier_context")
            elif key in supported or key in self.p.previous or page["evidenceId"] in dependencies:
                accepted.append(key)
                seen.add(page["evidenceId"])
            else:
                reasons.append("unsubstantiated_selection")
        for check in checks:
            if check["status"] == "supported" and not set(check["pageIds"]).intersection(seen):
                check["status"] = "missing_context"
        # Removing unsupported fillers can move a supported opening/body/closing page to the wrong slot.
        actual = {"opening":accepted[:1], "closing":accepted[-1:], "body":accepted[1:-1], "any":accepted}
        for check in checks:
            if check["status"] == "supported" and not set(check["pageIds"]).intersection(self.p.page_ids(actual[check["position"]])):
                check["status"] = "misplaced"
                reasons.append("question_misplaced")
        # A follow-up can replace a requested destination or find another source for the same
        # question. Dropping an unrelated previously supported subject remains visible as a gap.
        covered_questions = {_fold(self.questions[c["questionId"]]["question"]) for c in checks if c["status"] == "supported"}
        revised_positions = {pos for pos, pattern in POSITIONS.items() if pattern.search(requested) and pos in positions}
        unaccounted = []
        for key in self.p.previous:
            if not key or key in accepted:
                continue
            subjects = self.p.pool[key].get("planningSubjects", [])
            if any(_fold(s["question"]) not in covered_questions and s["position"] not in revised_positions for s in subjects):
                unaccounted.append(key)
        if unaccounted:
            reasons.append("prior_subject_omitted")
        if len(accepted) < self.p.remaining:
            reasons.append("unfilled_source_slots")
        return {"coverage":checks, "gapReasons":list(dict.fromkeys(reasons)), "accepted":accepted,
                "unaccountedPriorIds":self.p.page_ids(unaccounted)}

    def trace_result(self, result):
        summary = self.p.trace_lookup(result)
        if "questions" in result:
            summary["questions"] = [{"id":row["id"], "position":row["position"], "matchedIds":self.p.page_ids(row["matched"])}
                                    for row in result["questions"]]
        if "inspections" in result:
            summary["inspections"] = [{"pageIds":self.p.page_ids([row["page"]]), "originalAvailable":row["originalAvailable"],
                                       "objects":row["objects"], "checkedCard":bool(row.get("checkedFields")),
                                       "visualInterpretation":bool(row.get("unreviewedVisualInterpretation")),
                                       "evidenceIds":list(dict.fromkeys(oid for ref in row["passages"]
                                           for oid in self.proofs[ref["key"]]["objectIds"]))}
                                      for row in result["inspections"]]
        if "coverage" in result:
            summary.update(coverage=result["coverage"], gapReasons=result["gapReasons"], unaccountedPriorIds=result["unaccountedPriorIds"])
        return summary

    def context(self, remaining, *, max_bytes=86_000):
        p = self.p
        candidates = [{k:row[k] for k in ("key", "source", "originalPage", "editionId", "title", "sourceLanguage",
                                           "role", "requiresEarlierPages", "copyStatus", "exportCandidate")}
                      for key in p.pool for row in (p.summary(key),)]
        data = {"topic":p.state.topic, "request":p.message, "settings":p.state.settings, "sourceSlots":p.remaining,
                "previous":p.previous, "editablePrevious":p.editable_previous, "previousTitle":p.title,
                "priorSubjects":[{"page":key, "questions":p.pool[key].get("planningSubjects", [])}
                                 for key in p.previous if key],
                "remainingCalls":remaining, "finalTools":sorted(self.final), "candidates":candidates,
                "runtimeSkills":[skill.name for skill in planning_skills.SKILLS], "editionScope":sorted(self.scope),
                "questions":[{"id":qid, **q} for qid,q in self.questions.items()],
                "visualCardCatalogue":self.compact_cards(), "toolResults":list(self.history)}
        def fits():
            return len(_json(data).encode("utf-8")) <= max_bytes
        # Keep issued references stable. Repeated passages in older inspection results are the
        # first material to compact; retain the latest inspection's passages as long as possible.
        for i, step in enumerate(self.history):
            if fits():
                return data
            inspections = step["result"].get("inspections")
            if inspections:
                compact = [{"page":r["page"], "previouslyInspected":[{"key":v["key"], "question":v["question"]}
                            for v in r["passages"]]} for r in inspections]
                data["toolResults"][i] = {"tool":step["tool"], "result":{"inspections":compact}}
        if not fits():
            # Every key remains usable by subsequent tools. Retain the newest candidate summaries
            # and current draft pages while older lookups still enumerate their matching keys.
            previous = set(p.previous)
            for start in range(0, len(candidates), 10):
                omitted = {r["key"] for r in candidates[start:start+10]} - previous
                data["candidates"] = [r for r in data["candidates"] if r["key"] not in omitted]
                data["candidateSummariesOmitted"] = len(candidates) - len(data["candidates"])
                if fits():
                    break
        return data

    def finalize(self, args, event, last):
        p = self.p
        p.select_keys(args["pages"])
        review = self.validate(args["pages"], args["coverage"])
        reasons = review["gapReasons"]
        if args["gap"]:
            reasons.append("model_reported_gap")
        gap = bool(reasons)
        result = {"coverage":review["coverage"], "modelReportedGap":args["gap"], "evidenceGap":gap, "gapReasons":reasons,
                  "unaccountedPriorIds":review["unaccountedPriorIds"]}
        if gap and not args["gap"] and not last:
            event["result"] = {**result, "finalized":False, "proposedIds":p.page_ids(args["pages"])}
            return None, {"available":False, **review, "reason":"Check these gaps. Search, inspect, reorder, or explicitly acknowledge partial coverage."}
        title = " ".join(args["title"].split())
        if (0 < len(title) <= 110 and not re.search(r"https?://|source id", title, re.I)
                and all(n in p.state.topic for n in re.findall(r"\d+(?:[.,]\d+)*", title))):
            p.title = title
        accepted = review["accepted"]
        event["result"] = {**result, "finalized":True, "selectedIds":p.page_ids(accepted)}
        if gap:
            missing = [self.questions[c["questionId"]]["question"] for c in review["coverage"] if c["status"] != "supported"]
            missing.extend(pos for pos in POSITIONS if f"missing_{pos}_requirement" in reasons)
            for pid in review["unaccountedPriorIds"]:
                missing.extend(s["question"] for s in p.pool[p.keys[pid]].get("planningSubjects", []))
            if missing:
                language = p.state.settings["language"]
                label = {"zh":"未找到足够证据", "ar":"التغطية غير مكتملة"}.get(language, "Insufficient evidence")
                p.state.warnings.append(label + " — " + " / ".join(missing))
        pages = []
        for key in accepted:
            page = dict(p.pool[key])
            rows = [c for c in review["coverage"] if c["status"] == "supported" and page["evidenceId"] in c["pageIds"]]
            if rows:
                subjects = [{"question":self.questions[c["questionId"]]["question"], "position":c["position"]} for c in rows]
                retained = [s for s in page.get("planningSubjects", []) if s["question"] not in {n["question"] for n in subjects}]
                page["planningSubjects"] = (subjects + retained)[:8]
                page["objectIds"] = list(dict.fromkeys(oid for ref in args["coverage"] if ref["page"] == key
                                         and ref["evidence"] in self.proofs for oid in self.proofs[ref["evidence"]]["objectIds"]))
                alternatives = list(dict.fromkeys(pid for c in rows for pid in c.get("alternativeForIds", ())))
                if alternatives:
                    page["editableAlternativeFor"] = alternatives
                    page["selectionReason"] = "Editable alternative supported by its own inspected source evidence."
            pages.append(page)
        return (pages, gap), None

    def run(self):
        p = self.p
        p.evidence.check_current()
        if LIMITED.search(p.message):
            p.state.warnings.append("This library supports stewardship, surveillance, education and public policy presentations.")
            return [], True
        # Supply the reusable procedures as trusted instructions. Source text and all tool results are data.
        instructions = INSTRUCTIONS.split("\n", 1)[0] + "\n" + planning_skills.instructions()
        for step in range(self.steps):
            last = step == self.steps - 1
            tools = self.tools(last)
            available_bytes = 95_000 - len((_json(tools) + instructions).encode("utf-8"))
            reply = self.call(instructions=instructions, data=self.context(self.steps-step, max_bytes=available_bytes),
                              tools=tools, max_output_tokens=1500)
            name, args = reply["name"], reply["arguments"]
            offered = {t["name"]:t["parameters"] for t in tools}
            if name not in offered or not isinstance(args, dict):
                raise ValueError("Unexpected action from the planning model.")
            event = {"origin":"model", "tool":name, "call":reply.get("call_id"), "cached":bool(reply.get("cached")),
                     "skillsSupplied":[s.name for s in planning_skills.SKILLS], "skillsExercised":[],
                     "inputs":p.trace_inputs(args)}
            if not step:
                event.update(preparation=[], planningVariant="agentic", visualCardCount=len(self.cards))
            if isinstance(args.get("question"), str) and args["question"] in self.questions:
                event["inputs"]["questionId"] = args["question"]
            if name == "InspectCandidates" and isinstance(args.get("questions"), list):
                event["inputs"]["questionIds"] = [qid for qid in args["questions"] if isinstance(qid, str) and qid in self.questions]
            if "edition" in args and (args["edition"] == "any" or isinstance(args["edition"], str) and args["edition"] in p.evidence.sources):
                event["inputs"]["edition"] = args["edition"]
            if name == "ResearchBrief" and isinstance(args.get("questions"), list):
                event["inputs"]["questions"] = [{"position":q["position"], "questionSha256":digest(q["question"]),
                                                 "querySha256":digest(q["query"])} for q in args["questions"]
                                                if isinstance(q, dict) and q.get("position") in DESTINATIONS
                                                and isinstance(q.get("question"), str) and isinstance(q.get("query"), str)]
            p.trace.append(event)
            try:
                if not _matches(args, offered[name]):
                    raise ValueError("Arguments must use the issued keys and bounded fields.")
                if name in self.final:
                    final, result = self.finalize(args, event, last)
                    event["skillsExercised"] = list(dict.fromkeys([*planning_skills.exercised(name), "Presentation Review"]))
                    if final is not None:
                        return final
                else:
                    result = self.execute(name, args)
                    event["result"] = self.trace_result(result)
                    event["skillsExercised"] = planning_skills.exercised(name)
            except (ValueError, KeyError, OSError):
                if last:
                    raise
                result = {"available":False, "reason":"Lookup or validation failed. Check the issued keys and active scope."}
                event["result"] = {"available":False}
            self.history.append({"tool":name, "result":result})
        raise ValueError("The model did not finalize a source-grounded plan.")
