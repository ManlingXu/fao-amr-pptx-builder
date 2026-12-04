import hashlib
import json
from types import SimpleNamespace

import pytest
from pptx import Presentation

from presentation_search.demo_permissions import CONTROLLED_DEMO, PUBLIC_USE
from presentation_search.native_agent import NativePlanner
from presentation_search.native_evaluation import NativeEvaluation
from presentation_search.studio_service import StudioService
from scripts.serve_studio import StudioHost
from test_studio_evidence import library


@pytest.mark.parametrize("public_first", [False, True])
def test_anonymous_policy_preserves_public_rights_and_isolates_private_grants(tmp_path, monkeypatch, public_first):
    config, pages, _ = library(tmp_path)
    catalogue = json.loads(config["evidence_catalogue"].read_bytes())
    catalogue[0]["license"] = "Open Government Licence v3.0"
    config["evidence_catalogue"].write_text(json.dumps(catalogue))
    docs = {}
    for i, edition in enumerate(catalogue):
        entries = []
        for n in range(1, 4):
            held_credit = i == 0 and n == 3
            flags = ["separate-identified-mark"] if held_credit else []
            entries.append(dict(page=n, nativeReuse=i == 0 and not held_credit, rightsFlags=flags,
                                technicalStatus="native-copy-supported", rightsStatus="missing-terms" if i else "ogl-v3",
                                reasonCodes=["missing-terms"] if i else flags))
        docs[edition["source_id"]] = dict(sourceSha256=edition["sha256"], byteVerified=True, pageCount=3, pages=entries)
    coverage = tmp_path / "coverage.json"
    coverage.write_text(json.dumps(dict(schemaVersion=1, sources=docs)))
    decision = dict(source_id=catalogue[1]["source_id"], source_sha256=catalogue[1]["sha256"], pages=[1, 2],
                    scope="whole-slide", decision="allow", intended_use=CONTROLLED_DEMO, authority="Publisher",
                    reviewer="Reviewer", reference="Test internal grant", conditions="Internal only.", reviewed_on="2025-01-01")
    register = tmp_path / "internal.json"
    internal_hold = dict(decision, source_id=catalogue[0]["source_id"], source_sha256=catalogue[0]["sha256"],
                         pages=[2], decision="deny", reference="Test internal restriction")
    register.write_text(json.dumps(dict(version=1, decisions=[decision, internal_hold])))
    monkeypatch.setenv("PPT_STUDIO_USE_CONTEXT", CONTROLLED_DEMO)
    monkeypatch.setenv("PPT_STUDIO_DEMO_PERMISSIONS", str(register))
    monkeypatch.setenv("PPT_STUDIO_REUSE_COVERAGE", str(coverage))
    monkeypatch.setenv("PPT_STUDIO_USER_PASSWORD", "private-host-password")
    host = StudioHost(tmp_path, tmp_path / "sessions", tmp_path / "ledger", **config)
    views = {scope: host.evidence(public=scope) for scope in (public_first, not public_first)}
    public, internal = views[True], views[False]
    assert public.intended_use == PUBLIC_USE and internal.intended_use == CONTROLLED_DEMO
    assert public.index is internal.index and public.coverage is internal.coverage
    assert public.stats["slides"] == 6 and internal.stats["nativeEligible"] == 3 and public.stats["nativeEligible"] == 2
    assert public.stats["planningCandidates"] == 2 and internal.stats["planningCandidates"] == 6
    assert pages[1]["page_id"] in internal.blocked_native and pages[1]["page_id"] not in public.blocked_native
    # Discovery can return a locator; neither an explicit pin, an automatic plan, nor a model outline can reuse it.
    restricted = pages[3]
    assert public.discover("UK-VARSS 2024 participating farms")[0]["sourceId"] == restricted["source_id"]
    assert public.storyline("UK-VARSS 2024 participating farms", 3, set(), None, None) == []
    for page in [pages[2], restricted]:
        pin = {k:page[k] for k in ("source_id", "source_sha256", "page_number")}
        with pytest.raises(ValueError, match="reuse unavailable"):
            public.selection([pin], "Survey results", native=True)
    service = StudioService(tmp_path, tmp_path / "public-exports", evidence=public)
    with pytest.raises(ValueError, match="approved original slides"):
        service.turn(service.new_session(), "Survey results", {"mode":"reconstruction"})
    state = service.new_session()
    result = service.turn(state, "UK-VARSS 2022 participating farms", {"count":3, "mode":"compilation"})
    assert {s["id"] for s in result["slides"]} == {p["page_id"] for p in pages[:2]}
    planner = NativePlanner(service, state, state.topic)
    outline = planner.execute("GetEditionOutline", {"page":planner.previous[0]})["originalSequence"]
    assert {planner.pool[key]["evidenceId"] for key in outline} == {p["page_id"] for p in pages[:2]}
    assert len(Presentation(service.preview_native(state)).slides) == 3
    custom = service.output_dir / "template.pptx"
    Presentation().save(custom)
    for template in ("original", "nsa", "custom"):
        exported = service.turn(state, "", {"template":template}, action="generate",
                                template_path=custom if template == "custom" else None)["versions"][-1]
        folder = service.output_dir / exported["id"]
        report = json.loads((folder / exported["files"]["sources"]).read_bytes())
        originals = [r for r in report if r["kind"] == "source_slide"]
        assert {r["page_id"] for r in originals} == {p["page_id"] for p in pages[:2]}
        assert all(r["reuse_eligibility"]["intendedUse"] == PUBLIC_USE for r in originals)
        assert len(Presentation(folder / exported["files"]["pptx"]).slides) == 3
    register.write_text(json.dumps(dict(version=1, decisions=[])))
    assert public.is_current() and not internal.is_current()
    assert host.evidence() is not internal and host.evidence(public=True) is public
    assert host.evidence().stats["nativeEligible"] == 2


def test_release_verifier_hashes_the_coverage_bound_to_the_actual_evidence(tmp_path, monkeypatch):
    files = {name:tmp_path / name for name in ("search.sqlite", "verified.csv", "coverage.json")}
    for path in files.values():
        path.write_bytes(path.name.encode())
    receipt = tmp_path / "receipt.json"
    receipt.write_text(json.dumps({"releaseFiles": {
        name:{"sha256": hashlib.sha256(path.read_bytes()).hexdigest()} for name, path in files.items()}}))
    verify = NativeEvaluation(tmp_path/"ledger", receipt, tmp_path/"briefs").verify_inputs
    active = SimpleNamespace(coverage_path=files["coverage.json"], inputs=(files["search.sqlite"], files["verified.csv"]),
                             index=SimpleNamespace(path=files["search.sqlite"]), check_current=lambda:None)
    monkeypatch.delenv("PPT_STUDIO_REUSE_COVERAGE", raising=False)
    verify(active)
    monkeypatch.setenv("PPT_STUDIO_REUSE_COVERAGE", str(files["coverage.json"]))
    active.coverage_path = tmp_path / "other.json"
    active.coverage_path.write_bytes(b"other release")
    with pytest.raises(ValueError, match="differs from the approved"):
        verify(active)
