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


def test_arabic_multisector_brief_recovers_its_governance_data_and_awareness_topics():
    from presentation_search.studio_evidence import _expanded
    data=[
        slide("regulator",2,"Sales of antibiotics","Annual antibiotics sales in the United Kingdom."),
        slide("forum",2,"AMR governance","One Health governance and coordination across sectors."),
        slide("survey",3,"Livestock data collection","Harmonisation of data collection among veterinary officers."),
        slide("extension",3,"Veterinary public awareness","Community outreach, awareness and veterinary education."),
    ]
    idx=EvidenceIndex(data)
    brief="حوكمة استخدام المضادات الحيوية في الماشية وتنسيق جمع البيانات والتوعية البيطرية في نهج الصحة الواحدة"
    expanded=_expanded(brief)
    rows=curate_slides(idx,expanded,limit=3)["slides"]
    assert {r["source_id"] for r in rows}=={"forum","survey","extension"}
    assert "harmonisation" in _expanded("مواءمة البيانات")
    for query in ("مبيعات المضادات الحيوية في المملكة المتحدة","英国兽用抗菌药物销售","UK veterinary antibiotic sales"):
        scoped=curate_slides(idx,_expanded(query),limit=2,source_ids=["regulator"])
        assert [r["source_id"] for r in scoped["slides"]]==["regulator"]


def test_explicit_multitopic_brief_covers_visible_fields_before_repeating():
    policy=[slide("policy",n,"Governance and coordination of livestock data collection",
                  f"Governance and coordination of livestock data collection across {n} districts.")
            for n in range(2,7)]
    outreach=slide("extension",3,"Community meetings","The public awareness campaign trained local volunteers.")
    heading=slide("visual",2,"Public awareness governance","Public awareness governance",media="c"*64)
    idx=EvidenceIndex([*policy,outreach,heading])
    q="Governance and coordination of livestock data collection, with public awareness"
    assert {r["source_id"] for r in curate_slides(idx,q,limit=2)["slides"]}=={"policy","extension"}


def test_stated_audience_changes_the_selected_evidence_within_the_same_edition():
    idx=EvidenceIndex([slide("report",2,"District reporting","District reporting programme reviews annual reporting."),
                       slide("report",3,"Pilot testing and validation","A small sample tested the questionnaire before wider field use."),
                       slide("report",4,"Recommendations and next steps","Decision makers should phase the programme and review its costs.")])
    opts=dict(source_ids=["report"],limit=1)
    assert curate_slides(idx,"district reporting programme",audience="Survey enumerators",**opts)["slides"][0]["page_number"]==3
    assert curate_slides(idx,"district reporting programme",audience="Senior decision makers",**opts)["slides"][0]["page_number"]==4
    assert curate_slides(idx,"district reporting programme",**opts)["slides"][0]["page_number"]==2


def test_source_id_metadata_hit_keeps_audience_search_object_attribution():
    idx=EvidenceIndex([slide("district",2,"District reporting","Annual district reporting was discussed."),
                       slide("district",3,"Validation","Pilot testing verified the field questionnaire.")])
    rows=curate_slides(idx,"district reporting",audience="Survey enumerators",source_ids=["district"],limit=1)["slides"]
    assert rows[0]["page_number"]==3 and rows[0]["matched_objects"]
    assert "audience" in rows[0]["selection_reason"].lower()


def test_thematically_matched_deck_can_supply_a_technical_page_for_an_unscoped_brief():
    class WithDecks(EvidenceIndex):
        def search_decks(self,query,*,limit):
            return [{"source_id":"annual","title":"District farm reporting"}]
    idx=WithDecks([slide("annual",2,"District farm reporting","The district farm reporting records were reviewed."),
                   slide("annual",3,"Validation methods","Enumerator pilot testing checked the field questionnaire."),
                   slide("local",3,"District farm reporting","District farm reporting was approved by community councils.")])
    rows=curate_slides(idx,"district farm reporting",audience="Survey enumerators",limit=3)["slides"]
    assert any(r["source_id"]=="annual" and r["page_number"]==3 for r in rows)
    assert any(r["source_id"]=="local" for r in rows)
