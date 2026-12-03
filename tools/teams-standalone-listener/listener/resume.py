"""SOAR manual-input resume via pyfsr.

The exact resume shape comes from MANUAL_INPUT_CHANNELS.md (data/ of the
fsr-playbook-framework repo) section 3/6 and pyfsr's
``manual_input.resume`` docstring:

    POST /api/wf/api/workflows/<workflow_id>/wfinput_resume/
    {"input": {...}, "step_id": <int>, "manual_input_id": <int>,
     "step_iri": "/api/3/workflow_steps/<uuid>", "user": <people IRI>}

* ``workflow_id``/``step_id``/``manual_input_id`` all come from the SAME
  card's ``action_id`` ("<workflow>_<input_id>_<step_id>") -- mixing ids
  across runs corrupts both runs (live-verified hazard; see MANUAL_INPUT_CHANNELS.md, fsr-playbook-framework
  repo, section 6).
* ``user``: on an authenticated (integrations HMAC) call the server ignores
  the body ``user`` and attributes the resume to the calling principal
  (live-verified). The responder identity therefore rides the ``input`` keys
  ``responder_aad_object_id`` / ``responder_display_name`` -- those pass
  through verbatim into
  ``vars.steps.<step>.input``. ``user`` defaults to "" (configurable via
  FSR_RESUME_USER for a future aadObjectId -> people-IRI mapping).
* Double-submit: an already-consumed input is rejected server-side with
  "The linked playbook is either no longer active or has already been
  resumed." -- surfaced here as :class:`AlreadyResumedError` so the listener
  can send the connector's "already submitted" reply.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict

from listener.activity import TeamsActivity

ALREADY_RESUMED_MARKERS = (
    "no longer active",
    "already been resumed",
)

ACK_TEXT = "Input submitted successfully"  # connector event_handler.resume_playbook
DEDUP_TEXT = (
    "This input request is already submitted or the relevant playbook is terminated!"
)  # connector PLAYBOOK_RESUME_ERROR_MESSAGE


class AlreadyResumedError(RuntimeError):
    """The manual input was already consumed (server-side double-submit guard)."""


class ResumeRequest(BaseModel):
    """The exact ``wfinput_resume`` wire shape (MANUAL_INPUT_CHANNELS.md 3/6).

    Every field comes from the SAME card's ``action_id``  --  the model makes
    that impossible to get wrong by construction: the caller builds one
    request from one :meth:`TeamsActivity.action_context`, and
    :meth:`~PlaybookResumer.resume` posts ``model_dump()`` verbatim.
    """

    model_config = ConfigDict(extra="forbid")

    workflow_id: int
    step_id: int
    manual_input_id: int
    step_iri: str
    # On an authenticated (integrations HMAC) call the server ignores the
    # body ``user`` and attributes the resume to the calling principal
    # (live-verified). The responder identity therefore rides the ``input``
    # keys ``responder_aad_object_id`` / ``responder_display_name``.
    user: str = ""
    input: dict[str, Any]


class PlaybookResumer:
    """Duck-typed pyfsr client injection: anything with
    ``.manual_input.resume(workflow_id=..., step_iri=..., step_id=...,
    manual_input_id=..., user=..., input=...)`` works; tests pass a fake."""

    def __init__(self, fsr_client, resume_user: str = ""):
        self.fsr_client = fsr_client
        self.resume_user = resume_user

    def resume(self, activity: TeamsActivity) -> None:
        context = activity.action_context
        if context is None or not activity.step_iri:
            raise ValueError(
                f"card value is not a manual-input submit: {activity.value!r}"
            )
        try:
            request = ResumeRequest(
                workflow_id=int(context.workflow_id),
                step_iri=activity.step_iri,
                step_id=int(context.step_id),
                manual_input_id=int(context.input_id),
                user=self.resume_user,
                input=activity.resume_input(),
            )
            self.fsr_client.manual_input.resume(**request.model_dump())
        except Exception as exc:  # noqa: BLE001 - classify, then re-raise
            if any(marker in str(exc).lower() for marker in ALREADY_RESUMED_MARKERS):
                raise AlreadyResumedError(str(exc)) from exc
            raise
