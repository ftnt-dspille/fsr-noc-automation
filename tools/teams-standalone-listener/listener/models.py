"""Pydantic contracts for the sender's two boundaries.

The listener deliberately does NOT validate these shapes by hand in scattered
``if`` checks: the manual-input row (inbound, from the FortiSOAR API) and the
adaptive card (outbound, to Bot Framework) are typed here so drift fails loudly
at the boundary instead of silently mis-delivering a card.

Two divergent philosophies live side by side, on purpose:

* **Inbound FSR rows and outbound cards are strict-ish**: unknown fields are
  ignored (live rows carry plenty we don't model), but the fields we act on
  must have the right type  --  a row whose ``workflow`` is not an int cannot be
  resumed and is skipped with a logged warning, never guessed at.
* **Inbound Teams activities (``listener/activity.py``) stay lenient
  dataclasses**: a missing ``aadObjectId`` there is a *security signal*
  (unauthorized clicker), not a validation error.

Field names deliberately mirror the wire keys (``formType``, ``step_iri``,
``cardId``) so the models read as the contract they are. The card's
``$schema`` is aliased because a field cannot be named ``schema`` here.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

ADAPTIVE_CARD_SCHEMA = "http://adaptivecards.io/schemas/adaptive-card.json"
ADAPTIVE_CARD_VERSION = "1.4"


def _ignore_unknown() -> ConfigDict:
    """Live payloads carry many fields we don't model; ignore, don't reject."""
    return ConfigDict(extra="ignore")


# ------------------------------------------------------------- FSR input row
class ResponseOption(BaseModel):
    """One button on a manual input (``response_mapping.options[]``).

    ``step_iri`` is wired at author time from the step's ``next:``  --  a Manual
    Input step with no next step yields an option without one, and such a run
    cannot be resumed. Live-verified shape.
    """

    model_config = _ignore_unknown()

    option: str | None = None
    step_iri: str | None = None
    primary: bool | None = None

    @property
    def resumable(self) -> bool:
        return bool(self.step_iri)


class ResponseMapping(BaseModel):
    """A manual input's response options (``response_mapping``)."""

    model_config = _ignore_unknown()

    options: list[ResponseOption] = Field(default_factory=list)
    duplicateOption: bool | None = None
    customSuccessMessage: str | None = None


class InputVariable(BaseModel):
    """One collected field (``input.schema.inputVariables[]``).

    ``formType`` drives the Adaptive Card control the shipped connector
    renders (see ``listener.sender.generate_field_blocks``). ``options`` is
    only meaningful for ``dynamicList``.
    """

    model_config = _ignore_unknown()

    name: str
    label: str | None = None
    title: str | None = None
    formType: str | None = None
    # For ``lookup`` this carries the target module name (people, alerts, ...).
    type: str | None = None
    dataType: str | None = None
    required: bool = False
    defaultValue: Any = ""
    # Newer pyfsr emits options: None for non-select fields; tolerate it.
    options: list[str] | None = Field(default_factory=list)
    # picklist/multiselectpicklist: the managed list name the field binds to
    # (``picklist: <name>`` on API-authored steps). ``dataSource`` is the
    # designer's equivalent (a picklists query or a lookup's target module).
    picklist: str | None = None
    dataSource: dict[str, Any] | None = None


class InputSchema(BaseModel):
    """The prompt's form (``input.schema``)."""

    model_config = _ignore_unknown()

    title: str = ""
    description: str = ""
    inputVariables: list[InputVariable] = Field(default_factory=list)


class InputPayload(BaseModel):
    """``input`` on a manual-input row  --  wraps the form schema."""

    model_config = _ignore_unknown()

    schema_: InputSchema | None = Field(default=None, alias="schema")


class ManualInputRow(BaseModel):
    """A pending manual workflow input row from ``/api/wf/api/manual-wf-input/``.

    Only the fields the sender acts on are modeled; everything else
    (``agent_id``, ``owners``, ``timeout_details``, ...) is ignored. The three
    ids are strictly ints  --  that is what makes ``action_id()`` well-formed,
    so a row with a non-numeric id fails validation and is skipped by the
    sender rather than delivered with a broken action id.
    """

    model_config = _ignore_unknown()

    id: int
    workflow: int
    step_id: int
    # The prompt's assignment (a Manual Input step's assign_to): who it is
    # addressed to. A dict or a JSON string; per-row person routing reads it
    # (listener/routing.py). The wire field is `owner_details` (live-verified
    # 8.0.1: assignedToPerson is a list of {"iri", "firstname", "lastname"}
    # objects the engine built from whatever the playbook wrote). Declared
    # here because ignore_unknown would otherwise drop it before the routing
    # decision.
    owner_details: dict | str | None = None
    type: str | None = None
    is_approval: bool = False
    external_channel_list: list[str] = Field(default_factory=list)
    response_mapping: ResponseMapping | None = None
    input: InputPayload | None = None

    def action_id(self) -> str:
        """``<workflow>_<input_id>_<step_id>``  --  the card's click routing key."""
        return f"{self.workflow}_{self.id}_{self.step_id}"

    def is_teams(self, channel_iris: set[str]) -> bool:
        """True when one of the row's External Channel values is in the set."""
        return any(iri in channel_iris for iri in self.external_channel_list)

    def resumable_options(self) -> list[ResponseOption]:
        """Options that can actually resume (every ``step_iri`` present)."""
        if self.response_mapping is None:
            return []
        return [option for option in self.response_mapping.options if option.resumable]

    @property
    def input_schema(self) -> InputSchema | None:
        return self.input.schema_ if self.input else None


# ------------------------------------------------------------- outbound card
class SubmitActionData(BaseModel):
    """What an ``Action.Submit`` button posts back.

    Exactly the three keys the listener's parser reserves
    (``listener.activity.RESERVED_CARD_KEYS``): the branch target, the
    ``<workflow>_<input_id>_<step_id>`` routing key, and our card-map key.
    """

    model_config = _ignore_unknown()

    value: str | None = None
    action_id: str
    cardId: str


class SubmitAction(BaseModel):
    """An Adaptive Card ``Action.Submit`` button."""

    model_config = _ignore_unknown()

    type: Literal["Action.Submit"] = "Action.Submit"
    title: str | None = None
    data: SubmitActionData


class AdaptiveCard(BaseModel):
    """The manual-input card envelope.

    ``body`` stays open (Adaptive Cards are an open schema; the sender builds
    TextBlocks/Input.* dicts per the shipped converter), while the click
    contract  --  ``actions[].data``  --  is fully typed.
    """

    model_config = ConfigDict(populate_by_name=True)

    type: Literal["AdaptiveCard"] = "AdaptiveCard"
    schema_: str = Field(default=ADAPTIVE_CARD_SCHEMA, alias="$schema")
    version: str = ADAPTIVE_CARD_VERSION
    body: list[dict[str, Any]] = Field(default_factory=list)
    actions: list[SubmitAction] = Field(default_factory=list)

    def dump(self) -> dict[str, Any]:
        """The wire dict: aliases on, Nones gone (matches the shipped shape)."""
        return self.model_dump(by_alias=True, exclude_none=True)
