"""Resume call shape vs MANUAL_INPUT_CHANNELS.md, with the responder
identity keys -- the fixture is a replayed real card click."""

from __future__ import annotations

import pytest

from listener.activity import TeamsActivity
from listener.resume import ACK_TEXT, DEDUP_TEXT, AlreadyResumedError, PlaybookResumer
from tests.conftest import make_activity


class FakeFsrClient:
    def __init__(self, error: Exception | None = None):
        self.calls: list[dict] = []
        self.error = error

        manual_input = self

        class _ManualInput:
            @staticmethod
            def resume(**kwargs):
                manual_input.calls.append(kwargs)
                if manual_input.error is not None:
                    raise manual_input.error
                return {"task_id": "42", "message": "resumed"}

        self.manual_input = _ManualInput()


def test_resume_call_shape_matches_manual_input_channels_doc():
    fsr = FakeFsrClient()
    resumer = PlaybookResumer(fsr)
    activity = TeamsActivity.from_raw(make_activity())

    resumer.resume(activity)

    (call,) = fsr.calls
    # action_id = "<workflow>_<input_id>_<step_id>" -> 429099_1000_3644208
    assert call["workflow_id"] == 429099
    assert call["manual_input_id"] == 1000
    assert call["step_id"] == 3644208
    assert call["step_iri"] == "/api/3/workflow_steps/77777777-7777-7777-7777-777777777777"
    # `user` is inert on authenticated calls (live-verified); identity of
    # record rides the input keys:
    assert call["user"] == ""


def test_responder_identity_keys_land_in_the_input():
    fsr = FakeFsrClient()
    PlaybookResumer(fsr).resume(TeamsActivity.from_raw(make_activity()))

    (call,) = fsr.calls
    input_data = call["input"]
    # The documented identity key (MANUAL_INPUT_CHANNELS.md section 6):
    assert input_data["responder_aad_object_id"] == "aad-object-sim-0001"
    assert input_data["responder_display_name"] == "Sim Teamside User"
    # The submitted form values survive:
    assert input_data["probe_value"] == "simulated-click"
    assert input_data["severity"] == "High"
    # Routing keys are stripped from the input:
    for reserved in ("value", "action_id", "cardId"):
        assert reserved not in input_data


def test_cardid_is_stripped_but_does_not_break_resume():
    fsr = FakeFsrClient()
    activity = TeamsActivity.from_raw(make_activity(value={
        "probe_value": "v",
        "cardId": "card-uuid-1",
        "value": "/api/3/workflow_steps/x",
        "action_id": "1_2_3",
    }))
    PlaybookResumer(fsr).resume(activity)
    (call,) = fsr.calls
    assert call["workflow_id"] == 1 and call["manual_input_id"] == 2 and call["step_id"] == 3
    assert "cardId" not in call["input"]


def test_already_resumed_error_is_classified():
    fsr = FakeFsrClient(
        error=RuntimeError(
            "APIError: The linked playbook is either no longer active or has "
            "already been resumed."
        )
    )
    with pytest.raises(AlreadyResumedError):
        PlaybookResumer(fsr).resume(TeamsActivity.from_raw(make_activity()))
    assert len(fsr.calls) == 1  # the resume was attempted


def test_other_errors_propagate_unchanged():
    fsr = FakeFsrClient(error=RuntimeError("connection reset"))
    with pytest.raises(RuntimeError, match="connection reset"):
        PlaybookResumer(fsr).resume(TeamsActivity.from_raw(make_activity()))


def test_non_card_activity_is_rejected_locally():
    fsr = FakeFsrClient()
    activity = TeamsActivity.from_raw(make_activity(value=None))
    with pytest.raises(ValueError):
        PlaybookResumer(fsr).resume(activity)
    assert fsr.calls == []


def test_connector_reply_texts_are_exact():
    # Strings come straight from the shipped connector.
    assert ACK_TEXT == "Input submitted successfully"
    assert DEDUP_TEXT == (
        "This input request is already submitted or the relevant playbook is terminated!"
    )
