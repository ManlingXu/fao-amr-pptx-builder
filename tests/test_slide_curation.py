import hashlib

from presentation_search.evidence_search import EvidenceIndex
from presentation_search.slide_curation import curate_slides


def slide(src, n, title, body, section="Findings", *, kind="pptx", media=None):
    digest = hashlib.sha256(src.encode()).hexdigest()
    pid = f"ev1-{digest}:p{n}"
    objects = [{"object_id": pid+":o1", "kind": "text", "text": body}]
    if media:
        objects.append({"object_id":pid+":o2","kind":"image","text":"","asset_sha256":media})
    return {"page_id":pid,"source_sha256":digest,"source_id":src,"kind":kind,"page_number":n,
            "document_id":"ev1-"+digest,"section_id":src+"-"+section,"section_title":section,
            "issued":"2021" if src.endswith("2020") else "2025","title":title,"objects":objects}


def test_roles_duplicates_native_scope_and_publisher_coverage():
    body = "Local survey reporting by regional councils covers participating districts and voluntary submissions."
    pages = [slide("alpha",1,"Survey reporting","Survey reporting webinar presented by J. Lee"),
             slide("alpha",2,"Agenda","Survey reporting: timetable"),
             slide("alpha",3,"Survey reporting",body),
             slide("alpha",4,"Survey reporting",body + " See appendix."),
             slide("alpha",6,"Thank you","Survey reporting"),
             slide("beta",2,"Survey reporting","Survey reporting coordination requires local budget decisions."),
             slide("pdf",2,"Survey reporting","Survey reporting results",kind="pdf")]
    opts = {"sources":{"alpha":{"publisher":"One"},"beta":{"publisher":"Two"}}}
    result = curate_slides(EvidenceIndex(pages), "survey reporting", limit=6, **opts)
    ids = [(p["source_id"],p["page_number"]) for p in result["slides"]]
    assert len(ids) == 2 and ("beta",2) in ids
    assert any(k in ids for k in (("alpha",3),("alpha",4)))
    assert result["warnings"] and all("matched_objects" in r for r in result["slides"])
    assert result == curate_slides(EvidenceIndex(reversed(pages)), "survey reporting", limit=6, **opts)
    assert [s["role"] for s in curate_slides(EvidenceIndex(pages),"Include the agenda slide for survey reporting",
                                              limit=1,source_ids=["alpha"])["slides"]] == ["agenda"]


def test_adjacent_continuation_requires_the_same_section_version_and_space():
    lead = slide("alpha",5,"Methods and denominator","Twelve districts supplied data.")
    dependent = slide("alpha",6,"Survey reporting (continued)","Survey reporting uptake reached seven districts.")
    wrong = slide("beta",5,"Survey reporting","Survey reporting by another publisher.")
    idx = EvidenceIndex([dependent,wrong,lead])
    opts={"source_ids":["alpha"]}
    rows = curate_slides(idx,"survey reporting uptake",limit=2,**opts)["slides"]
    assert [x["page_number"] for x in rows] == [5,6]
    assert rows[1]["dependency_page_ids"] == [lead["page_id"]]
    assert not curate_slides(idx,"survey reporting uptake",limit=1,**opts)["slides"]
    assert not curate_slides(idx,"survey reporting uptake",limit=2,blocked_page_ids=[lead["page_id"]],**opts)["slides"]
    wrong_section = {**lead,"section_id":"different"}
    assert not curate_slides(EvidenceIndex([dependent,wrong_section]),"survey reporting uptake",limit=2,**opts)["slides"]


def test_editions_filters_and_distinct_visual_or_numeric_content():
    p0 = slide("bulletin-2020",2,"Annual survey reporting","Annual survey reporting reached 13 districts.")
    p1 = slide("bulletin-2024",2,"Annual survey reporting","Annual survey reporting reached 15 districts.")
    s = {p["source_id"]:{"publisher":"Office", "series":"Annual bulletin"} for p in (p0,p1)}
    idx=EvidenceIndex([p0,p1])
    latest=curate_slides(idx,"latest survey reporting",sources=s)["slides"]
    assert [p["source_id"] for p in latest] == ["bulletin-2024"]
    both=curate_slides(idx,"compare 2020 and 2024 survey reporting",sources=s)["slides"]
    assert {p["source_id"] for p in both} == set(s)
    assert [p["source_id"] for p in curate_slides(idx,"survey reporting",max_year=2021)["slides"]] == ["bulletin-2020"]
    assert not curate_slides(idx,"survey reporting",source_ids=[])["slides"]
    images=[slide("alpha",n,"District map for survey reporting","", media=c*64) for n,c in ((3,"a"),(4,"b"))]
    assert len(curate_slides(EvidenceIndex(images),"district map survey reporting")["slides"])==2


def test_title_only_cover_and_permitted_current_subset_before_candidate_cap():
    cover = slide("old",1,"Farm budget reporting","Farm budget reporting")
    old = slide("old",2,"District budget","Budget reporting by district was approved.")
    other = [slide("new",n,"Farm budget reporting",f"Farm budget reporting for district {n}.") for n in range(1,65)]
    for p in (old,cover):
        p["issued"]="2016"
    plan = curate_slides(EvidenceIndex([cover,old,*other]),"farm budget reporting", max_year=2017,limit=3)
    assert [p["page_id"] for p in plan["slides"]] == [old["page_id"]]


def test_source_title_with_brand_image_navigation_page_and_footer_variant():
    cover=slide("report",1,"Quarterly district reporting","Quarterly district reporting",media="1"*64)
    navigation=slide("report",2,"How to use this pack","These slides provide an overview of quarterly reporting.")
    a=slide("report",3,"Quarterly district reporting","The quarterly district reporting council funds four regional volunteer networks.")
    b=slide("report",4,"Quarterly reporting",a["objects"][0]["text"]+" See appendix.")
    result=curate_slides(EvidenceIndex([a,b,cover,navigation]),"quarterly reporting",limit=4,
                         sources={"report":{"title":"Quarterly district reporting"}})
    assert len(result["slides"])==1 and result["slides"][0]["page_number"] in (3,4)


def test_sector_scope_excludes_unrelated_hospital_training_but_allows_cross_sector_briefs():
    animal=slide("farm",3,"Farm stewardship","Livestock farm stewardship reporting and education.")
    human=slide("clinic",5,"Antibiotic stewardship","Hospital antibiotic stewardship governance and prescribing audit.")
    meta={"farm":{"sector":"animal"},"clinic":{"sector":"human"}}
    idx=EvidenceIndex([animal,human])
    assert [r["source_id"] for r in curate_slides(idx,"antibiotic stewardship in livestock farming",sources=meta)["slides"]]==["farm"]
    both=curate_slides(idx,"compare human health and livestock antibiotic stewardship",sources=meta)["slides"]
    assert {r["source_id"] for r in both}==set(meta)


def test_source_title_and_numbered_affiliations_are_cover_evidence():
    title="Community reporting of livestock stewardship surveys"
    cover=slide("office",1,title,title+"\nJane Ames1,2, Alex Rana3\n1Department of Research, University of Example")
    acronyms=slide("forum",1,title,title+"\nJane Ames1, Alex Rana2\n1AgrResearch\n2ENVU")
    speakers=slide("meeting",1,title,title+"\nJane Ames\nCo-leader, Example Working Group\nAnnual meeting, 14 May 2023")
    substantive=slide("other",1,title,title+"\nUniversity and district teams received 64 completed questionnaires from participating farms.")
    sources={s:{"title":title} for s in ("office","other","forum","meeting")}
    plan=curate_slides(EvidenceIndex([cover,acronyms,speakers,substantive]),"livestock stewardship reporting",sources=sources)
    assert [r["source_id"] for r in plan["slides"]]==["other"]
