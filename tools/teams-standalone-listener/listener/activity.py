"""Parsed Teams activity + identity rules (pydantic-typed).

Identity key (design lock #3): ``(channelData.tenant.id, from.aadObjectId)``.
``from.id`` is a bot-scoped ``29:...`` id -- unusable. A missing
``aadObjectId`` means an unauthorized clicker (no fallback). Activities whose
tenant is not ours are rejected before any resume.

Typing philosophy (deliberately different from the sender's models): inbound
activities are parsed TOLERANTLY. Every field except ``raw``/``id``/``type``
is optional, and unknown members are ignored -- a missing ``aadObjectId`` is
a *security signal* (:meth:`identity_is_acceptable` returns False), never a
validation crash. Strictness lives at the boundaries we author
(``listener.models``, ``resume.ResumeRequest``), not at the wire.

The card-submit ``value`` is the Adaptive Card ``Action.Submit`` data built by
the connector's ``fsr_msteams_schema_converter``: the form fields plus
``{"value": <step_iri>, "action_id": "<workflow>_<input_id>_<step_id>"}``
(MANUAL_INPUT_CHANNELS.md, fsr-playbook-framework repo, section 4). Our own
sender additionally embeds
``cardId`` (design lock #4) so the listener can resolve the exact card to
delete via the card map file.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

RESERVED_CARD_KEYS = ("value", "action_id", "cardId")


class ActionContext(BaseModel):
    """The three ids split out of a card's ``action_id`` routing key."""

    model_config = ConfigDict(extra="ignore")

    workflow_id: str
    input_id: str
    step_id: str


class TeamsActivity(BaseModel):
    """One inbound Bot Framework activity, parsed for the resume decision."""

    model_config = ConfigDict(extra="ignore")

    raw: dict[str, Any]
    id: str
    type: str
    channel_id: str | None = None
    service_url: str | None = None
    conversation_id: str | None = None
    tenant_id: str | None = None
    aad_object_id: str | None = None
    display_name: str | None = None
    reply_to_id: str | None = None
    text: str | None = None
    value: dict[str, Any] = Field(default_factory=dict)

    @classmethod
    def from_raw(cls, raw: dict[str, Any]) -> "TeamsActivity":
        sender = raw.get("from") or {}
        channel_data = raw.get("channelData") or {}
        tenant = channel_data.get("tenant") or {}
        value = raw.get("value")
        return cls(
            raw=raw,
            id=str(raw.get("id") or ""),
            type=str(raw.get("type") or ""),
            channel_id=raw.get("channelId"),
            service_url=raw.get("serviceUrl"),
            conversation_id=(raw.get("conversation") or {}).get("id"),
            tenant_id=tenant.get("id"),
            aad_object_id=sender.get("aadObjectId"),
            display_name=sender.get("name"),
            reply_to_id=raw.get("replyToId"),
            text=raw.get("text") if isinstance(raw.get("text"), str) else None,
            value=value if isinstance(value, dict) else {},
        )

    @property
    def card_id(self) -> str | None:
        card_id = self.value.get("cardId")
        return str(card_id) if card_id else None

    @property
    def action_context(self) -> ActionContext | None:
        """Split ``action_id`` = "<workflow>_<input_id>_<step_id>"."""
        action_id = self.value.get("action_id")
        if not action_id:
            return None
        parts = str(action_id).split("_")
        if len(parts) != 3:
            return None
        return ActionContext(workflow_id=parts[0], input_id=parts[1], step_id=parts[2])

    @property
    def step_iri(self) -> str | None:
        value = self.value.get("value")
        return str(value) if value else None

    def resume_input(self) -> dict[str, Any]:
        """Card values minus the routing keys, PLUS the responder identity keys.

        Keys beyond the step's inputVariables pass through verbatim into
        ``vars.steps.<step>.input`` (live-verified on 8.0.1; see
        MANUAL_INPUT_CHANNELS.md, fsr-playbook-framework repo, section 6) --
        this is the documented seam that carries the responder identity into
        the playbook: ``responder_aad_object_id`` /
        ``responder_display_name``.
        """
        input_data = {k: v for k, v in self.value.items() if k not in RESERVED_CARD_KEYS}
        input_data = _merge_datetime_parts(input_data)
        input_data["responder_aad_object_id"] = self.aad_object_id
        input_data["responder_display_name"] = self.display_name
        return input_data

    def identity_is_acceptable(self, expected_tenant_id: str) -> bool:
        """Missing aadObjectId or wrong tenant => reject, no resume (lock #3)."""
        if not self.tenant_id or not self.aad_object_id:
            return False
        return self.tenant_id == expected_tenant_id

    @property
    def dedupe_key(self) -> tuple[str, str]:
        """Dedupe on activity.id (+ conversation.id) -- design lock #1."""
        return (self.conversation_id or "", self.id)


DATE_SUFFIX = "__fsr_date"
TIME_SUFFIX = "__fsr_time"


def _merge_datetime_parts(values: dict[str, Any]) -> dict[str, Any]:
    """Fold a datetime card's ``<name>__fsr_date`` + ``<name>__fsr_time`` into ``<name>``.

    The sender splits a datetime input into an Input.Date and an Input.Time so the
    Teams picker shows both. The playbook's variable is ``<name>``, so the pair is
    rejoined as ``YYYY-MM-DD HH:MM`` here; a lone date or time is left as sent.
    """
    out = dict(values)
    for key in list(values):
        if not key.endswith(DATE_SUFFIX):
            continue
        base = key[: -len(DATE_SUFFIX)]
        time_key = base + TIME_SUFFIX
        if time_key not in values:
            continue
        date_value = str(values[key] or "").strip()
        time_value = str(values[time_key] or "").strip()
        out.pop(key, None)
        out.pop(time_key, None)
        out[base] = f"{date_value} {time_value}".strip()
    return out
