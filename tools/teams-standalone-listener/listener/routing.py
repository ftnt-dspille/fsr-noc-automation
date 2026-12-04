"""Per-row delivery routing: where each pending card actually goes.

The row carries its own audience. A Manual Input step's assignment
(``owner_details`` on the pending row) says who the prompt is addressed to:

* assigned to a **person**  -> the card lands in a 1:1 chat with that person.
  Per-recipient delivery: only that person can answer, and the click
  identifies them.

  Live-verified on 8.0.1: the engine copies whatever ``assignedToPerson``
  value the playbook wrote into the row's ``owners`` array verbatim, and the
  approval inbox matches ``owners`` against the caller's FortiSOAR **user
  IRI** (``/api/3/people/<uuid>``). A bare UPN/email therefore makes the
  prompt invisible to everyone and the run stalls forever -- so the
  approver must be written as a user IRI (or a UUID, which FSR also accepts
  as a person reference). The sender resolves the ref to an AAD object id
  for the 1:1 chat: a UUID directly; a user IRI via the user's email
  (``client.users.get``) then the box's own Teams connector ``get_users``;
  a UPN/email directly through that connector. The sender needs no new
  Graph permission or credential of its own.
* assigned to a **team**, or unassigned -> the configured channel
  conversation, as before.

A row-level assignment wins over the env-configured delivery modes
(``TEAMS_PERSONAL_AAD_OBJECT_ID``, thread-per-incident); the env modes stay
as the box-wide defaults for prompts that carry no assignment.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from typing import Any

logger = logging.getLogger(__name__)

_UUID_RE = re.compile(r"^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$", re.IGNORECASE)
_PEOPLE_IRI_RE = re.compile(r"^/api/3/people/([0-9a-f-]{36})/?$", re.IGNORECASE)


def is_aad_object_id(value: str) -> bool:
    """True when the value is already an AAD object id (a UUID)."""
    return bool(_UUID_RE.match(value or ""))


def people_uuid_from_iri(value: str) -> str | None:
    """The user uuid inside a ``/api/3/people/<uuid>`` IRI, else None."""
    m = _PEOPLE_IRI_RE.match(value or "")
    return m.group(1) if m else None


@dataclass(frozen=True)
class Assignment:
    """Who a pending prompt is addressed to, from its ``owner_details``."""

    person: str = ""
    team: str = ""


def _first_ref(value: Any) -> str:
    """The first person/team reference from a wire value.

    The engine stores ``assignedToPerson`` as a LIST (a string it is given
    is wrapped in one; the UI's own shape is a list of
    ``{"iri": ..., "firstname": ...}`` objects), ``assignedToTeam`` as a
    list of ``{"iri": ..., "teamname": ...}`` objects.
    """
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        for item in value:
            ref = _first_ref(item)
            if ref:
                return ref
        return ""
    if isinstance(value, dict):
        return str(value.get("iri") or value.get("id") or "")
    return ""


def assignment_from_row(row: Any) -> Assignment:
    """Read the assignment off a pending manual-input row.

    The row is a pyfsr ``ManualInput`` record (``BaseRecord``: attribute
    access for every wire field) or a plain dict; the wire field is
    ``owner_details`` and may be a dict or a JSON string. Anything unreadable
    reads as "unassigned" -- routing degrades to the channel, never to a
    dropped card.
    """
    def get(name: str) -> Any:
        if isinstance(row, dict):
            return row.get(name)
        return getattr(row, name, None)

    raw = get("owner_details")
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except (ValueError, TypeError):
            raw = None
    if not isinstance(raw, dict):
        return Assignment()
    return Assignment(
        person=_first_ref(raw.get("assignedToPerson")),
        team=_first_ref(raw.get("assignedToTeam")),
    )


@dataclass(frozen=True)
class RowTarget:
    """Where the row's card lands."""

    conversation_id: str
    label: str  # the log line's target description


@dataclass
class RoutingContext:
    """Everything per-row resolution needs, built once per send pass."""

    default_conversation_id: str
    replies: Any            # BotConnectorClient
    sent: Any               # SentStore (conversation caches)
    service_url: str
    fsr_client: Any | None  # pyfsr client to the box (None -> no resolution)
    routing_connector: str  # the box's Teams connector name
    routing_config: str     # its configuration name
    bot_app_id: str
    tenant_id: str
    person_cache: dict[str, str] = field(default_factory=dict)  # ref -> aad


def _aad_from_upn(ctx: RoutingContext, upn: str) -> tuple[str, str]:
    """UPN/email -> ``(aad_object_id, display_name)`` via the box connector."""
    result = ctx.fsr_client.connectors.execute(
        ctx.routing_connector,
        "get_users",
        config=ctx.routing_config,
        # The box's Teams connector declares `based_on` as a required
        # discriminator (User ID / User Principal Name).
        params={"based_on": "User Principal Name", "id": upn},
    )
    payload = result.data if hasattr(result, "data") and result.data is not None else result
    if not isinstance(payload, dict):
        payload = {}
    aad = str(payload.get("id") or "")
    if not aad:
        raise LookupError(f"get_users returned no id for {upn!r}: {payload!r}")
    return aad, str(payload.get("displayName") or upn)


def resolve_person_aad(ctx: RoutingContext, person_ref: str) -> tuple[str, str]:
    """``(aad_object_id, display_name)`` for a person reference.

    Resolution ladder (live-verified against the box's Teams connector):

    1. A UUID is used as-is -- no lookup.
    2. A ``/api/3/people/<uuid>`` IRI is the box's user reference: the
       user's email comes off their People record, then the email resolves
       through the connector (same account in Entra = same AAD object id).
    3. Anything else (UPN/email) goes straight to the connector.

    Raises ``LookupError`` when the reference cannot be resolved -- the
    caller falls back to the channel, never drops the card.
    """
    if is_aad_object_id(person_ref):
        return person_ref, person_ref
    cached = ctx.person_cache.get(person_ref)
    if cached:
        return cached, person_ref
    if ctx.fsr_client is None or not ctx.routing_connector or not ctx.routing_config:
        raise LookupError(
            f"person {person_ref!r} is not an AAD object id and the box's Teams "
            f"connector is not configured for resolution "
            f"(routing_connector={ctx.routing_connector!r}, routing_config={ctx.routing_config!r})"
        )
    uuid = people_uuid_from_iri(person_ref)
    if uuid is not None:
        users = getattr(ctx.fsr_client, "users", None)
        if users is None:
            raise LookupError(f"pyfsr client has no users API to resolve {person_ref!r}")
        user = users.get(uuid)
        email = str(getattr(user, "email", "") or "")
        if not email:
            raise LookupError(f"user {person_ref!r} has no email to resolve to an AAD account")
        aad, name = _aad_from_upn(ctx, email)
    else:
        aad, name = _aad_from_upn(ctx, person_ref)
    ctx.person_cache[person_ref] = aad
    logger.info("resolved person %s -> %s (%s)", person_ref, aad, name)
    return aad, name


def conversation_for_aad(ctx: RoutingContext, aad: str) -> str:
    """The 1:1 chat with this user, opened once and cached (restart-safe)."""
    existing = ctx.sent.chat_for(aad)
    if existing:
        return existing
    if not ctx.bot_app_id or not ctx.tenant_id:
        raise LookupError("a 1:1 chat needs the bot app id and the tenant id")
    from listener.features import one_to_one_body  # local import: no cycle at module load

    created = ctx.replies.create_conversation(
        ctx.service_url, one_to_one_body(aad, ctx.bot_app_id, ctx.tenant_id)
    )
    ctx.sent.set_chat(aad, created.id)
    return created.id


def resolve_row_target(
    row: Any,
    ctx: RoutingContext,
    fallback: tuple[str, str | None] | None = None,
) -> RowTarget:
    """Pick the conversation for one pending row.

    ``fallback`` is the env-mode outcome (``(conversation_id, label)``) for
    rows without a person assignment -- the caller computes it because the
    env modes (fixed personal chat, thread-per-incident) need the send-pass
    state. A row assigned to a person always wins; any resolution failure
    degrades to ``fallback`` with a warning, never to a dropped card.
    """
    fallback = fallback or (ctx.default_conversation_id, "channel")
    assignment = assignment_from_row(row)
    if not assignment.person:
        return RowTarget(fallback[0], fallback[1])
    try:
        aad, _name = resolve_person_aad(ctx, assignment.person)
        conversation = conversation_for_aad(ctx, aad)
    except Exception as exc:  # noqa: BLE001 - degrade, never drop
        logger.warning(
            "row %s: person assignment %s unusable (%s); falling back to %s",
            getattr(row, "id", "?"), assignment.person, exc, fallback[1],
        )
        return RowTarget(fallback[0], f"{fallback[1]} (person {assignment.person} unresolvable)")
    return RowTarget(conversation, f"1:1 chat with {assignment.person}")
