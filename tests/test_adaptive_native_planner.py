import hashlib
import json
from pathlib import Path

import pytest

from presentation_search.native_agent import NativePlanner
from presentation_search.studio_service import StudioService
from test_studio_evidence import library


@pytest.fixture
def planning(tmp_path):
    cfg, pages, _ = library(tmp_path)
    catalogue = json.loads(cfg["evidence_catalogue"].read_bytes())
    for row in catalogue:
        row["license"] = "CC BY 4.0"
    cfg["evidence_catalogue"].write_text(json.dumps(catalogue))
    svc = StudioService(tmp_path, tmp_path / "drafts", **cfg)
    state = svc.new_session()
    state.settings["count"] = 2
    state.topic = "Summarize reporting farms from UK-VARSS 2022."
    return svc, state, pages


def action(name, **arguments):
    return {"name": name, "arguments": arguments}


def test_model_can_refine_an_empty_search_inspect_and_validate(planning):
    svc, state, originals = planning
    planner = NativePlanner(svc, state, state.topic)
    def respond(**req):
        data = req["data"]
        history = data["toolResults"]
        assert len(data["runtimeSkills"]) == 6
        if not history:
            assert data["candidates"] == [] and data["remainingCalls"] == 6
            return action("ResearchBrief", questions=[dict(position="any", question="Which farms participated?",
                                                           query="qzxremote")], edition="any")
        previous = history[-1]["result"]
        if len(history) == 1:
            assert previous["questions"][0]["matched"] == []
            return action("RefineSearch", question="Q1", query="participating farms", edition="any", eligibleOnly=True)
        if len(history) == 2:
            return action("InspectCandidates", questions=["Q1"], pages=[previous["matched"][0]])
        page = previous["inspections"][0]
        assert page["passages"] and data["candidates"][0]["editionId"].endswith("2022")
        return action("SelectSlides", pages=[page["page"]], title="Reporting farms", gap=False,
                      coverage=[dict(question="Q1", page=page["page"], evidence=page["passages"][0]["key"])])
    respond.planning_variant = "agentic"
    respond.max_reasoning_steps = 6
    result, gap = planner.run(respond)
    assert not gap and result[0]["evidenceId"] in {p["page_id"] for p in originals}
    assert planner.trace[-1]["result"]["coverage"][0]["status"] == "supported"
    assert [s["tool"] for s in planner.trace] == ["ResearchBrief", "RefineSearch", "InspectCandidates", "SelectSlides"]
    assert planner.trace[0]["preparation"] == []


@pytest.mark.parametrize("request_text", ["Close with regional reporting.", "最后讲地区报告。", "واختتم بالتقارير الإقليمية."])
def test_full_count_or_wrong_position_cannot_mask_unconfirmed_request(planning, request_text):
    svc, state, _ = planning
    planner = NativePlanner(svc, state, request_text)
    def respond(**req):
        if not req["data"]["toolResults"]:
            return action("ResearchBrief", questions=[dict(position="any", question="Which farms participated?",
                                                           query="participating farms")], edition="any")
        return action("SelectSlides", pages=[req["data"]["candidates"][0]["key"]], title="Survey", gap=False,
                      coverage=[])
    respond.planning_variant = "agentic"
    respond.max_reasoning_steps = 2
    _, gap = planner.run(respond)
    audit = planner.trace[-1]["result"]
    assert gap and audit["evidenceGap"] and "missing_closing_requirement" in audit["gapReasons"]
    assert audit["coverage"][0]["status"] == "unconfirmed"


def test_previous_planner_module_is_byte_pinned(planning):
    from presentation_search import native_planner_b06c0d2 as baseline

    original = Path(baseline.__file__).read_bytes().replace(b"\r\n", b"\n")
    assert hashlib.sha1(f"blob {len(original)}\0".encode() + original).hexdigest() == "1819c158fddb444f3d8b368e627bf314907553aa"
    service, state, _ = planning
    planner = NativePlanner(service, state, state.topic)
    def respond(**req):
        assert "runtimeSkills" not in req["data"]
        assert "editionTitleInBrief" not in req["data"]["candidates"][0]
        return action("SelectSlides", pages=[], gap=True, title="Survey")
    respond.planning_variant = "previous"
    assert planner.run(respond) == ([], True)
    assert planner.trace


def test_held_primary_and_supported_alternative_remain_distinct(planning):
    svc, state, original = planning
    state.topic = "Summarize reporting farms for a surveillance briefing."
    svc.evidence.blocked_native.update(p["page_id"] for p in original if p["source_id"].endswith("2022"))
    planner = NativePlanner(svc, state, state.topic)
    held = []
    def respond(**req):
        data = req["data"]
        history = data["toolResults"]
        if not history:
            return action("ResearchBrief", questions=[dict(position="any", question="Which farms participated?",
                                                           query="participating farms")], edition="vmd-uk-varss-2022")
        previous = history[-1]["result"]
        if len(history) == 1:
            held.append(previous["questions"][0]["matched"][0])
            return action("FindEligibleAlternative", question="Q1", page=held[0], query="participating farms", edition="any")
        if len(history) == 2:
            return action("InspectCandidates", questions=["Q1"], pages=[previous["matched"][0]])
        page = previous["inspections"][0]
        return action("SelectSlides", pages=[page["page"]], title="Reporting farms", gap=False,
                      coverage=[dict(question="Q1", page=page["page"], evidence=page["passages"][0]["key"])])
    respond.planning_variant = "agentic"
    picked, gap = planner.run(respond)
    assert not gap and picked[0]["sourceId"].endswith("2024")
    assert picked[0]["editableAlternativeFor"] == planner.page_ids(held)
    assert planner.trace[-1]["result"]["coverage"][0]["alternativeForIds"] == planner.page_ids(held)
    assert planner.trace[1]["inputs"]["questionId"] == "Q1"


def test_visual_variant_discovers_all_fifty_real_cards_and_keeps_interpretations_separate(planning, monkeypatch, tmp_path):
    from presentation_search.native_research import AdaptiveResearch
    from presentation_search.phase_cards import PhaseCardStore
    from scripts.restore_phase_cards import restore

    svc, state, _ = planning
    state.topic = "Public health education"
    store = tmp_path / "settled"
    assert restore(store) == 43
    monkeypatch.setenv("PPT_AGENT_CARDS", str(store))
    cards = list(PhaseCardStore(store).iter_tool_cards())
    for c in cards:
        loc = c["locator"]
        svc.evidence.pages[loc["sourceId"], loc["sha256"], loc["originalSlide"]] = c["id"]
    def callback(**_):
        pytest.fail("No paid dispatch")
    planner = NativePlanner(svc, state, state.topic)
    assert not AdaptiveResearch(planner, callback).compact_cards()
    callback.use_visual_cards = True
    active = AdaptiveResearch(planner, callback)
    catalogue = active.compact_cards()
    assert len(catalogue) == 50
    handle = next(h for h, c in active.cards.items()
                  if any("livelihoods" in field["excerpt"] for field in c["checkedFields"]))
    card = active.cards[handle]
    loc = card["locator"]
    page = {"sourceId":loc["sourceId"], "sourceSha256":loc["sha256"], "evidenceId":card["id"],
            "page":loc["originalSlide"], "objectIds":[]}
    monkeypatch.setattr(svc.evidence.index, "get_page", lambda pid: {"page_id":pid})
    monkeypatch.setattr(svc.evidence, "page_citation", lambda _p: page)
    def unavailable(*_):
        raise ValueError("Original unavailable in fixture")
    monkeypatch.setattr(svc.evidence, "_read", unavailable)
    opened = active.open_cards([handle])["matched"][0]
    checked = card["checkedFields"][0]
    active.questions["Q1"] = {"question":"这项计划怎样帮助小农户改善生计？", "position":"any", "queries":["小农户生计"]}
    active.questions["Q2"] = {"question":"Did expenditure increase by 87%?", "position":"any", "queries":["outlays"]}
    row = active.inspect(["Q1", "Q2"], [opened])["inspections"][0]
    assert row["unreviewedVisualInterpretation"] and row["renderInspection"]
    assert row["passages"] and all(p["basis"] == "literal-in-pinned-source-object" for p in row["passages"])
    passage, = row["passages"]
    assert passage["text"] == checked["excerpt"] and passage["queryTermMatches"] == []
    assert passage["candidateForQuestions"] == ["Q1", "Q2"]
    assert all(c["status"] == "unconfirmed" for c in active.validate([opened], [])["coverage"])
    bindings = [dict(question=qid, page=opened, evidence=passage["key"]) for qid in ("Q1","Q2")]
    audit = active.validate([opened], bindings)
    supported, unsupported = audit["coverage"]
    assert supported["status"] == "supported" and supported["evidenceIds"] == [checked["objectId"]]
    assert supported["sourceVerified"] and supported["topicFit"] == "model-attested"
    assert unsupported["status"] == "unconfirmed" and "unsupported_measure_or_outcome" in audit["gapReasons"]


@pytest.mark.parametrize(("language","revision"), [
    ("en", "Finish with farm participation and open with the regional table."),
    ("zh", "最后讲农场参与情况，开头先讲区域表格。"),
    ("ar", "اختتم بمشاركة المزارع وابدأ بالجدول الإقليمي."),
])
def test_revision_keeps_prior_middle_page_and_places_verified_endpoints(planning, language, revision):
    service, state, originals = planning
    source = originals[:3]
    state.settings.update(count=4, language=language)
    state.cover_title = "Reporting farms"
    state.storyline = [{**service.evidence.page_citation(row), "role":"findings", "objectIds":[], "dependencies":[],
                        "selectionReason":"Previously chosen"} for row in source]
    planner = NativePlanner(service, state, revision)
    def respond(**req):
        data = req["data"]
        assert data["previousTitle"] == "Reporting farms" and data["request"] == revision
        assert data["settings"]["language"] == language
        history = data["toolResults"]
        if not history:
            return action("ResearchBrief", questions=[dict(position="closing", question="Which farms participated?", query="participating farms"),
                                                       dict(position="opening", question="Which region reported?", query="East")],
                          edition="any")
        if len(history) == 1:
            return action("InspectCandidates", questions=["Q1","Q2"], pages=["P3","P2"])
        inspected = history[-1]["result"]["inspections"]
        binding = []
        for page, qid in zip(inspected, ("Q1","Q2")):
            proof = next(p for p in page["passages"] if qid in p["queryTermMatches"])
            binding.append(dict(question=qid, page=page["page"], evidence=proof["key"]))
        return action("RevisePresentationPlan", pages=["P2","P1","P3"], title="Reporting farms", gap=False, coverage=binding)
    respond.planning_variant = "agentic"
    picked, gap = planner.run(respond)
    assert not gap and [r["page"] for r in picked] == [2,1,3]
    assert all(c["status"] == "supported" for c in planner.trace[-1]["result"]["coverage"])


def test_large_turn_preserves_inspection_handles_and_space_for_later_full_corpus_search(planning):
    from presentation_search.agent_provider import _json
    from presentation_search.native_research import AdaptiveResearch

    svc, state, _ = planning
    planner = NativePlanner(svc, state, state.topic)
    adaptive = AdaptiveResearch(planner, lambda **_: None)
    # Eight separate initial searches, then two model-requested edition outlines,
    # must leave capacity to issue a fresh result in a subsequent refinement.
    assert planner.pool_limit > 8 * 6 + 2 * 45
    for i in range(5):
        adaptive.history.append({"tool":"InspectCandidates", "result":{"inspections":[
            {"page":"P1", "originalAvailable":True, "objects":{"text":2}, "passages":[{
                "key":f"E{i}-{j}", "question":"Q1", "kind":"text", "basis":"verbatim", "text":"A" * 300
            } for j in range(30)]}]}})
    data = adaptive.context(1, max_bytes=22_000)
    assert len(_json(data).encode()) <= 22_000
    assert data["toolResults"][-1]["result"]["inspections"][0]["passages"][-1]["key"] == "E4-29"
    assert "E0-0" in _json(data)


def test_revision_surfaces_an_unaccounted_previous_subject(planning):
    from presentation_search.native_research import AdaptiveResearch

    svc, state, source = planning
    state.storyline = [{**svc.evidence.page_citation(row), "role":"findings", "objectIds":[], "dependencies":[],
                        "planningSubjects":[{"question":subject, "position":pos}]} for row, subject, pos in (
                        (source[0], "Which prior context?", "opening"), (source[1], "Which regions?", "closing"))]
    planner = NativePlanner(svc, state, "Revise the closing to discuss farm participation.")
    adaptive = AdaptiveResearch(planner, lambda **_: None)
    adaptive.questions["Q1"] = {"question":"Which farms participated?", "position":"closing", "queries":["farms"]}
    reviewed = adaptive.validate(["P2"], [])
    assert "prior_subject_omitted" in reviewed["gapReasons"]
    assert reviewed["unaccountedPriorIds"] == planner.page_ids(["P1"])


def test_strict_provider_contract_binds_questions_pages_and_inspected_passages(planning):
    from presentation_search.agent_provider import _matches, _tools_by_name
    from presentation_search.native_research import AdaptiveResearch

    svc, state, _ = planning
    planner = NativePlanner(svc, state, state.topic)
    adaptive = AdaptiveResearch(planner, lambda **_: None)
    result = adaptive.execute("ResearchBrief", {"questions":[dict(question="Which farms reported?", position="any",
                                                                 query="participating farms")], "edition":"any"})
    key = result["questions"][0]["matched"][0]
    offered = _tools_by_name(adaptive.tools(False))
    inspect = offered["InspectCandidates"]
    assert _matches({"questions":["Q1"], "pages":[key]}, inspect)
    assert not _matches({"questions":["Which farms reported?"], "pages":[key]}, inspect)
    assert "enum" in offered["RefineSearch"]["properties"]["question"]
    assert "ReviewPresentation" not in offered
    row = adaptive.inspect(["Q1"], [key])["inspections"][0]
    valid = dict(question="Q1", page=key, evidence=row["passages"][0]["key"])
    schema = _tools_by_name(adaptive.tools(True))["SelectSlides"]
    assert _matches(dict(pages=[key], gap=False, title="Survey", coverage=[valid]), schema)
    assert not _matches(dict(pages=[key], gap=False, title="Survey", coverage=[{**valid,"evidence":"invented"}]), schema)


@pytest.mark.parametrize("brief", [
    "Use only the report “Juniper census — northern districts, 2022”.",
    "请仅使用《Juniper census — northern districts, 2022》制作简报。",
    "استخدم حصراً تقرير «Juniper census — northern districts, 2022».",
])
def test_named_edition_is_hard_scope_across_punctuation_and_languages(planning, brief):
    from presentation_search.native_research import AdaptiveResearch

    svc, state, _ = planning
    state.topic = brief
    for sid, source in svc.evidence.sources.items():
        source["title"] = "Juniper census: northern districts (" + sid[-4:] + ")"
    adaptive = AdaptiveResearch(NativePlanner(svc, state, brief), lambda **_: None)
    assert adaptive.scope == {"vmd-uk-varss-2022"}
    assert state.evidence_scope == adaptive.scope
    assert [r["id"] for r in adaptive.context(5)["editionCandidates"]] == ["vmd-uk-varss-2022"]
    matches = adaptive.search({"queries":[]}, "participating farms", "any", False)
    assert matches and {adaptive.p.pool[k]["sourceId"] for k in matches} == adaptive.scope


@pytest.mark.parametrize(("language","brief","label"), [
    ("en", "Use only the report “Missing coastal census”.", "edition"),
    ("zh", "请仅使用《Missing coastal census》。", "版本"),
    ("ar", "استخدم حصراً تقرير «Missing coastal census».", "الإصدار"),
])
def test_unavailable_explicit_publication_cannot_be_substituted(planning, language, brief, label):
    svc, state, _ = planning
    state.topic = brief
    state.settings["language"] = language
    planner = NativePlanner(svc, state, brief)
    def respond(**req):
        assert req["data"]["requestedEditionUnresolved"] and not req["data"]["candidates"]
        return action("SelectSlides", pages=[], gap=True, title="Census", coverage=[])
    respond.planning_variant = "agentic"
    assert planner.run(respond) == ([], True)
    assert "requested_edition_not_found" in planner.trace[-1]["result"]["gapReasons"]
    assert any(label in w for w in state.warnings)


def test_dated_publication_shorthand_requires_one_distinctive_edition():
    from presentation_search.native_research import named_editions

    sources = {"earlier":{"title":"Juniper Council framework for coastal reporting and review, 2011–2014"},
               "later":{"title":"Juniper Council framework for coastal reporting and review, 2015–2018"}}
    brief = "Brief the board on the Juniper 2011–2014 reporting framework."
    assert named_editions(brief, sources) == ({"earlier"}, False)
    assert named_editions("Compare Juniper reporting trends from 2011–2014.", sources) == (set(), False)
    assert named_editions("Make a plan for expenditure from 2011–2014.", sources) == (set(), False)
    ambiguous = {**sources, "another":{"title":"Juniper Council framework for coastal reporting: appendix 2011–2014"}}
    assert named_editions(brief, ambiguous) == (set(), False)


def test_three_step_fresh_brief_reserves_time_for_research_inspection_and_selection(planning):
    svc, state, _ = planning
    planner = NativePlanner(svc, state, state.topic)
    def respond(**req):
        names = {t["name"] for t in req["tools"]}
        data = req["data"]
        assert "AnalyzeTemplate" not in names and "GetDraftStatus" not in names
        if not data["toolResults"]:
            assert "ResearchBrief" in names and names.isdisjoint({"SelectSlides","RevisePresentationPlan","FindEditions"})
            return action("ResearchBrief", questions=[dict(position="any", question="Which farms reported?", query="participating farms")],
                          edition="any")
        previous = data["toolResults"][-1]["result"]
        if len(data["toolResults"]) == 1:
            assert "InspectCandidates" in names and names.isdisjoint({"SelectSlides","ReviewPresentation"})
            return action("InspectCandidates", questions=["Q1"], pages=[previous["questions"][0]["matched"][0]])
        row = previous["inspections"][0]
        assert names == {"SelectSlides"}
        return action("SelectSlides", pages=[row["page"]], title="Survey", gap=False,
                      coverage=[dict(question="Q1", page=row["page"], evidence=row["passages"][0]["key"])])
    respond.planning_variant = "agentic"
    respond.max_reasoning_steps = 3
    picked, gap = planner.run(respond)
    assert picked and not gap


def test_late_refinement_can_search_and_inspect_in_one_call(planning):
    svc, state, _ = planning
    planner = NativePlanner(svc, state, state.topic)
    def respond(**req):
        data = req["data"]
        if not data["toolResults"]:
            return action("ResearchBrief", questions=[dict(position="any", question="Which farms reported?", query="qxzzmissing")],
                          edition="any")
        previous = data["toolResults"][-1]["result"]
        if len(data["toolResults"]) == 1:
            assert not previous["questions"][0]["matched"]
            return action("RefineSearch", question="Q1", query="participating farms", edition="any", eligibleOnly=True)
        row = previous["inspections"][0]
        return action("SelectSlides", pages=[row["page"]], title="Survey", gap=False,
                      coverage=[dict(question="Q1", page=row["page"], evidence=row["passages"][0]["key"])])
    respond.planning_variant = "agentic"
    respond.max_reasoning_steps = 3
    picked, gap = planner.run(respond)
    assert picked and not gap and planner.trace[1]["result"]["inspections"]


def test_existing_source_order_can_be_reversed_without_new_evidence_search(planning):
    svc, state, originals = planning
    state.settings["count"] = 3
    state.storyline = [{**svc.evidence.page_citation(row), "role":"findings", "objectIds":[], "dependencies":[]}
                       for row in originals[:2]]
    planner = NativePlanner(svc, state, "Reverse the order of the existing slides.")
    def respond(**req):
        assert "RevisePresentationPlan" in {t["name"] for t in req["tools"]}
        return action("RevisePresentationPlan", pages=list(reversed(req["data"]["previous"])), coverage=[], gap=False, title="Survey")
    respond.planning_variant = "agentic"
    picked, gap = planner.run(respond)
    assert [r["page"] for r in picked] == [2,1] and not gap and len(planner.trace) == 1


def test_short_large_brief_returns_matching_source_passages_with_first_search(planning):
    from presentation_search.native_research import AdaptiveResearch
    svc, state, _ = planning
    state.settings["count"] = 5
    def bounded(**_):
        pytest.fail("No model needed")
    bounded.max_reasoning_steps = 3
    engine = AdaptiveResearch(NativePlanner(svc, state, state.topic), bounded)
    outcome = engine.execute("ResearchBrief", {"questions":[dict(position="any", question="Which farms reported?",
                                                                 query="participating farms")],"edition":"any"})
    assert 1 < len(outcome["inspections"]) <= 4
    assert all(r["passages"] for r in outcome["inspections"])


def test_existing_design_review_and_compound_new_evidence_have_different_tools(planning):
    from presentation_search.native_research import AdaptiveResearch
    svc, state, originals = planning
    state.storyline = [{**svc.evidence.page_citation(originals[0]), "role":"findings", "objectIds":[], "dependencies":[]}]
    def bounded(**_):
        pytest.fail("No model needed")
    bounded.max_reasoning_steps = 3
    for request, want in (("Analyze my template.", {"AnalyzeTemplate"}),
                          ("Include new local survey evidence and apply the original template.", {"ResearchBrief"})):
        engine = AdaptiveResearch(NativePlanner(svc, state, request), bounded)
        assert {t["name"] for t in engine.tools(False)} == want


def test_one_step_fresh_turn_reports_the_actual_reason_for_no_selection(planning):
    svc, state, _ = planning
    planner = NativePlanner(svc, state, state.topic)
    def limited(**req):
        assert {t["name"] for t in req["tools"]} == {"ResearchBrief"}
        return action("ResearchBrief", questions=[dict(position="any", question="Which farms reported?",
                                                       query="participating farms")], edition="any")
    limited.planning_variant = "agentic"
    limited.max_reasoning_steps = 1
    assert planner.run(limited) == ([], True)
    assert planner.trace[0]["result"]["inspections"]
    assert planner.trace[0]["result"]["gapReasons"] == ["budget_exhausted_before_selection"]


def test_template_review_finishes_in_one_call_and_retains_the_existing_original(planning):
    svc, state, originals = planning
    state.storyline = [{**svc.evidence.page_citation(originals[0]), "role":"findings", "objectIds":[], "dependencies":[]}]
    planner = NativePlanner(svc, state, "Inspect my template.")
    def inspect(**req):
        assert {t["name"] for t in req["tools"]} == {"AnalyzeTemplate"}
        return action("AnalyzeTemplate")
    inspect.max_reasoning_steps = 1
    inspect.planning_variant = "agentic"
    picked, gap = planner.run(inspect)
    assert picked == state.storyline and not gap and planner.trace[0]["result"]["retainedPreviousIds"]


def test_original_source_passages_can_be_assessed_without_shared_vocabulary(planning):
    from presentation_search.native_research import AdaptiveResearch
    svc, state, _ = planning
    active = AdaptiveResearch(NativePlanner(svc, state, state.topic), lambda **_: None)
    registered = active.execute("ResearchBrief", {"questions":[
        {"question":"Wie viele Betriebe nahmen an der Erhebung teil?", "query":"participating farms", "position":"any"}],
        "edition":"any"})
    key = registered["questions"][0]["matched"][0]
    active.questions["Q1"]["queries"] = ["teilnehmende Betriebe"]
    row = active.inspect(["Q1"], [key])["inspections"][0]
    assert row["originalAvailable"] and "checkedFields" not in row
    proof = next(p for p in row["passages"] if "participating farms" in p["text"])
    assert not proof["queryTermMatches"] and proof["basis"] == "verbatim"
    checked = active.validate([key], [{"question":"Q1", "page":key, "evidence":proof["key"]}])["coverage"][0]
    assert checked["topicFit"] == "model-attested" and checked["sourceVerified"]
    assert checked["evidenceIds"] and checked["evidenceKeys"] == [proof["key"]]


@pytest.mark.parametrize(("brief", "year"), [
    ('Create a briefing from the UK-VARSS report for "2025"', "2025"),
    ('Use the UK-VARSS report “2022” for a five-slide briefing.', "2022"),
    ('استخدم تقرير UK-VARSS لعام «٢٠٢٤».', "2024"),
    ('请根据 UK-VARSS 2022 年报告整理简报。', "2022"),
])
def test_report_year_is_an_edition_even_when_quoted(planning, brief, year):
    from presentation_search.native_research import AdaptiveResearch

    svc, state, _ = planning
    state.topic = brief
    research = AdaptiveResearch(NativePlanner(svc, state, brief), lambda **_: None)
    expected = "vmd-uk-varss-" + year
    assert research.scope == {expected}
    assert not research.unresolved_edition
    hits = svc.evidence.discover(brief)
    if expected in svc.evidence.sources:
        assert hits and all(hit["sourceId"] == expected for hit in hits)
    else:
        assert hits == []  # The fixture has no 2025 edition.


def test_observation_year_does_not_pin_a_report(planning):
    svc, _, _ = planning
    assert not svc.evidence.edition_scope('Find UK-VARSS charts for "2025" sales.')
