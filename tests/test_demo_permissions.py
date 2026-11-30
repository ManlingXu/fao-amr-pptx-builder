import hashlib
import json

import pytest

from presentation_search.demo_permissions import CONTROLLED_DEMO, PUBLIC_USE, load_demo_register
from presentation_search.reuse_eligibility import assess_reuse, has_rights_notice


SOURCE = {"id": "test-rights-holder", "sha256": "a" * 64, "license": "", "publisher": "Fixture publisher"}
PAGE = {"source_id": SOURCE["id"], "source_sha256": SOURCE["sha256"],
        "page_number": 2, "kind": "pptx", "rights_flags": []}
GRANT = {"source_id": SOURCE["id"], "source_sha256": SOURCE["sha256"], "pages": [2],
         "scope": "whole-slide", "intended_use": CONTROLLED_DEMO, "decision": "allow",
         "reviewer": "Fixture reviewer", "authority": "Fixture rights holder",
         "reviewed_on": "2000-01-01", "reference": "Fixture permission 1",
         "conditions": "Keep the original credit. Access limited to the authorized internal demonstration."}


def register(tmp_path, *entries):
    path = tmp_path / "decisions.json"
    path.write_text(json.dumps({"version": 1, "decisions": entries}), encoding="utf-8")
    return load_demo_register(path)


def reuse(registry=None, *, source=SOURCE, page=PAGE, intended_use=CONTROLLED_DEMO, **kwargs):
    args = {"byte_verified": True, "page_count": 3, "original_page": 2, "native_supported": True,
            "page_record": page, "intended_use": intended_use, "demo_register": registry}
    return assess_reuse(source, **{**args, **kwargs})


def test_controlled_demonstration_requires_applicable_permission_and_current_page_checks(tmp_path):
    assert reuse()["reviewStatus"] == "review-required"
    assert not reuse()["nativeReuse"]
    registry = register(tmp_path, GRANT)
    result = reuse(registry)
    assert result["nativeReuse"] and result["approvalReference"] == "Fixture permission 1"
    assert GRANT["conditions"] in result["rightsNotice"]
    assert not reuse(registry, intended_use=PUBLIC_USE)["nativeReuse"]
    assert not reuse(registry, source={**SOURCE, "sha256": "b" * 64})["nativeReuse"]
    assert not reuse(registry, original_page=1, page={**PAGE, "page_number": 1})["nativeReuse"]
    assert not reuse(registry, page={k: v for k, v in PAGE.items() if k != "rights_flags"})["nativeReuse"]
    assert not reuse(registry, page={**PAGE, "rights_flags": ["separate-identified-mark"]})["nativeReuse"]
    assert not reuse(registry, page={**PAGE, "objects": [{"text": "No redistribution."}]})["nativeReuse"]
    for boundary in ({"byte_verified": False}, {"page_count": 1}, {"native_supported": False}):
        assert not reuse(registry, **boundary)["nativeReuse"]
    assert not reuse(None, intended_use=PUBLIC_USE, approval=GRANT)["nativeReuse"]
    with pytest.raises(ValueError):
        reuse(registry, intended_use="client-proof-of-permission")


@pytest.mark.parametrize("notice", ["© Fixture publisher", "Contact the author for permission."])
def test_permission_can_cover_reviewed_nonstandard_terms(tmp_path, notice):
    assert reuse(register(tmp_path, GRANT), source={**SOURCE, "license": notice})["nativeReuse"]
    registry = register(tmp_path, {**GRANT, "source_notice": notice})
    result = reuse(registry, source={**SOURCE, "license": notice})
    assert result["nativeReuse"] and result["sourceNotice"] == notice
    assert not reuse(registry, source={**SOURCE, "license": notice + " Revised."})["nativeReuse"]


def test_plain_language_noncommercial_grant_keeps_publisher_condition(tmp_path):
    notice = "Reproduction is permitted for non-commercial purposes with attribution."
    source = {**SOURCE, "license": notice}
    result = reuse(source=source)
    assert result["nativeReuse"] and notice in result["rightsNotice"]
    assert result["rightsBasis"] == "catalogue-grant-and-machine-page-screen"
    assert not reuse(register(tmp_path, GRANT), source=source, intended_use=PUBLIC_USE)["nativeReuse"]
    bespoke = "Please cite the named speakers and use these materials for non-commercial purposes."
    assert not reuse(source={**SOURCE, "license": bespoke})["nativeReuse"]
    approved = register(tmp_path, {**GRANT, "source_notice": bespoke})
    assert reuse(approved, source={**SOURCE, "license": bespoke})["nativeReuse"]


def test_patient_instructions_are_distinguished_from_page_copying_prohibitions():
    # Actual checked text of zenodo-21979442, original pages 9 and 10.
    for guidance in ("Do not share antibiotics", "Never share prescribed antibiotics"):
        assert not has_rights_notice(guidance)
    for restriction in ("Do not share this presentation", "Do not copy.", "No redistribution"):
        assert has_rights_notice(restriction)


@pytest.mark.parametrize("notice", ["Reproduction is prohibited.", "Do not copy",
                                    "No redistribution", "Reuse limited to figures and tables",
                                    "Use for training UK healthcare professionals.",
                                    "Non-commercial educational and quality improvement uses only."])
def test_documented_record_preserves_conflicting_restrictions(tmp_path, notice):
    registry = register(tmp_path, {**GRANT, "source_notice": notice})
    assert not reuse(registry, source={**SOURCE, "license": notice})["nativeReuse"]


def test_denials_precede_other_grants_and_validity_dates_apply(tmp_path):
    denial = register(tmp_path, {**GRANT, "decision": "deny"})
    assert reuse(denial, source={**SOURCE, "license": "CC BY 4.0"})["reviewStatus"] == "denied"
    assert reuse(denial, intended_use=PUBLIC_USE, source={**SOURCE, "license": "CC BY 4.0"})["nativeReuse"]
    registry = register(tmp_path, GRANT)
    legacy_deny = {k: v for k, v in GRANT.items() if k != "intended_use"}
    assert not reuse(registry, approval={**legacy_deny, "decision": "deny"})["nativeReuse"]
    for dates in ({"expires_on": "2000-01-02"}, {"reviewed_on": "2999-01-01"}):
        assert "demo-permission-outside-validity" in reuse(register(tmp_path, {**GRANT, **dates}))["reasonCodes"]
        inactive_deny = register(tmp_path, {**GRANT, **dates, "decision": "deny"})
        assert reuse(inactive_deny, source={**SOURCE, "license": "CC BY 4.0"})["nativeReuse"]


def test_register_rejects_malformed_and_ambiguous_evidence(tmp_path):
    for invalid in ({"reference": ""}, {"authority": ""}, {"scope": "whole-deck"},
                    {"intended_use": PUBLIC_USE}, {"pages": [True]}, {"source_sha256": "bad"},
                    {"reviewed_on": "2025-02-31"}, {"evidence_file": "record.txt"},
                    {"evidence_sha256": "f" * 64}):
        with pytest.raises(ValueError):
            register(tmp_path, {**GRANT, **invalid})
    with pytest.raises(ValueError, match="Overlapping"):
        register(tmp_path, GRANT, GRANT)
    evidence = b"Fixture holder authorizes internal-only demonstration of the named original page."
    (tmp_path / "record.txt").write_bytes(evidence)
    sealed = {**GRANT, "evidence_file": "record.txt", "evidence_sha256": hashlib.sha256(evidence).hexdigest()}
    assert reuse(register(tmp_path, sealed))["demoEvidenceSha256"] == sealed["evidence_sha256"]
    with pytest.raises(ValueError, match="digest mismatch"):
        register(tmp_path, {**sealed, "evidence_sha256": "f" * 64})
    with pytest.raises(ValueError, match="inside"):
        register(tmp_path, {**sealed, "evidence_file": "../record.txt"})

def test_original_owner_footer_requires_the_credited_authority(tmp_path):
    grant = register(tmp_path, {**GRANT, "authority":SOURCE["publisher"]})
    def page(text):
        return {**PAGE, "objects":[{"text":text}]}
    original = page("© 2021 Fixture publisher")
    assert reuse(grant, page=original)["nativeReuse"]
    assert not reuse(None, page=original)["nativeReuse"]
    assert not reuse(register(tmp_path, GRANT), page=original)["nativeReuse"]
    assert not reuse(grant, page=original, intended_use=PUBLIC_USE)["nativeReuse"]
    for notice in ("© 2021 Fixture publisher and partners", "Photo credit: Fixture publisher",
                   "© Fixture publisher. No redistribution.", "© Different publisher"):
        assert not reuse(grant, page=page(notice))["nativeReuse"]
