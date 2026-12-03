"""Host-authorized actions over the current Studio session and its selected original slides."""
from contextlib import ExitStack
from copy import copy, deepcopy
import hashlib
import json
from pathlib import Path
import re
import tempfile
import unicodedata

from pptx import Presentation

from .layout_validation import validate_layout
from .native_slides import inventory, verify_native
from .studio_export import native_design_path, publish
from .templating import inspect_template


_ACTIONS = {
    "AnalyzeTemplate": "Read the current design. Returns canvas, master fonts and colors, role matches and ambiguity. Changes no plan or file.",
    "ApplyTemplate": "Use only for an explicit design switch. Saves a version of the approved source sequence with the chosen design. Returns the version ID.",
    "PreviewPresentation": "Use only for an explicit preview. Builds the current design and selected originals in a session preview, outside version history. Returns the preview artifact and slide count.",
    "ValidatePresentation": "Use only for an explicit validation. Checks the current version against the approved plan, source bytes, objects, provenance and layout. Returns counts and layout findings.",
    "GeneratePresentation": "Use only for an explicit export. Saves the reviewed native sequence and returns the version ID. Repeated export of the same selection and design reuses the version.",
}
PRESENTATION_TOOLS = [
    {"type":"function", "name":name, "description":description, "strict":True,
     "parameters":{"type":"object", "properties":{}, "required":[], "additionalProperties":False}}
    for name, description in _ACTIONS.items()
]


def parse_template_request(message):
    """Recognize a complete design-only instruction; a compound brief remains in the normal router."""
    text = " ".join(unicodedata.normalize("NFKC", message).casefold().split()).strip(" .!。！")
    text = re.sub(r"[\u064b-\u065f\u0670]", "", text)
    preserve = (
        r"(?:please )?(?:keep|preserve|retain) (?:the )?(?:same |existing |current )?"
        r"(?:content|(?:original )?(?:slides|pages))(?: and (?:their|the) order)?(?: unchanged)?"
        r"|(?:保留|保持)(?:现有|原有|当前)?(?:内容|幻灯片|页面)(?:及其顺序|和顺序)?(?:不变)?"
        r"|(?:احتفظ|أبق) (?:بالمحتوى الحالي|بالشرائح الأصلية)(?: وترتيبها)?"
    )
    clauses = re.split(r"\s*(?:[.。!！,，،;；]|\band\b(?=\s+(?:apply|use|switch|change)))\s*", text)
    design_clauses = [clause for clause in clauses if clause and not re.fullmatch(preserve, clause)]
    if len(design_clauses) != 1:
        return None
    text = design_clauses[0]
    prefixes = (
        r"(?:please\s+)?(?:use|apply|restore|switch(?: back)? to|change(?: the (?:theme|template|design))? to)\s+(?:(?:the|my|a)\s+)?",
        r"(?:请|請)?(?:把(?:模板|设计|設計))?(?:切换(?:到|为)|切換(?:到|為)|改为|改為|换成|換成|应用|應用|使用|套用|恢复|恢復)\s*",
        r"(?:من فضلك\s+)?(?:استخدم|استعمل|طبق|استعد|انتقل إلى)\s+",
    )
    designs = {
        "original": r"(?:original(?: (?:template|design|theme|formatting))?|(?:原始|原版|原有)(?:模板|设计|設計|样式|樣式)?|(?:القالب|التصميم) الأصلي)",
        "nsa": r"(?:nsa(?:\s*(?:template|design|theme|模板|设计|設計))?|(?:قالب|تصميم) nsa)",
        "custom": r"(?:(?:custom|uploaded|recently uploaded)(?: (?:template|design|theme))|(?:我(?:刚|剛)?上传的|我(?:刚|剛)?上傳的|已上传的|上传的|自定义|自訂|自訂的|自定義)(?:模板|设计|設計)|(?:القالب|التصميم) (?:المخصص|المرفوع|الذي رفعته))",
    }
    for prefix in prefixes:
        command = re.match(prefix, text)
        if command:
            target = text[command.end():]
            return next((design for design, pattern in designs.items() if re.fullmatch(pattern, target)), None)
    return None


def presentation_signature(state, slides, template_path):
    material = [state.topic, state.cover_title, state.settings, slides, [r["source_hash"] for r in state.selected]]
    if state.settings.get("mode") in {"hybrid","compilation"}:
        material.append("native-layout-review-v2")
    if state.settings["template"] != "original" and state.settings.get("mode") in {"hybrid","compilation"}:
        material.append("publisher-frame-v1")
    if template_path and state.settings["template"] == "custom":
        material.append(hashlib.sha256(Path(template_path).read_bytes()).hexdigest())
    return hashlib.sha256(json.dumps(material, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _session_upload(service, state, template_path):
    if state.settings["template"] != "custom":
        return None
    if template_path is None:
        raise ValueError("Upload a PowerPoint template in this session.")
    upload = Path(template_path).resolve()
    if not upload.is_relative_to(service.output_dir.resolve()) or not upload.is_file():
        raise ValueError("The uploaded template is unavailable in this session.")
    return upload


def _preview(service, state, upload):
    if state.settings["template"] == "original":
        path = service.preview_native(state)
    else:
        # Stage a normal styled export privately. Only the preview survives and the
        # approved version history is untouched, even when the selection has changed.
        folder = service.output_dir / "preview"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / "brief.pptx"
        with tempfile.TemporaryDirectory(dir=folder) as temp:
            work = Path(temp)
            version = publish(service.evidence.root, work, state.cover_title or state.topic, state.selected, service._slides(state),
                              state.settings, upload, [], "preview", False, evidence=service.evidence)
            (work / version["id"] / version["files"]["pptx"]).replace(path)
    return {"artifact":"preview/brief.pptx", "slideCount":len(Presentation(path).slides)}


def _validate(service, state, upload):
    if not state.versions:
        raise ValueError("Generate a version in this session before validation.")
    version = state.versions[-1]
    key = version["id"]
    if not re.fullmatch(r"v-[a-f0-9]{14}", key):
        raise ValueError("Invalid presentation version.")
    folder = (service.output_dir / key).resolve()
    pptx = (folder / "brief.pptx").resolve()
    ledger = (folder / "source-report.json").resolve()
    if (folder.parent != service.output_dir.resolve() or any(
            path.parent != folder or not path.is_file() for path in (pptx, ledger))):
        raise ValueError("The presentation version is unavailable in this session.")
    if version.get("signature") != presentation_signature(state, service._slides(state), upload):
        raise ValueError("Generate a version of the current plan and design before validation.")
    records = json.loads(ledger.read_text(encoding="utf-8"))
    deck = Presentation(pptx)
    cover = service._cover_count(state)
    if (len(deck.slides) != len(records) or len(records) != cover + len(state.selected)
            or cover and (records[0].get("kind") != "cover" or (state.cover_title or state.topic) not in deck.slides[0]._element.xpath(".//a:t/text()"))):
        raise ValueError("The version's cover or slide count differs from the current plan.")
    refs = [{"source_id":r["deck_id"], "source_sha256":r["source_hash"], "page_number":r["slide_number"]}
            for r in state.selected]
    service.evidence.selection(refs, state.topic, min_year=state.settings["min_year"], reviewed=state.selected, native=True)
    with ExitStack() as stack:
        originals = {}
        layout_sources = {}
        for pos, (row, record) in enumerate(zip(state.selected, records[cover:], strict=True), cover+1):
            source, digest, page = row["deck_id"], row["source_hash"], row["slide_number"]
            expected = (source, digest, page, row["slide_id"], row["source_url"], pos)
            if expected != tuple(record.get(k) for k in (
                    "source_id","source_sha256","original_page","page_id","sourcePage","outputSlide")):
                raise ValueError("The version's source ledger differs from the approved original sequence.")
            if record.get("claims") != row["claims"] or record.get("title_reference") != row.get("title_reference"):
                raise ValueError("The version's source passages differ from the approved original.")
            if source not in originals:
                originals[source] = stack.enter_context(service.evidence.open_source(source))
                with originals[source].open("rb") as stream:
                    if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
                        raise ValueError("The source edition checksum changed.")
            verify_native(inventory(originals[source], page), pptx, pos)
            layout_sources[pos] = (originals[source], page)
            notes = deck.slides[pos-1].notes_slide
            text = notes.notes_text_frame.text
            if digest not in text or row["slide_id"] not in text:
                raise ValueError("Source provenance is missing from presentation notes.")
            if row["source_url"] and not any(notes.part.rels[rid].is_external and
                    notes.part.rels[rid].target_ref == row["source_url"]
                    for rid in notes._element.xpath(".//a:hlinkClick/@r:id")):
                raise ValueError("The publisher hyperlink is missing from presentation notes.")
        layout = validate_layout(pptx, native_sources=layout_sources)
    return {"versionId":key, "verifiedSourceSlides":len(refs), "slideCount":len(records),
            "layout":layout["summary"]}


def execute_presentation_tool(service, state, name, arguments, *, authorized_action=None, template_path=None, zh=False, unpublished=False):
    """Run on a server-resolved session. Only the host supplies the exact authorized action and upload."""
    if name not in _ACTIONS or not isinstance(arguments, dict) or arguments:
        raise ValueError("Unknown presentation tool or unsupported arguments.")
    if name != "AnalyzeTemplate" and authorized_action != name:
        raise ValueError("This presentation action requires explicit user intent.")
    design = state.settings["template"]
    upload = _session_upload(service, state, template_path)
    if name == "AnalyzeTemplate":
        result = {"selection":design, "scientificSlides":"retain source objects"}
        if design != "original":
            with tempfile.TemporaryDirectory() as temp:
                details = inspect_template(native_design_path(design, upload, Path(temp)))
            result.update(details)
            result["layoutCount"] = len(details["layoutNames"])
    elif name in {"GeneratePresentation","ApplyTemplate"}:
        reply = service._generate(state, upload, zh)
        result = {"reply":reply, "versionId":state.versions[-1]["id"] if state.selected and state.versions else None}
    else:
        if not service._native(state) or not state.selected:
            raise ValueError("Select original slides for the native presentation action.")
        service.evidence.check_current()
        if name == "PreviewPresentation":
            result = _preview(service, state, upload)
        elif unpublished:
            # Validate the new plan against real bytes without adding a version to its history.
            service.output_dir.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=service.output_dir) as work:
                scratch, draft = copy(service), deepcopy(state)
                scratch.output_dir, draft.versions = Path(work), []
                scratch._generate(draft, upload, zh)
                result = _validate(scratch, draft, upload)
                result.pop("versionId")
        else:
            result = _validate(service, state, upload)
    return {"tool":name, **result}
