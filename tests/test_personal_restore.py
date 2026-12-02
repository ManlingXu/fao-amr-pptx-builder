import base64
from pathlib import Path
from types import SimpleNamespace

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from presentation_search.acceptance_evaluation import RELEASE, public_bytes
from presentation_search.native_evaluation import NativeEvaluation
from presentation_search.personal_restore import PersonalRestore, message_bytes, read_receipt
from scripts.personal_restore import issue


def test_restored_offer_carries_actual_spend_and_cannot_replay_after_restart(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY","test-unused")
    key=Ed25519PrivateKey.generate()
    public=tmp_path/"test.pub"
    public.write_bytes(base64.b64encode(key.public_key().public_bytes(
        serialization.Encoding.Raw,serialization.PublicFormat.Raw)))
    release=RELEASE/"receipt.json"
    record=RELEASE/"personal-restore-receipt.json"
    def engine(directory):
        trial=NativeEvaluation(directory/"original.sqlite",release,RELEASE/"integrated-holdouts.json")
        return PersonalRestore(trial,directory/"personal.sqlite",record,public)
    restore=engine(tmp_path)
    operator=SimpleNamespace(session_id="operator")
    ch=restore.challenge(operator)
    carry=read_receipt(record,release)
    proof={"signature":base64.b64encode(key.sign(message_bytes(ch,carry,public_bytes(public)))).decode()}
    assert restore.activate(operator,proof)["personalTrial"]["available"]
    assert not restore.trial.active(operator)
    assert restore.trial.provider.audit()["calls"]==23
    assert restore.trial.provider.audit()["cost_usd"]==0.0355023
    owner=SimpleNamespace(session_id="personal")
    restore.trial.claim(owner)
    assert restore.trial.personal_status(owner)["remainingTurns"]==4
    profile = restore.trial.for_turn(owner, "Prepare a briefing for public health educators.")
    assert (profile.planning_variant, profile.use_visual_cards, profile.max_reasoning_steps) == ("agentic", True, 3)
    assert restore.trial.personal_status(owner)["remainingTurns"] == 4
    assert not restore.activate(operator,proof)["personalTrial"]["available"]
    second=tmp_path/"newboot"
    second.mkdir()
    with pytest.raises(ValueError):
        engine(second).activate(operator,proof)
    with pytest.raises(ValueError,match="confirm"):
        issue(None,Path("unused"),None,None,owner_confirmed_unused=False)
