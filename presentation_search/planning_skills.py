"""Reusable presentation planning skills and their tool contracts."""
from dataclasses import dataclass


@dataclass(frozen=True)
class PlanningSkill:
    name: str
    inputs: str
    procedure: str
    output: str
    tools: tuple


SKILLS = (
    PlanningSkill("Research and Retrieval", "Current request, original brief, corpus and edition constraints.",
        "Frame each distinct information need as a question in the user's language. Use ResearchBrief once to "
        "search each question independently. Translate the search terms into the source language. Seek other "
        "editions only within the presenter's scope. If candidates are weak, use RefineSearch with alternate "
        "terms, or FindEditions and a focused edition. Learn from each result before spending another step.",
        "A research plan, separately retrieved candidates and any unresolved questions.",
        ("FindEditions", "ResearchBrief", "RefineSearch", "FindEligibleAlternative")),
    PlanningSkill("Multimodal Slide Intelligence", "Issued page locators, source objects and optional visual cards.",
        "Inspect promising pages together. Read the actual passages and table or chart transcriptions. Check "
        "axes, units, population and period before interpreting quantities. Use OpenVisualCards for pages "
        "suggested by visual subject, layout, or role. Render checks describe appearance; model annotations "
        "are unreviewed interpretations. Neither supplies factual support. Prefer original text, native "
        "structures and explicitly checked fields. Notes are not visibly displayed on the original slide.",
        "Source-bound evidence keys, context dependencies and separately identified visual interpretations.",
        ("InspectCandidates", "OpenVisualCards")),
    PlanningSkill("Slide Curation and Storyline Planning", "Research questions, source evidence, audience and count.",
        "Read neighboring pages for context or a named edition's outline where helpful. Distinguish the "
        "best source from an editable alternative. Independently inspect an alternative against the same "
        "question. Keep held pages as traceable citations only. Choose distinct pages within sourceSlots. "
        "Bind each selected factual page to a question and an inspected passage. Leave unsupported slots open.",
        "An ordered source sequence with original locators and evidence for each chosen page.",
        ("GetEditionOutline", "GetNeighbors", "SelectSlides", "GeneratePresentation", "PreviewPresentation")),
    PlanningSkill("Conversational Revision", "Previous title, pages, evidence, audience and latest request.",
        "Apply the requested change to the prior plan. Retain unaffected pages, existing ordering, edition, "
        "audience and questions. Distinguish opening, body and closing by their meaning in the presenter's "
        "language, including Chinese and Arabic, even when the closing is mentioned first. Opening/closing "
        "are first/last SOURCE pages after the generated cover. Record retained topics in the new plan. "
        "Change a prior topic only when the latest request replaces it.",
        "Revised source sequence with retained evidence, requested placements and gaps.",
        ("GetDraftStatus", "RevisePresentationPlan")),
    PlanningSkill("Template Intelligence", "Presenter's requested design, template profile and approved sequence.",
        "Use AnalyzeTemplate if design will affect the presentation. Keep scientific sources, sequence, "
        "chart labels and credits intact when changing the template. Defer applying it to the authorized executor.",
        "A layout choice and its constraints for the selected originals.",
        ("AnalyzeTemplate", "ApplyTemplate")),
    PlanningSkill("Presentation Review", "Proposed ordered pages, question bindings, evidence keys and copy holds.",
        "Check each question and destination against an inspected source passage. Compare claims to its actual "
        "meaning, measures and scope. Drop filler. ReviewPresentation can test the coverage bindings before "
        "submission. Use remaining calls to resolve concrete gaps if worthwhile. Declare partial coverage when "
        "evidence is incomplete, a dependency is missing, or a requested sequence cannot be supported.",
        "Coverage by question, evidence identities, placement, reuse status and unresolved reasons.",
        ("ReviewPresentation", "ValidatePresentation")),
)


def instructions():
    return "\n".join(f"{s.name}. Inputs: {s.inputs} Procedure: {s.procedure} Output: {s.output}" for s in SKILLS)


def exercised(tool_name):
    return [s.name for s in SKILLS if tool_name in s.tools]
