"""Plan a storyline from a versioned index of original pages."""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import dataclass

from .evidence_metadata import publication_year
from .evidence_search import _aliases, _fold, _terms

STRATEGY = "native-curation-v1"
_FRONT = {
    "cover": r"\b(?:cover slide|cover page|title slide|title page)\b|封面|غلاف",
    "agenda": r"\bagenda\b|\btable of contents\b|programme overview|议程|目录|جدول الاعمال",
    "closing": r"\b(?:thank(s| you)|acknowledg[e]?ments?|closing slide|questions and answers|gracias|merci)\b|致谢|谢谢|شكرا",
}
_COVER = re.compile(r"\b(webinar|presented by|power ?point set|symposium|conference|keynote|presenter|published)\b")
_CONTINUED = re.compile(r"\b(?:cont(?:inued)?\.?|continuation|previous (?:slide|page))\b|续页|续表|接上页|متابعة")
_PART = re.compile(r"\b(?:part\s+|\()([2-9])\s*(?:of|/)\s*([2-9])\b")
_LATEST = re.compile(r"\b(latest|newest|most recent|current edition)\b|最新|احدث")
_ORDER = {"cover":0, "agenda":1, "context":2, "methods":3, "findings":4, "implementation":5, "next_steps":6, "closing":7}
_ROLES = {"methods": r"\b(methods?|methodology|sampling|denominator|materials and methods)\b|方法|منهج",
          "next_steps": r"\b(next steps|recommendations|outlook|way forward|priorities)\b|建议|下一步",
          "implementation": r"\b(implementation|action plan|outreach|training|guidelines|interventions?|policy)\b|行动计划|实施",
          "context": r"\b(background|introduction|overview|definitions?|context)\b|背景|概况"}
_INTENT = {
    "finance": r"\b(budget|funding|expenditure|appropriation|financ\w*|presupuesto)\b|预算|ميزاني",
    "minutes": r"\b(minutes|voting record|resolution number)\b|会议纪要",
}
_BRIEF_TOPICS = {
    "governance": re.compile(r"\b(?:governance|policy|policies|action plans?)\b|治理|政策|حوكمة"),
    "collection": re.compile(r"\b(?:data collection|collect(?:ing)? data|harmoni[sz]ation|questionnaires?)\b|数据收集|收集数据|جمع البيانات"),
    "awareness": re.compile(r"\b(?:awareness|outreach|public education)\b|公众意识|宣传|توعية"),
}
_AUDIENCES = (
    (re.compile(r"\b(?:senior (?:leaders?|officials?|policy)|decision[ -]makers?|ministr(?:y officials?|ers?)|programme directors?)\b|决策者|部委领导|صناع القرار"),
     "recommendations outcomes priorities implications costs benefits policy decisions",
     re.compile(r"\b(?:recommendations?|conclusions?|priorities|outcomes?|beneficiar(?:ies|y)|partners?|policy|implications|costs?|benefits?|trade[ -]offs?|next steps)\b|建议|结论|政策|优先事项")),
    (re.compile(r"\b(?:analysts?|enumerators?|methodologists?|evaluation specialists?|research teams?)\b|研究人员|调查员|分析师|باحثين|محللي"),
     "methods questionnaire survey follow up testing validation sampling data analysis",
     re.compile(r"\b(?:methods?|methodology|questionnaires?|survey tool|follow[ -]?up|pilot|testing|validation|sampling|data analysis|denominators?)\b|问卷|抽样|方法|数据分析")),
)


def _brief_topics(text):
    return {name for name, pattern in _BRIEF_TOPICS.items() if pattern.search(text)}


def _words(text):
    text = _fold(text)
    return _terms(text) | {"@" + name for name, _ in _aliases(text)}


def _visible(page):
    return "\n".join(o["text"] for o in page["objects"] if o["kind"] in ("text","chart","table")
                     and o["text"].strip() and not o["text"].strip().isdigit())


def _heading(page, body):
    title = page.get("title","").strip()
    if not title or re.fullmatch(r"(?:slide|page|diapositive)\s*\d+", title, re.I):
        return next((l.strip() for l in body.splitlines() if l.strip()), title)[:180]
    return title


def _role(page, heading, body, kinds, source_title):
    heading = _fold(heading)
    opening = _fold(body[:420])
    for name in ("agenda", "closing"):
        if re.search(_FRONT[name], heading) or (len(body) < 170 and re.search(_FRONT[name], opening)):
            return name
    if page["page_number"] <= 2 and not kinds & {"table","chart"} and re.search(
            r"\b(?:the following|these|this) (?:selected |introductory |powerpoint )?(?:slides|presentation|slide set) "
            r"(?:provide|are based|summarise|summarize|were prepared|are intended)", opening):
        return "agenda"
    if page["page_number"] == 1 and not kinds & {"table","chart"}:
        title_only = not (_words(body) - _words(heading)) and (
            "image" not in kinds or _words(source_title) == _words(heading))
        # A first-page author list and numbered institutional affiliations are
        # common on research decks whose heading repeats their catalogue title.
        institutions = re.search(
            r"(?m)^\s*\d+[ .)]*\s*(?:department|university|institute|faculty|centre|center)\b", _fold(body))
        short_affiliations = re.findall(r"(?m)^\s*\d+\s*[A-Z][A-Za-z]{2,18}\s*$", body)
        speaker_role = re.search(r"(?im)^\s*(?:co[- ]?leader|lead|director|chair|professor|lecturer)\s*[,–-]", body)
        event_date = re.search(r"(?i)\b\d{1,2}\s+[a-z]{3,9}\s+(?:19|20)\d{2}\b", body)
        byline = _words(source_title) == _words(heading) and (
            institutions or len(short_affiliations) >= 2 or (speaker_role and event_date))
        if _COVER.search(opening) or title_only or byline:
            return "cover"
    if re.search(_FRONT["cover"], heading):
        return "cover"
    for role, pattern in _ROLES.items():
        if re.search(pattern, heading):
            return role
    return "findings"


@dataclass
class Candidate:
    row: dict
    role: str
    publisher: str
    terms: set
    ordered_words: tuple
    numeric: tuple
    pictures: frozenset
    basis: str
    continued: bool
    quality: float
    score: float
    brief_topics: set
    audience_fit: float
    dependencies: tuple = ()


def _describe(page, hit, source, audience_tokens, audience_pattern):
    body = _visible(page)
    heading = _heading(page, body)
    objects = page["objects"]
    kinds = {o["kind"] for o in objects}
    pictures = frozenset(o["asset_sha256"] for o in objects if o.get("asset_sha256"))
    fingerprint_text = re.sub(r"\bsee (?:the )?(?:appendix|annex)\.?\s*$", "", _fold(body))
    words = tuple(re.findall(r"[^\W_]+", fingerprint_text))
    role = _role(page, heading, body, kinds, source.get("title", ""))
    terms = _words(" ".join((heading, body)))
    if "chart" in kinds or "table" in kinds:
        basis, quality = "native chart or table", 1.1
    elif len(words) >= 8:
        basis, quality = "substantive visible source text", 1.0
    elif pictures:
        basis, quality = "labelled original visual; inspect readability", .92
    elif role in _FRONT:
        basis, quality = "source presentation framing", .8
    else:
        basis, quality = "short source label", .7
    if len(body) > 2200:
        quality *= .85
        basis += "; dense page requires visual review"
    relevance = float(hit.get("score", 0))
    if audience_tokens:
        quality += .12 * len(terms & audience_tokens) / len(audience_tokens)
    row = {k:v for k,v in page.items() if k != "objects"}
    row["matched_objects"] = hit.get("matched_objects", [])
    markers = heading + " " + body[:140]
    needs_previous = bool(_CONTINUED.search(_fold(markers)) or _PART.search(_fold(markers)))
    fit = 0.0
    if audience_pattern:
        if audience_pattern.search(_fold(heading)):
            fit = 1.0
        else:
            fit = min(.45,.15*len(set(audience_pattern.findall(_fold(body)))))
    useful_topics = _brief_topics(_fold(body)) if len(words) >= 5 and _fold(body.strip()) != _fold(heading.strip()) else set()
    return Candidate(row,role,source.get("publisher") or "",terms,words,
                     tuple(re.findall(r"(?<!\w)\d+(?:[.,]\d+)?%?",body)),pictures,basis,
                     needs_previous,quality,relevance,useful_topics,fit)


def _similarity(a,b):
    if a.numeric != b.numeric or a.pictures != b.pictures or not a.ordered_words or not b.ordered_words:
        return 0.0
    if a.ordered_words == b.ordered_words:
        return 1.0
    if min(len(a.ordered_words),len(b.ordered_words)) < 8:
        return 0.0
    grams = [set(zip(w, w[1:], w[2:])) for w in (a.ordered_words,b.ordered_words)]
    return len(grams[0] & grams[1]) / len(grams[0] | grams[1])


def _family(source_id, meta):
    # A broad topic series can contain many countries. Merge editions only when
    # their identifier has the same dated stem and the publisher/series agree.
    stem = re.sub(r"[-_.](?:19|20)\d{2}$", "", source_id)
    if stem != source_id and meta.get("series"):
        return (meta.get("publisher",""),meta["series"],stem)
    return (source_id,)


def _location_order(row):
    return row["source_id"], row["source_sha256"], row["page_number"]


def curate_slides(index, brief, *, limit=8, audience="", purpose="", source_ids=None, min_year=None,
                  max_year=None, blocked_page_ids=None, sources=None, supports_page=None):
    """Select original PPTX pages. Source IDs and publication-year bounds are hard scope."""
    if type(limit) is not int or not 1 <= limit <= 50:
        raise ValueError("Slide count must be between 1 and 50")
    if not isinstance(brief,str) or not brief.strip() or len(brief) > 1000:
        raise ValueError("Provide a topic of 1 to 1000 characters")
    for year in (min_year,max_year):
        if year is not None and (type(year) is not int or not 1000 <= year <= 9999):
            raise ValueError("Use a four-digit publication year")
    if min_year is not None and max_year is not None and min_year > max_year:
        raise ValueError("Publication year bounds are reversed")
    scope = None if source_ids is None else set(source_ids)
    blocked = set(blocked_page_ids or ())
    sources = sources or {}
    request = _fold(brief)
    requested_roles = {role for role, pattern in _FRONT.items() if re.search(pattern, request)}
    requested_topics = _brief_topics(request)
    remaining_topics = set(requested_topics) if len(requested_topics) > 1 else set()
    topic_tokens = _words(brief)
    animal_scope = bool(topic_tokens & {"@animal","@poultry","@pigs","@cattle","@aquaculture",
                                        "@herd"}) and not topic_tokens & {"@human","@onehealth"}
    audience_tokens = _words(" ".join((str(audience), str(purpose))))
    audience_profile = next(((query,pattern) for roles,query,pattern in _AUDIENCES if roles.search(_fold(audience))),None)
    locations = {}
    years = {}
    for row in index.locations():
        sid = row["source_id"]
        if row["kind"] != "pptx" or (scope is not None and sid not in scope):
            continue
        if animal_scope and sources.get(sid,{}).get("sector") == "human":
            continue
        year = publication_year(row["issued"]) if row.get("issued") else None
        if (min_year is not None and (year is None or year < min_year)
                or max_year is not None and (year is None or year > max_year)):
            continue
        locations[row["page_id"]] = row
        if year:
            family = _family(sid, sources.get(sid, {}))
            years[family] = max(years.get(family, 0), year)
    if _LATEST.search(request):
        def current_edition(row):
            sid = row["source_id"]
            latest = years.get(_family(sid, sources.get(sid, {})))
            return not latest or (row.get("issued") and publication_year(row["issued"]) == latest)
        locations = {pid: row for pid, row in locations.items() if current_edition(row)}
    ordinals = {_location_order(row): pid for pid,row in locations.items()}
    relevant = {}
    if scope is None:
        searches = [None]
    else:
        searches = sorted({r["source_id"] for r in locations.values()})
    allowed = set(locations) - blocked
    for sid in searches:
        for hit in index.search(brief,limit=50,kind="pptx",source_id=sid,eligible_page_ids=allowed)["results"]:
            if hit["page_id"] in locations and hit["page_id"] not in blocked:
                relevant[hit["page_id"]] = hit
    topical_pages=set(relevant)
    if audience_profile:
        # A narrowly matched edition can contain a page with only a functional
        # heading. Keep global hits available if the deck adds no useful pages.
        topical_sources={h["source_id"] for h in relevant.values()}
        focus_sources=topical_sources if scope is not None else set()
        if scope is None and hasattr(index,"search_decks"):
            query_terms=_terms(request)
            broad={"amr","antimicrobial","antibiotic","antibiotics","animal","animals","livestock","veterinary"}
            for deck in index.search_decks(brief,limit=5):
                overlap=query_terms & _terms(_fold(deck["title"]))
                if deck["source_id"] in topical_sources and len(overlap)>=2 and overlap-broad:
                    focus_sources.add(deck["source_id"])
                    break
        for sid in sorted(focus_sources):
            local_peak=max(h["score"] for h in relevant.values() if h["source_id"]==sid)
            extra=index.search(audience_profile[0],limit=16,kind="pptx",source_id=sid,eligible_page_ids=allowed)["results"]
            if extra:
                for hit in extra:
                    existing=relevant.get(hit["page_id"],hit)
                    audience_score=.5*local_peak*hit["score"]/extra[0]["score"]
                    previous=relevant.get(hit["page_id"],{}).get("score",0)
                    relevant[hit["page_id"]]={**existing,"score":max(previous,audience_score),
                        "matched_objects":existing["matched_objects"] or hit["matched_objects"]}
    descriptions = {}
    def describe(pid):
        if pid not in descriptions:
            page = index.get_page(pid)
            descriptions[pid] = _describe(page,relevant.get(pid,{}),sources.get(page["source_id"],{}),audience_tokens,
                                           audience_profile[1] if audience_profile else None)
        return descriptions[pid]
    safeguards = [re.compile(pattern) for pattern in _INTENT.values() if re.search(pattern,request)]
    candidates = []
    for pid in relevant:
        item = describe(pid)
        if supports_page is not None and not supports_page(pid, relevant[pid]):
            continue
        if item.role in _FRONT and item.role not in requested_roles:
            continue
        if not item.row["matched_objects"] and not item.terms & topic_tokens:
            continue
        evidence = " ".join(item.ordered_words)
        if any(not rule.search(evidence) for rule in safeguards):
            continue
        dependencies = []
        current = item
        while current.continued:
            sid,digest,n = _location_order(current.row)
            previous = ordinals.get((sid,digest,n-1))
            if (not previous or previous in blocked or len(dependencies) >= limit-1
                    or locations[previous].get("section_id") != current.row.get("section_id")):
                break
            current = describe(previous)
            if current.role in _FRONT and current.role not in requested_roles:
                break
            dependencies.append(previous)
        else:
            item.dependencies = tuple(reversed(dependencies))
            candidates.append(item)

    top = max((c.score for c in candidates),default=1) or 1
    selected = {}
    publishers = Counter()
    source_counts = Counter()
    while len(selected) < limit:
        options = []
        for item in candidates:
            r = item.row
            if r["page_id"] in selected:
                continue
            add = [k for k in (*item.dependencies,r["page_id"]) if k not in selected]
            if len(add) > limit-len(selected):
                continue
            overlap = max((_similarity(item,other) for other in selected.values()),default=0)
            if overlap >= .8:
                continue
            base = item.quality * item.score/top
            # Variety acts on relevant candidates. Unknown publisher identity cannot earn publisher credit.
            if base < .09 and item.role not in requested_roles:
                continue
            variety = (.18 if item.publisher and not publishers[item.publisher] else 0)
            score = base + variety - .15*overlap - .07*min(3,source_counts[r["source_id"]])
            if audience_profile:
                score += (.82 if r["source_id"] in focus_sources else .35)*item.audience_fit
            if item.role in requested_roles:
                score += 1.5
            # Cover each expressly requested subject with visible source material
            # before spending more slots on another view of an existing subject.
            has_new_topic = bool(remaining_topics & item.brief_topics)
            options.append((not has_new_topic,-score,_location_order(r),add))
        if not options:
            break
        *_,addition = min(options)
        for pid in addition:
            item = describe(pid)
            selected[pid] = item
            remaining_topics.difference_update(item.brief_topics)
            publishers[item.publisher] += 1
            source_counts[item.row["source_id"]] += 1

    groups = defaultdict(list)
    for item in selected.values():
        groups[_location_order(item.row)[:2]].append(item)
    # Preserve authored order inside each edition and keep declared dependencies contiguous.
    ordered = sorted(groups.values(),key=lambda g:(min(_ORDER[c.role] for c in g),-max(c.score for c in g),
                                                   _location_order(g[0].row)[:2]))
    slides = []
    for group in ordered:
        for item in sorted(group,key=lambda c:c.row["page_number"]):
            if item.row["page_id"] not in relevant:
                reason="Retained original context for an adjacent continuation"
            elif item.row["page_id"] not in topical_pages:
                reason="Matched the requested audience within a relevant source edition"
            elif audience_profile and item.audience_fit:
                reason="Matched the topic and an audience-relevant heading or passage"
            else:
                reason="Matched the requested topic"
            slides.append({**item.row,"role":item.role,"score":item.score,
                           "selection_reason":reason+"; "+item.basis+".",
                           "dependency_page_ids":list(item.dependencies)})
    warnings = [] if len(slides) == limit else [f"Selected {len(slides)} of {limit} requested original slides."]
    return {"strategy":STRATEGY,"slides":slides,"warnings":warnings}
