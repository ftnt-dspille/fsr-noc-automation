"""The sender: watch pending Teams-channel manual inputs and deliver cards.

The native delivery path: the workstation builds the SAME adaptive
card the shipped connector's ``fsr_msteams_schema_converter`` builds and
delivers it straight to Bot Framework REST. The box needs no Teams connector
config, no msteamsbot relay service, no nginx route, no certs  --  the
manual-input framework's own (failing) dispatch attempt stays harmless noise.

Contracts (typed in ``listener/models.py``):

* inbound row   --  ``ManualInputRow``: the pending-input fields we act on;
  rows that fail validation are skipped with a logged warning, never guessed
  at (a non-numeric id cannot form a valid ``action_id`` anyway).
* outbound card  --  ``AdaptiveCard``: ``actions[].data`` carries exactly
  ``value`` (the branch target ``step_iri``), ``action_id``
  (``<workflow>_<input_id>_<step_id>``) and ``cardId`` (design lock #4, our
  card-map key).

Run: ``python -m listener.sender [--once]``. Live sending needs the bot
installed in the target conversation (Teams app uploaded + added); until then
Bot Framework answers 403 and the pending input is simply retried later.
"""

from __future__ import annotations

import argparse
import logging
import os
import sqlite3
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from pydantic import ValidationError

from common.envtools import load_default_env

load_default_env()

from listener.cardmap import CardMap  # noqa: E402
from listener.fsr_client import import_pyfsr  # noqa: E402
from listener.models import (  # noqa: E402
    AdaptiveCard,
    InputSchema,
    InputVariable,
    ManualInputRow,
    ResponseOption,
    SubmitAction,
    SubmitActionData,
)
from listener.features import Mention, one_to_one_body, thread_conversation_id  # noqa: E402
from listener.replies import BotConnectorClient  # noqa: E402
from listener.routing import RoutingContext, resolve_row_target  # noqa: E402
from listener.token import ReplyTokenProvider  # noqa: E402

logger = logging.getLogger("listener.sender")

TEXT_FORM_TYPES = ("filehash", "domain", "ipv4", "ipv6", "text", "phone")
DEFAULT_SERVICE_URL = "https://smba.trafficmanager.net/amer/"


# ---------------------------------------------------------------- card builder
def _text_block(label: str) -> dict[str, Any]:
    return {"type": "TextBlock", "text": label, "size": "small", "wrap": True, "weight": "bolder", "style": "heading"}


def _text_input(variable: InputVariable, **extra: Any) -> dict[str, Any]:
    block = {
        "type": "Input.Text",
        "placeholder": "Write something",
        "value": variable.defaultValue if variable.defaultValue else "",
        "id": variable.name,
        "isRequired": variable.required,
        "errorMessage": "This field is required.",
    }
    block.update(extra)
    return block


def _label(variable: InputVariable) -> str:
    label = variable.label or ""
    if variable.required:
        label = label + " *(required)"  # the shipped converter's exact marker
    return label


def _default_item_values(default_value: Any) -> list[str]:
    """The itemValue(s) a default carries: a plain string, a picklist item
    object (``itemValue`` key), or a list of either (multiselectpicklist)."""
    if default_value is None or default_value == "":
        return []
    if isinstance(default_value, str):
        return [default_value]
    if isinstance(default_value, dict):
        value = default_value.get("itemValue")
        return [value] if isinstance(value, str) and value else []
    if isinstance(default_value, list):
        out: list[str] = []
        for item in default_value:
            out.extend(_default_item_values(item))
        return out
    return []


def generate_field_blocks(variable: InputVariable, sources: Any = None) -> list[dict[str, Any]]:
    """Port of the shipped converter's ``generate_msteams_adaptive_cards_schema``.

    ``sources`` (a ``form_options.OptionSources``) fetches the choices for
    picklist/lookup fields off the box so they render as real dropdowns;
    without it -- or when the fetch yields nothing -- those fields still
    render as answerable free-text fallbacks.

    Unknown form types render nothing (the shipped behavior), so a card never
    silently becomes a different form than the product would show.
    """
    form_type = variable.formType
    label = _label(variable)
    wire = variable.model_dump()  # the resolver helpers read wire dicts
    if form_type in ("picklist", "multiselectpicklist"):
        items: list[dict[str, Any]] = []
        if sources is not None:
            from listener.form_options import picklist_name_from_variable
            list_name = picklist_name_from_variable(wire)
            if list_name:
                try:
                    items = sources.picklist(list_name) or []
                except Exception:
                    items = []
        if items:
            values = [item["value"] for item in items]
            defaults = [d for d in _default_item_values(variable.defaultValue) if d in values]
            if form_type == "multiselectpicklist":
                # isMultiSelect with NO value: the Bot Framework activity
                # endpoint rejects a ChoiceSet value that is a list (400
                # BadSyntax), so no preselection. The submitted value still
                # arrives as a list, which resume forwards verbatim.
                field = {"type": "Input.ChoiceSet", "id": variable.name, "choices": items,
                         "isMultiSelect": True,
                         "isRequired": variable.required, "errorMessage": "This field is required."}
            else:
                field = {"type": "Input.ChoiceSet", "id": variable.name, "choices": items,
                         "value": defaults[0] if defaults else "select",
                         "isRequired": variable.required, "errorMessage": "This field is required."}
            return [_text_block(label), field]
        placeholder = "Option value (choices unavailable)"
        if variable.picklist:
            placeholder += " for " + variable.picklist
        return [_text_block(label),
                _text_input(variable, placeholder=placeholder)]
    if form_type == "lookup":
        choices: list[dict[str, Any]] = []
        total: int | None = None
        module: str | None = None
        if sources is not None:
            from listener.form_options import lookup_module_from_variable
            module = lookup_module_from_variable(wire)
            if module:
                try:
                    choices, total = sources.records(module)
                except Exception:
                    choices, total = [], None
        if choices and total is not None and total <= len(choices):
            return [_text_block(label),
                    {"type": "Input.ChoiceSet", "id": variable.name, "choices": choices,
                     "value": "select", "isRequired": variable.required,
                     "errorMessage": "This field is required."}]
        placeholder = "Record IRI, e.g. /api/3/%s/<uuid>" % (module or "record")
        return [_text_block(label),
                _text_input(variable, placeholder=placeholder)]
    if form_type == "password":
        return [_text_block(label),
                _text_input(variable, isPassword=True, placeholder="Enter value")]
    if form_type in ("richtext", "html"):
        return [_text_block(label),
                _text_input(variable, isMultiline=True, style="text", placeholder="Enter text")]
    if form_type in TEXT_FORM_TYPES:
        return [_text_block(label), _text_input(variable)]
    if form_type in ("integer", "decimal"):
        return [
            _text_block(label),
            {"type": "Input.Number", "placeholder": "Enter Integer", "value": variable.defaultValue,
             "id": variable.name, "isRequired": variable.required,
             "errorMessage": "This field is required."},
        ]
    if form_type == "textarea":
        return [
            _text_block(label),
            {"type": "Input.Text", "id": variable.name, "placeholder": "Enter text", "isMultiline": True,
             "style": "text", "value": variable.defaultValue if variable.defaultValue else "",
             "isRequired": variable.required, "errorMessage": "This field is required."},
        ]
    if form_type == "email":
        return [_text_block(label), _text_input(variable, inputType="email")]
    if form_type == "url":
        return [_text_block(label), _text_input(variable, inputType="url")]
    if form_type == "dynamicList":
        return [
            _text_block(label),
            {"type": "Input.ChoiceSet", "id": variable.name,
             "choices": [{"title": item, "value": item} for item in variable.options],
             "value": "select", "isRequired": variable.required,
             "errorMessage": "This field is required."},
        ]
    if form_type == "datetime":
        return [
            _text_block(label),
            {"type": "ColumnSet", "columns": [
                {"type": "Column", "width": "stretch", "items": [
                    {"type": "Input.Date", "title": "Select Date", "id": variable.name + "__fsr_date",
                     "isRequired": variable.required, "errorMessage": "This field is required."}]},
                {"type": "Column", "width": "stretch", "items": [
                    {"type": "Input.Time", "title": "Select Time", "id": variable.name + "__fsr_time",
                     "placeholder": "Select Time", "isRequired": variable.required,
                     "errorMessage": "This field is required."}]},
            ]},
        ]
    if form_type == "date":
        return [
            _text_block(label),
            {"type": "Input.Date", "id": variable.name + "__fsr_date", "title": "Select Date",
             "isRequired": variable.required, "errorMessage": "This field is required."},
        ]
    if form_type == "checkbox":
        return [
            {"type": "Input.Toggle", "id": variable.name, "title": label,
             "valueOn": "true", "valueOff": "false", "isRequired": variable.required,
             "errorMessage": "This field is required."},
        ]
    return []


def build_card(
    schema: InputSchema,
    options: list[ResponseOption],
    action_id: str,
    card_id: str,
    mention: Mention | None = None,
    sources: Any = None,
) -> dict[str, Any]:
    """Build the shipped card shape + our ``cardId`` in every button's data.

    With ``mention`` the card opens with an @mention of the on-call user.
    ``sources`` (a ``form_options.OptionSources``) enables real dropdowns for
    picklist/lookup fields; without it they render as free-text fallbacks.
    """
    body: list[dict[str, Any]] = []
    if mention is not None:
        body.append(mention.text_block())
    body.append({"type": "TextBlock",
                 "text": "**" + schema.title + "**" + "\n\n" + schema.description,
                 "wrap": True})
    card = AdaptiveCard(body=body)
    for variable in schema.inputVariables:
        card.body.extend(generate_field_blocks(variable, sources))  # empty lists add nothing
    for option in options:
        card.actions.append(SubmitAction(
            title=option.option,
            data=SubmitActionData(value=option.step_iri, action_id=action_id, cardId=card_id),
        ))
    return card.dump()


# ------------------------------------------------------------------ sent store
class SentStore:
    """Which manual inputs this sender already delivered (restart-safe)."""

    def __init__(self, path: str | Any):
        import pathlib

        self.path = pathlib.Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(self.path), check_same_thread=False)
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS sent_inputs (
                manual_input_id INTEGER PRIMARY KEY,
                card_id         TEXT NOT NULL,
                activity_id     TEXT NOT NULL,
                conversation_id TEXT NOT NULL,
                sent_at         TEXT NOT NULL
            )
            """
        )
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS threads (
                thread_key       TEXT PRIMARY KEY,
                root_activity_id TEXT NOT NULL,
                conversation_id  TEXT NOT NULL
            )
            """
        )
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS chats (
                aad_object_id   TEXT PRIMARY KEY,
                conversation_id TEXT NOT NULL
            )
            """
        )
        self._conn.commit()

    def thread_root(self, thread_key: str) -> tuple[str, str] | None:
        row = self._conn.execute(
            "SELECT root_activity_id, conversation_id FROM threads WHERE thread_key = ?", (thread_key,)
        ).fetchone()
        return (row[0], row[1]) if row else None

    def set_thread_root(self, thread_key: str, root_activity_id: str, conversation_id: str) -> None:
        self._conn.execute(
            "INSERT OR REPLACE INTO threads VALUES (?, ?, ?)", (thread_key, root_activity_id, conversation_id)
        )
        self._conn.commit()

    def chat_for(self, aad_object_id: str) -> str | None:
        row = self._conn.execute(
            "SELECT conversation_id FROM chats WHERE aad_object_id = ?", (aad_object_id,)
        ).fetchone()
        return row[0] if row else None

    def set_chat(self, aad_object_id: str, conversation_id: str) -> None:
        self._conn.execute("INSERT OR REPLACE INTO chats VALUES (?, ?)", (aad_object_id, conversation_id))
        self._conn.commit()

    def sent(self, manual_input_id: int) -> bool:
        row = self._conn.execute(
            "SELECT 1 FROM sent_inputs WHERE manual_input_id = ?", (manual_input_id,)
        ).fetchone()
        return row is not None

    def mark(self, manual_input_id: int, card_id: str, activity_id: str, conversation_id: str) -> None:
        self._conn.execute(
            "INSERT OR REPLACE INTO sent_inputs VALUES (?, ?, ?, ?, ?)",
            (manual_input_id, card_id, activity_id, conversation_id,
             datetime.now(timezone.utc).isoformat()),
        )
        self._conn.commit()


# ------------------------------------------------------------------ the sender
@dataclass(frozen=True)
class DeliveryOptions:
    """Optional delivery shapes; the defaults are the plain channel card."""

    mention: Mention | None = None          # @mention the on-call user in the card
    thread_per_incident: bool = False       # first card roots a thread; the rest reply into it
    personal_aad_object_id: str | None = None  # deliver to a 1:1 chat with this user
    bot_app_id: str = ""                    # needed to open a 1:1 chat
    tenant_id: str = ""                     # needed to open a 1:1 chat
    # Per-row person resolution (assignedToPerson on the pending row): the box's
    # Teams connector used for UPN/email -> AAD object id lookups.
    routing_connector: str = "microsoft-teams-v2"
    routing_config: str = "M365 Lab"



def _parent_id(value: Any) -> int | None:
    """``parent_wf`` is an IRI (``/api/wf/api/workflows/<id>/``), an int, or empty."""
    if value in (None, "", 0):
        return None
    text = str(value).rstrip("/").rsplit("/", 1)[-1]
    return int(text) if text.isdigit() else None


def _root_workflow(fsr_client: Any, workflow_id: int, parents: dict[int, int]) -> int:
    """Walk ``parent_wf`` up to the top-level run (cached per send pass)."""
    current = workflow_id
    seen: set[int] = set()
    while current not in seen:
        seen.add(current)
        if current not in parents:
            record = fsr_client.get(f"/api/wf/api/workflows/{current}/") or {}
            parents[current] = _parent_id(record.get("parent_wf")) or current
        if parents[current] == current:
            return current
        current = parents[current]
    return current

def send_pending(
    fsr_client: Any,
    replies: BotConnectorClient,
    card_map: CardMap,
    sent: SentStore,
    channel_iris: set[str],
    service_url: str,
    conversation_id: str,
    options: DeliveryOptions | None = None,
) -> int:
    """Deliver every not-yet-sent Teams-channel pending input; returns the count."""
    opts = options or DeliveryOptions()
    rows = fsr_client.manual_input.find()
    # Newer pyfsr returns typed ManualInput models; ManualInputRow validates from dicts.
    # model_dump() uses field names, so remap the one aliased field (schema_ -> schema).
    dumped = []
    for r in rows:
        d = r.model_dump() if hasattr(r, "model_dump") else r
        if isinstance(d, dict):
            inp = d.get("input")
            if isinstance(inp, dict) and "schema_" in inp and "schema" not in inp:
                inp["schema"] = inp.pop("schema_")
        dumped.append(d)
    rows = dumped
    parents: dict[int, int] = {}  # workflow id -> parent workflow id (None-free cache)
    # One fetch layer per pass: the picklist bulk load is cached in it, so a
    # batch of cards with picklist fields costs two box calls, not 2xN.
    from listener.form_options import OptionSources
    sources = OptionSources(fsr_client)
    routing_ctx = RoutingContext(
        default_conversation_id=conversation_id,
        replies=replies,
        sent=sent,
        service_url=service_url,
        fsr_client=fsr_client,
        routing_connector=opts.routing_connector,
        routing_config=opts.routing_config,
        bot_app_id=opts.bot_app_id,
        tenant_id=opts.tenant_id,
    )
    delivered = 0
    for raw in rows:
        try:
            row = ManualInputRow.model_validate(raw)
        except ValidationError as exc:
            logger.warning("skipping unparseable manual-input row %r: %s",
                           (raw or {}).get("id") if isinstance(raw, dict) else raw,
                           exc.errors()[0])
            continue
        if sent.sent(row.id):
            continue
        if not row.is_teams(channel_iris):
            continue
        options = row.resumable_options()
        schema = row.input_schema
        if not options or schema is None:
            logger.warning(
                "input %s is not deliverable (resumable options=%d, schema=%s); skipping",
                row.id, len(options), "present" if schema else "missing",
            )
            continue
        action_id = row.action_id()
        card_id = f"card-{action_id}"  # unique per input, stable on retry
        card = build_card(schema, options, action_id, card_id,
                          mention=opts.mention, sources=sources)

        # Env-configured delivery modes are the box-wide defaults; a row-level
        # person assignment (owner_details.assignedToPerson) wins over them.
        thread_key = None
        fallback_target, fallback_label = conversation_id, "channel"
        if opts.personal_aad_object_id:
            fallback_target = _personal_conversation(replies, sent, service_url, opts)
            fallback_label = "personal 1:1 chat"
        elif opts.thread_per_incident:
            # One thread per top-level run: a child-workflow input joins its parent's thread.
            root_run = _root_workflow(fsr_client, row.workflow, parents)
            thread_key = f"run-{root_run}"
            root = sent.thread_root(thread_key)
            if root is not None:
                fallback_target = thread_conversation_id(root[1], root[0])
                fallback_label = "incident thread"
        row_target = resolve_row_target(row, routing_ctx, (fallback_target, fallback_label))
        target = row_target.conversation_id
        entities = (
            [opts.mention.entity()]
            if opts.mention is not None and not row_target.label.startswith("1:1")
            else None
        )

        sent_activity = replies.send_card(service_url, target, card, entities=entities)
        if not sent_activity.id:
            raise RuntimeError(f"card send for input {row.id} returned an empty activity id")
        card_map.put(card_id, service_url, target, sent_activity.id,
                     labels={v.name: (schema.title or v.label or v.name) for v in schema.inputVariables})
        sent.mark(row.id, card_id, sent_activity.id, target)
        if thread_key is not None and sent.thread_root(thread_key) is None:
            sent.set_thread_root(thread_key, sent_activity.id, conversation_id)
        delivered += 1
        logger.info(
            "delivered input %s as card %s (activity %s) to %s",
            row.id, card_id, sent_activity.id, target,
        )
    return delivered


def _personal_conversation(replies: BotConnectorClient, sent: SentStore, service_url: str,
                           opts: DeliveryOptions) -> str:
    """The 1:1 chat with the on-call user, opened once and cached."""
    aad = opts.personal_aad_object_id or ""
    existing = sent.chat_for(aad)
    if existing:
        return existing
    if not opts.bot_app_id or not opts.tenant_id:
        raise RuntimeError("a 1:1 chat needs the bot app id and the tenant id")
    created = replies.create_conversation(service_url, one_to_one_body(aad, opts.bot_app_id, opts.tenant_id))
    sent.set_chat(aad, created.id)
    return created.id


def build_components(env: dict[str, str] | None = None):
    env = env if env is not None else os.environ
    tenant_id = env.get("M365_TENANT_ID", "")
    client_id = env.get("M365_BOT_CLIENT_ID", "")
    client_secret = env.get("M365_BOT_CLIENT_SECRET", "")
    conversation_id = env.get("TEAMS_TARGET_CONVERSATION_ID", "")
    service_url = env.get("TEAMS_SERVICE_URL", DEFAULT_SERVICE_URL)
    channel_iris = {
        iri.strip() for iri in env.get("TEAMS_EXTERNAL_CHANNEL_IRIS", "").split(",") if iri.strip()
    }
    missing = [
        name for name, value in (
            ("M365_TENANT_ID", tenant_id), ("M365_BOT_CLIENT_ID", client_id),
            ("M365_BOT_CLIENT_SECRET", client_secret), ("TEAMS_TARGET_CONVERSATION_ID", conversation_id),
        ) if not value
    ]
    if missing:
        raise SystemExit(f"missing env: {', '.join(missing)}")
    if not channel_iris:
        raise SystemExit("missing env: TEAMS_EXTERNAL_CHANNEL_IRIS (the External Channel picklist value IRI for Microsoft Teams)")

    pyfsr = import_pyfsr()
    from pyfsr.instances import InstanceRegistry  # noqa: PLC0415

    fsr_client = InstanceRegistry.load().client(env.get("FSR_INSTANCE") or None)
    replies = BotConnectorClient(ReplyTokenProvider(tenant_id, client_id, client_secret))
    card_map = CardMap(env.get("TEAMS_CARD_MAP_FILE", "teams_card_map.json"))
    sent = SentStore(env.get("TEAMS_SENDER_DB", "teams_sender_state.sqlite3"))
    return fsr_client, replies, card_map, sent, channel_iris, service_url, conversation_id


def delivery_options_from_env(env: dict[str, str] | None = None) -> DeliveryOptions:
    """TEAMS_ONCALL_* (@mention), TEAMS_THREAD_PER_INCIDENT, TEAMS_PERSONAL_AAD_OBJECT_ID (1:1 chat),
    TEAMS_ROUTING_* (the box connector that resolves row-level person assignments)."""
    env = env if env is not None else os.environ
    mention = None
    if env.get("TEAMS_ONCALL_AAD_OBJECT_ID"):
        mention = Mention(aad_object_id=env["TEAMS_ONCALL_AAD_OBJECT_ID"],
                          name=env.get("TEAMS_ONCALL_NAME") or "On-call")
    return DeliveryOptions(
        mention=mention,
        thread_per_incident=env.get("TEAMS_THREAD_PER_INCIDENT", "").lower() in ("1", "true", "yes"),
        personal_aad_object_id=env.get("TEAMS_PERSONAL_AAD_OBJECT_ID") or None,
        bot_app_id=env.get("M365_BOT_APP_ID") or env.get("M365_BOT_CLIENT_ID", ""),
        tenant_id=env.get("M365_TENANT_ID", ""),
        routing_connector=env.get("TEAMS_ROUTING_CONNECTOR", "microsoft-teams-v2"),
        routing_config=env.get("TEAMS_ROUTING_CONFIG", "M365 Lab"),
    )


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else "")
    parser.add_argument("--once", action="store_true", help="deliver once and exit")
    args = parser.parse_args(argv)

    fsr_client, replies, card_map, sent, channel_iris, service_url, conversation_id = build_components()
    logger.info(
        "sender watching pending Teams-channel inputs -> conversation %s (serviceUrl %s)",
        conversation_id, service_url,
    )
    options = delivery_options_from_env()
    if args.once:
        count = send_pending(fsr_client, replies, card_map, sent, channel_iris, service_url, conversation_id,
                             options=options)
        logger.info("delivered %d card(s)", count)
        return 0
    interval = float(os.environ.get("TEAMS_SENDER_POLL_INTERVAL", "20"))
    while True:
        try:
            send_pending(fsr_client, replies, card_map, sent, channel_iris, service_url, conversation_id,
                         options=options)
        except Exception:  # noqa: BLE001 - the loop must survive transient failures
            logger.exception("send cycle failed; retrying next interval")
        time.sleep(interval)


if __name__ == "__main__":
    sys.exit(main())
