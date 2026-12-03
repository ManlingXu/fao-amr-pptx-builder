import hashlib
import json

import pytest

from presentation_search.studio_service import StudioService
from test_studio_evidence import library


def test_native_tool_loop_can_search_inspect_select_and_restyle_without_model(tmp_path):
    cfg, pages, _ = library(tmp_path)
    catalogue = json.loads(cfg["evidence_catalogue"].read_bytes())
    for edition in catalogue:
        edition["license"] = "CC BY 4.0"
    cfg["evidence_catalogue"].write_text(json.dumps(catalogue))
    service = StudioService(tmp_path, tmp_path/"drafts", **cfg)
    state = service.new_session()
    calls = []

    def respond(**request):
        context = request["data"]
        names = {tool["name"] for tool in request["tools"]}
        calls.append(names)
        candidates = context["candidates"]
        if len(calls) == 1:
            return {"name":"SearchSlides","arguments":{"query":"Surveillance results"},"call_id":"r1"}
        if len(calls) == 2:
            return {"name":"InspectSlide","arguments":{"page":candidates[0]["key"]},"call_id":"r2"}
        return {"name":"SelectSlides","arguments":{"pages":[candidates[0]["key"]],"gap":False},"call_id":"r3"}

    state.settings["model"] = "openai"
    planned = service.turn(state,"Survey results in UK-VARSS 2022", {"count":2}, agent_call=respond)
    assert planned["model_used"] and len(planned["slides"]) == 1
    assert planned["slides"][0]["source_id"].endswith("2022")
    assert [t["tool"] for t in planned["agentTrace"]] == ["SearchSlides","InspectSlide","SelectSlides"]
    search, inspection, selection = planned["agentTrace"]
    assert [t["tool"] for t in search["preparation"]] == ["SearchSlides", "GetEditionOutline"]
    assert all(t["origin"] == "deterministic" for t in search["preparation"])
    assert [t["call"] for t in planned["agentTrace"]] == ["r1", "r2", "r3"]
    assert search["skillsExercised"] == ["research"] and "template" in search["skillsSupplied"]
    assert search["inputs"]["querySha256"] == hashlib.sha256(b"Surveillance results").hexdigest()
    assert inspection["skillsExercised"] == ["inspection"] and inspection["result"]["objects"]["text"]
    assert selection["result"]["selectedIds"] == [planned["slides"][0]["id"]]
    assert "Surveillance results" not in json.dumps(planned["agentTrace"])
    assert service.turn(state,"apply settings",{"template":"field"},agent_call=respond)["slides"][0]["id"] == planned["slides"][0]["id"]
    finished = service.turn(state,"confirm",{"template":"original"},agent_call=respond)
    assert finished["versions"] and len(calls)==3


def test_invented_tool_locator_cannot_modify_existing_outline(tmp_path):
    cfg, _, _ = library(tmp_path)
    service = StudioService(tmp_path, tmp_path/"drafts", **cfg)
    state = service.new_session()
    before = service.snapshot(state)
    def invented(**kwargs):
        return {"name":"SelectSlides","arguments":{"pages":["made-up"],"gap":False},"call_id":"fixture"}
    with pytest.raises(ValueError,match="candidate"):
        service.turn(state,"UK-VARSS 2024 survey results",{"model":"openai"},agent_call=invented)
    assert service.snapshot(state) == before


def test_existing_json_index_and_explicit_compound_export(tmp_path):
    cfg, _, _ = library(tmp_path)
    catalogue = json.loads(cfg["evidence_catalogue"].read_bytes())
    for edition in catalogue:
        edition["license"] = "CC BY 4.0"
    cfg["evidence_catalogue"].write_text(json.dumps(catalogue))
    service = StudioService(tmp_path, tmp_path/"drafts", **cfg)
    state = service.new_session()
    steps = []
    def reason(**request):
        names = {t["name"] for t in request["tools"]}
        assert "GeneratePresentation" in names
        if not steps:
            steps.append("lookup")
            return {"name":"FindEditions","arguments":{"query":"UK-VARSS 2022"}}
        assert request["data"]["toolResults"][-1]["result"]["editions"][0]["id"].endswith("2022")
        key = request["data"]["candidates"][0]["key"]
        return {"name":"GeneratePresentation","arguments":{"pages":[key],"gap":False,"title":"UK-VARSS surveillance"}}
    result = service.turn(state,"Survey results in UK-VARSS 2022 and export the deck",
                          {"model":"openai","count":2},agent_call=reason)
    assert result["versions"] and result["agentTrace"][-1]["tool"] == "GeneratePresentation"
    from pptx import Presentation
    pptx = service.output_dir/result["versions"][-1]["id"]/"brief.pptx"
    assert result["cover"]["title"] == Presentation(pptx).slides[0].shapes.title.text == "UK-VARSS surveillance"
    assert "export the deck" in state.topic


def test_select_schema_lists_only_issued_pages_and_research_recovers(tmp_path):
    cfg, _, _ = library(tmp_path)
    svc = StudioService(tmp_path, tmp_path/"drafts", **cfg)
    state = svc.new_session()
    calls = []
    def reason(**request):
        tools = {t["name"]:t for t in request["tools"]}
        choices = tools["SelectSlides"]["parameters"]["properties"]["pages"]
        assert choices["maxItems"] == request["data"]["sourceSlots"]
        assert choices["items"]["enum"] == [r["key"] for r in request["data"]["candidates"]]
        calls.append(True)
        if len(calls) == 1:
            return {"name":"InspectSlide","arguments":{"page":"unknown"}}
        assert request["data"]["toolResults"][-1]["result"]["available"] is False
        return {"name":"SelectSlides","arguments":{"pages":[choices["items"]["enum"][0]],"gap":False,
                                                 "title":"Surveillance"}}
    plan=svc.turn(state,"Survey in UK-VARSS 2022",{"model":"openai","count":2},agent_call=reason)
    assert plan["model_used"] and len(calls)==2
    assert svc.evidence.edition_scope("Source ID: vmd-uk-varss-2022.") == {"vmd-uk-varss-2022"}
    assert svc.evidence.edition_scope("Source ID: missing-edition.") == {"missing-edition"}


def test_edition_outline_prioritizes_named_title_among_similar_hits(tmp_path, monkeypatch):
    from presentation_search.native_agent import NativePlanner

    cfg, pages, _ = library(tmp_path)
    catalogue = json.loads(cfg["evidence_catalogue"].read_bytes())
    for row, title in zip(catalogue, ["Companion to the regional survey report", "Regional survey report"]):
        row.update(title=title, license="CC BY 4.0")
    cfg["evidence_catalogue"].write_text(json.dumps(catalogue))
    svc = StudioService(tmp_path, tmp_path/"drafts", **cfg)
    state = svc.new_session()
    state.topic = "Summarize the Regional survey report for a briefing"
    hits = [{**svc.evidence.page_citation(p), "role":"findings", "objectIds":[], "dependencies":[],
             "selectionReason":"Matched the requested topic"} for p in (pages[0],pages[-1])]
    monkeypatch.setattr(svc.evidence, "storyline", lambda *args, **kwargs: hits)
    planner = NativePlanner(svc, state, state.topic)
    def select(**request):
        first, named = request["data"]["candidates"][:2]
        assert not first["editionTitleInBrief"] and named["editionTitleInBrief"]
        return {"name":"SelectSlides", "arguments":{"pages":[named["key"]], "gap":True, "title":"Survey"}}
    planner.run(select)
    assert planner.trace[0]["preparation"][1]["anchorIds"] == [pages[-1]["page_id"]]


@pytest.mark.parametrize(("language", "revision", "first", "last"), [
    ("en", "End with regions and open with workshop attendance.", "workshops", "regions"),
    ("zh", "最后讲培训班，开头先讲地区。", "regions", "workshops"),
    ("ar", "ابدأ بالورش التدريبية واختتم بالمناطق.", "workshops", "regions"),
])
def test_positioned_search_finds_content_under_identical_headings(tmp_path, language, revision, first, last):
    from pptx import Presentation
    from pptx.util import Inches
    from presentation_search.evidence_ingest import extract_pages

    source_id = "regional-survey"
    deck = Presentation()
    subjects = ["regions", "interviews", "workshops"]
    for subject in subjects:
        slide = deck.slides.add_slide(deck.slide_layouts[5])
        slide.shapes.title.text = "Survey update"
        slide.shapes.add_textbox(0, 0, Inches(4), Inches(1)).text = f"This survey covers {subject}."
    original = tmp_path / "source.pptx"
    deck.save(original)
    uri = "https://example.org/survey"
    pages = extract_pages(original, source_id, source_uri=uri, language="en")
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"schema_version":1, "pages":pages}))
    catalogue = tmp_path / "catalogue.json"
    catalogue.write_text(json.dumps([{"source_id":source_id, "sha256":pages[0]["source_sha256"],
                                       "file":original.name, "title":"Regional survey", "language":"en",
                                       "license":"CC BY 4.0", "source_uri":uri}]))
    service = StudioService(tmp_path, tmp_path/"drafts", evidence_manifest=manifest,
                            evidence_catalogue=catalogue, originals_dir=tmp_path)
    state = service.new_session()
    def initial(**request):
        assert {t for c in request["data"]["candidates"] for t in c["visibleTextTerms"]} >= set(subjects)
        return {"name":"SelectSlides", "arguments":{"pages":[c["key"] for c in request["data"]["candidates"]],
                                                    "gap":False, "title":"Regional survey"}}
    service.turn(state, "Survey briefing using source ID: regional-survey",
                 {"model":"openai", "count":4, "language":language}, agent_call=initial)
    def revise(**request):
        data = request["data"]
        from unicodedata import normalize
        assert data["request"] == normalize("NFKC", revision).rstrip("。") and source_id in data["topic"] and data["previous"]
        if not data["toolResults"]:
            anchor = data["editablePrevious"][0]
            return {"name":"SearchOutlineTopics", "call_id":"lookup", "arguments":{
                "editionFromPage":anchor, "topics":[{"position":"closing", "query":last},
                                                    {"position":"body", "query":"interviews"},
                                                    {"position":"opening", "query":first}]}}
        groups = data["toolResults"][0]["result"]["topics"]
        selection = {}
        for g in groups:
            hit, = g["matches"]
            assert hit["titleTerms"] == [] and hit["visibleTerms"] == [g["query"]]
            selection[g["position"]] = hit["key"]
        return {"name":"RevisePresentationPlan", "call_id":"revision", "arguments":{
            "pages":[selection[pos] for pos in ("opening", "body", "closing")], "gap":False, "title":"Regional survey"}}
    revise.max_reasoning_steps = 2
    updated = service.turn(state, revision, agent_call=revise)
    wanted = [pages[subjects.index(subject)]["page_id"] for subject in [first, "interviews", last]]
    assert [s["id"] for s in updated["slides"]] == wanted
    lookup, final = updated["agentTrace"]
    assert lookup["inputs"]["positions"] == ["closing", "body", "opening"]
    assert lookup["result"]["topics"][0]["matchedIds"] == [wanted[-1]]
    assert final["result"]["selectedIds"] == wanted and not final["result"]["evidenceGap"]
    assert all(c["retrievalCheck"] == "matched" for c in final["result"]["positionChecks"])
    trace = json.dumps(updated["agentTrace"], ensure_ascii=False)
    assert revision not in trace and "interviews" not in trace

    def reversed_revision(**request):
        response = revise(**request)
        if response["name"] == "RevisePresentationPlan":
            response["arguments"]["pages"].reverse()
        return response
    reversed_revision.max_reasoning_steps = 2
    conflict = service.turn(state, revision, agent_call=reversed_revision)
    audit = conflict["agentTrace"][-1]["result"]
    assert audit["evidenceGap"] and not audit["modelReportedGap"]
    assert [c["retrievalCheck"] for c in audit["positionChecks"]].count("matchedElsewhere") == 2


@pytest.fixture
def topic_library(tmp_path):
    cfg, pages, _ = library(tmp_path)
    catalogue = json.loads(cfg["evidence_catalogue"].read_bytes())
    for edition in catalogue:
        edition["license"] = "CC BY 4.0"
    cfg["evidence_catalogue"].write_text(json.dumps(catalogue))
    return StudioService(tmp_path, tmp_path/"drafts", **cfg), pages


def test_seeded_planner_searches_each_requested_original_in_one_call(topic_library):
    from presentation_search.agent_provider import _matches
    from presentation_search.native_agent import NativePlanner, TOOLS

    svc, _ = topic_library
    state = svc.new_session()
    state.settings["count"] = 10
    planner = NativePlanner(svc, state, "Prepare a ten-slide survey briefing.")
    lookup = next(t for t in planner.bind_page_parameters(TOOLS) if t["name"] == "SearchOutlineTopics")
    queries = ["public policy", "community awareness", "training", "classroom", "monitoring",
               "records", "sales", "reporting", "outreach"]
    args = {"editionFromPage":"any", "topics":[
        {"position":"opening" if i == 0 else "closing" if i == 8 else "body", "briefPhrase":q, "query":q}
        for i, q in enumerate(queries)]}
    assert _matches(args, lookup["parameters"])
    assert len(planner.execute("SearchOutlineTopics", args)["topics"]) == len(queries)
    assert planner.trace_inputs(args)["positions"] == [t["position"] for t in args["topics"]]
    oversized = {**args, "topics": args["topics"] * 2}
    assert not _matches(oversized, lookup["parameters"])
    with pytest.raises(ValueError, match="positioned subject"):
        planner.execute("SearchOutlineTopics", oversized)


def test_focused_search_reserves_candidate_room_for_later_topics(topic_library, monkeypatch):
    from presentation_search.native_agent import NativePlanner

    svc, pages = topic_library
    state = svc.new_session()
    planner = NativePlanner(svc, state, "Prepare a survey briefing.")
    planner.pool_limit = 2
    # Reproduce competition for two remaining candidate handles. Each question
    # has several valid matches, in two different editions.
    def search(query, *args):
        return [dict(svc.evidence.page_citation(p), role="findings", dependencies=[], objectIds=[])
                for p in (pages[:3] if "2022" in query else pages[3:])]
    monkeypatch.setattr(svc.evidence, "storyline", search)
    result = planner.execute("SearchOutlineTopics", {"editionFromPage":"any", "topics":[
        {"position":"opening", "query":"farms 2022"}, {"position":"closing", "query":"farms 2024"}]})
    assert all(t["matches"] for t in result["topics"])
    assert {p["sourceId"] for p in planner.pool.values()} == {"vmd-uk-varss-2022", "vmd-uk-varss-2024"}


@pytest.mark.parametrize("query", ["classroom knowledge check", "课堂知识测验", "اختبار المعرفة للطلاب"])
def test_knowledge_check_search_retrieves_quizzes_from_other_source_languages(query):
    from presentation_search.studio_evidence import _expanded
    from presentation_search.evidence_search import _terms, _fold

    expanded = _expanded(query)
    assert expanded.startswith(query)
    assert "quiz" in _terms(_fold(expanded))


def test_focused_search_prioritizes_support_in_original_content_over_a_partial_heading(topic_library):
    from presentation_search.native_agent import NativePlanner

    svc, pages = topic_library
    state = svc.new_session()
    state.evidence_scope = {"vmd-uk-varss-2022"}
    planner = NativePlanner(svc, state, "Prepare a survey briefing.")
    result = planner.execute("SearchOutlineTopics", {"editionFromPage":"any", "topics":[
        {"position":"body", "query":"Surveillance results 1, survey region reports East"}]})
    top = result["topics"][0]["matches"][0]
    assert planner.pool[top["key"]]["evidenceId"] == pages[1]["page_id"]


def test_focused_search_keeps_a_continuations_required_context(topic_library, monkeypatch):
    from presentation_search.native_agent import NativePlanner

    svc, pages = topic_library
    planner = NativePlanner(svc, svc.new_session(), "Survey follow-up.")
    planner.pool_limit = 1
    context, continuation = [dict(svc.evidence.page_citation(p), role="findings", dependencies=[], objectIds=[])
                             for p in pages[:2]]
    continuation["dependencies"] = [context["evidenceId"]]
    monkeypatch.setattr(svc.evidence, "storyline", lambda *args: [context, continuation])
    planner.execute("SearchOutlineTopics", {"editionFromPage":"any", "topics":[
        {"position":"body", "query":"reports by region"}]})
    assert set(planner.keys) == {context["evidenceId"]}


@pytest.mark.parametrize("quote", [None, "survey region reports", "invented material"])
def test_focused_search_preserves_a_listed_subject_when_a_paraphrase_dilutes_it(topic_library, monkeypatch, quote):
    from presentation_search.native_agent import NativePlanner

    svc, pages = topic_library
    brief = "Include survey region reports, farmer attendance, and community education."
    planner = NativePlanner(svc, svc.new_session(), brief)
    queries = []
    def search(query, *args):
        queries.append(query)
        p = pages[1] if query == "survey region reports" else pages[0]
        return [dict(svc.evidence.page_citation(p), role="findings", dependencies=[], objectIds=[])]
    monkeypatch.setattr(svc.evidence, "storyline", search)
    topics = [{"position":"body", "query":q} for q in (
        "One Health antimicrobial resistance stewardship surveillance national programme", "farmers", "outreach")]
    if quote is not None:
        topics[0]["briefPhrase"] = quote
    result = planner.execute("SearchOutlineTopics", {"editionFromPage":"any", "topics":topics})
    first = result["topics"][0]
    assert first["briefPhrase"] == "survey region reports"
    assert planner.pool[first["matches"][0]["key"]]["evidenceId"] == pages[1]["page_id"]
    assert set(queries) >= {"survey region reports", topics[0]["query"]}
    assert "invented material" not in queries
    trace = planner.trace_lookup(result)["topics"][0]
    assert trace["briefPhraseSource"] == ("quoted" if quote == first["briefPhrase"] else "listed")
    assert trace["briefPhraseMatchIds"] == [pages[1]["page_id"]]
    assert "survey region reports" not in json.dumps(trace)


def test_paraphrase_quotes_are_bound_to_actual_brief_and_keep_the_existing_scope(topic_library, monkeypatch):
    from presentation_search.native_agent import NativePlanner

    svc, _ = topic_library
    state = svc.new_session()
    state.topic = "Can the report explain regional reporting coverage?"
    state.evidence_scope = {"vmd-uk-varss-2024"}
    planner = NativePlanner(svc, state, "Use that evidence.")
    queries = []
    def search(query, count, blocked, scope, min_year):
        assert scope == state.evidence_scope and blocked == svc.evidence.blocked_native
        queries.append(query)
        return []
    monkeypatch.setattr(svc.evidence, "storyline", search)
    planner.execute("SearchOutlineTopics", {"editionFromPage":"any", "topics":[
        {"position":"any","briefPhrase":"regional reporting coverage","query":"regional coverage survey"},
        {"position":"any","briefPhrase":"invented material","query":"unavailable information"}]})
    assert set(queries) == {"regional reporting coverage", "regional coverage survey", "unavailable information"}


@pytest.mark.parametrize("brief", [
    "Use only the original slides from Antibiotic Resistance Awareness Initiative.",
    "Prepare a briefing using the presentation titled “Antibiotic Resistance Awareness Initiative” for teachers.",
    "只使用 Antibiotic Resistance Awareness Initiative 的原始幻灯片。",
    "请使用《Antibiotic Resistance Awareness Initiative》为教师制作简报。",
    "استخدم فقط الشرائح الأصلية من «Antibiotic Resistance Awareness Initiative» للمعلمين.",
])
def test_exact_source_directive_restricts_seed_and_focused_search_to_one_edition(topic_library, brief):
    svc, _ = topic_library
    title = "Antibiotic Resistance Awareness Initiative"
    ids = list(svc.evidence.sources)
    svc.evidence.sources[ids[0]]["title"] = title
    svc.evidence.sources[ids[1]]["title"] = title + " companion guide"
    state = svc.new_session()
    def replay(**request):
        data = request["data"]
        rows = data["candidates"]
        assert {r["editionId"] for r in rows} <= {ids[0]}
        if not data["toolResults"]:
            return {"name":"SearchOutlineTopics", "arguments":{"editionFromPage":"any", "topics":[
                {"position":"body","briefPhrase":"","query":"survey results"}]}}
        assert rows
        return {"name":"SelectSlides", "arguments":{"pages":[rows[0]["key"]], "gap":True, "title":"Survey"}}
    replay.max_reasoning_steps = 2
    plan = svc.turn(state, brief, {"count":5, "model":"openai"}, agent_call=replay)
    assert state.evidence_scope == {ids[0]}
    assert {s["source_id"] for s in plan["slides"]} == {ids[0]}


@pytest.mark.parametrize("brief", [
    "Discuss the Regional Survey Report in a broader review.",
    "Use the Regional Survey Reporter for examples.",
    "Do not use the Regional Survey Report.",
    "Do not use original slides from the Regional Survey Report.",
    "Use the Regional Survey Report alongside other public sources.",
    "Use the Regional Survey Report. Also include other public sources.",
    "使用《Regional Survey Report》。同时使用其他公共来源。",
    "استخدم «Regional Survey Report». استخدم مصادر أخرى كذلك.",
    "比较 Regional Survey Report 与多个其他来源。",
    "لا تستخدم Regional Survey Report.",
])
def test_mention_partial_title_or_broader_request_does_not_restrict_the_edition(topic_library, brief):
    svc, _ = topic_library
    svc.evidence.sources[next(iter(svc.evidence.sources))]["title"] = "Regional Survey Report"
    assert not svc.evidence.edition_scope(brief)


def test_duplicate_named_title_requires_an_edition_identifier(topic_library):
    svc, _ = topic_library
    for row in svc.evidence.sources.values():
        row["title"] = "Regional Survey Report"
    scope = svc.evidence.edition_scope("Use only Regional Survey Report.")
    assert scope and not scope.intersection(svc.evidence.sources)
    assert svc.evidence.edition_scope("Use only Regional Survey Report, source ID: vmd-uk-varss-2024.") == {"vmd-uk-varss-2024"}


def test_exclusive_missing_quoted_editions_do_not_widen_a_search(topic_library):
    svc, _ = topic_library
    for brief in ("Use only the report “Unavailable Edition”.",
                  "只使用《Unavailable Edition》的原始幻灯片。",
                  "استخدم حصراً تقرير «Unavailable Edition»."):
        scope = svc.evidence.edition_scope(brief)
        assert scope and not scope.intersection(svc.evidence.sources)
    assert not svc.evidence.edition_scope('Use “work together” as a heading.')


def test_two_catalogue_titles_can_be_requested_together(topic_library):
    svc, _ = topic_library
    ids = list(svc.evidence.sources)
    svc.evidence.sources[ids[0]]["title"] = "Regional Survey"
    svc.evidence.sources[ids[1]]["title"] = "Regional Survey Report"
    assert svc.evidence.edition_scope("Use only Regional Survey Report.") == {ids[1]}
    assert svc.evidence.edition_scope("Use Regional Survey and Regional Survey Report.") == set(ids)


def test_exclusive_source_title_precedes_a_report_year_mentioned_in_the_topic(topic_library):
    svc, _ = topic_library
    sid = "vmd-uk-varss-2022"
    svc.evidence.sources[sid]["title"] = "Regional Survey Report"
    brief = "Use only Regional Survey Report. Does this source mention UK-VARSS 2024?"
    assert svc.evidence.edition_scope(brief) == {sid}
