"""Offline tests for the Teams features: @mention, 1:1 chat, thread replies,
card update in place, inbound text commands answered from FortiSOAR.

No network: the Bot Connector session and the pyfsr client are fakes.
"""

from __future__ import annotations

import json
from urllib.parse import unquote

import pytest

from listener import sender
from listener.cardmap import CardMap
from listener.commands import CommandHandler
from listener.dedupe import DedupeStore
from listener.features import (
    HELP_TEXT,
    Command,
    Mention,
    answered_card,
    one_to_one_body,
    parse_command,
    thread_conversation_id,
)
from listener.models import InputSchema, ManualInputRow, ResponseOption
from listener.poller import Listener
from listener.replies import BotConnectorClient
from listener.resume import PlaybookResumer
from receiver.queueing import InMemoryQueueSink
from tests.conftest import CONVERSATION_ID, SERVICE_URL, TENANT_ID, make_activity
from tests.test_resume import FakeFsrClient
from tests.test_sender import ROW_766, TEAMS_IRI


# ---------------------------------------------------------------- fakes
class _Resp:
    def __init__(self, status=200, body=None):
        self.status_code = status
        self.content = b"" if body is None else json.dumps(body).encode()
        self._body = body

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self):
        return self._body


class FakeSession:
    def __init__(self, post_bodies=None):
        self.calls: list[tuple[str, str, dict | None]] = []
        self._post_bodies = list(post_bodies or [])

    def post(self, url, json=None, headers=None, timeout=None):
        self.calls.append(("POST", url, json))
        body = self._post_bodies.pop(0) if self._post_bodies else {"id": "act-new"}
        return _Resp(200, body)

    def put(self, url, json=None, headers=None, timeout=None):
        self.calls.append(("PUT", url, json))
        return _Resp(200, None)

    def delete(self, url, headers=None, timeout=None):
        self.calls.append(("DELETE", url, None))
        return _Resp(200, None)


class FakeTokens:
    def get_token(self):
        return "t"


class FakeReplies:
    def __init__(self, fail_update=False):
        self.replies, self.deletes, self.updates = [], [], []
        self.fail_update = fail_update

    def send_reply(self, service_url, conversation_id, text):
        self.replies.append((conversation_id, text))
        return {}

    def delete_card(self, service_url, conversation_id, activity_id):
        self.deletes.append(activity_id)

    def update_card(self, service_url, conversation_id, activity_id, card):
        if self.fail_update:
            raise RuntimeError("PUT refused")
        self.updates.append((conversation_id, activity_id, card))


class FakeComments:
    def __init__(self):
        self.created = []

    def create(self, content, record=None, **data):
        self.created.append((content, record))
        return {"id": 1}


class FakeIncidents:
    def __init__(self, rows):
        self.rows, self.queries = rows, []

    def list(self, params=None, **kwargs):
        self.queries.append(params)
        return {"hydra:member": self.rows}


class FakeSoar:
    def __init__(self, rows=None):
        self.incidents = FakeIncidents(rows or [])
        self.comments = FakeComments()


INC = {"@id": "/api/3/incidents/abc", "ticketID": "INC-123", "name": "Phish on finance",
       "status": {"itemValue": "Open"}, "severity": {"itemValue": "High"}}


# ---------------------------------------------------------------- features
def test_parse_command_accepts_status_and_ack_with_teams_mention_prefix():
    assert parse_command("<at>FortiSOAR Lab Bot</at> status inc-123") == Command(verb="status", ref="inc-123")
    assert parse_command("ack INC-7").ticket == "INC-7"
    assert parse_command("delete INC-7") is None
    assert parse_command("status") is None
    assert parse_command("") is None
    assert parse_command(None) is None


def test_mention_entity_and_text_block():
    m = Mention(aad_object_id="aad-1", name="Ola On-call")
    assert m.entity() == {"type": "mention", "mentioned": {"id": "8:orgid:aad-1", "name": "Ola On-call"},
                          "text": "<at>Ola On-call</at>"}
    assert "<at>Ola On-call</at>" in m.text_block()["text"]


def test_one_to_one_body_uses_plain_aad_member_and_tenant():
    body = one_to_one_body("aad-1", "bot-app", TENANT_ID).model_dump()
    assert body == {"isGroup": False, "bot": {"id": "28:bot-app"},
                    "members": [{"id": "aad-1"}], "channelData": {"tenant": {"id": TENANT_ID}}}


def test_thread_conversation_id_is_idempotent():
    once = thread_conversation_id(CONVERSATION_ID, "root-1")
    assert once == f"{CONVERSATION_ID};messageid=root-1"
    assert thread_conversation_id(once, "root-2") == f"{CONVERSATION_ID};messageid=root-2"


def test_answered_card_has_no_actions_and_names_the_responder():
    card = answered_card("429099_1000_3644208", "Sim User", {"ack_note": "done"})
    assert card.get("actions", []) == []  # read-only: no buttons
    texts = [b.get("text", "") for b in card["body"]]
    assert texts[0] == "Answered by Sim User"
    assert "ack_note: done" in texts


# ---------------------------------------------------------------- replies
def test_update_card_puts_the_activity_in_place():
    session = FakeSession()
    client = BotConnectorClient(FakeTokens(), session=session)
    client.update_card(SERVICE_URL, CONVERSATION_ID, "act-9", {"type": "AdaptiveCard", "body": []})
    method, url, payload = session.calls[0]
    assert method == "PUT"
    assert url.endswith("/v3/conversations/19%3Asimthread%40thread.tacv2/activities/act-9")
    assert payload["attachments"][0]["contentType"] == "application/vnd.microsoft.card.adaptive"


def test_create_conversation_posts_to_v3_conversations_and_returns_id():
    session = FakeSession(post_bodies=[{"id": "19:1on1@unq.gbl.spaces"}])
    client = BotConnectorClient(FakeTokens(), session=session)
    created = client.create_conversation(SERVICE_URL, one_to_one_body("aad-1", "bot-app", TENANT_ID))
    assert created.id == "19:1on1@unq.gbl.spaces"
    assert session.calls[0][1] == SERVICE_URL.rstrip("/") + "/v3/conversations"


def test_send_card_carries_mention_entities_only_when_given():
    session = FakeSession()
    client = BotConnectorClient(FakeTokens(), session=session)
    client.send_card(SERVICE_URL, CONVERSATION_ID, {"type": "AdaptiveCard", "body": []})
    assert "entities" not in session.calls[-1][2]
    m = Mention(aad_object_id="aad-1", name="Ola")
    client.send_card(SERVICE_URL, CONVERSATION_ID, {"type": "AdaptiveCard", "body": []}, entities=[m.entity()])
    assert session.calls[-1][2]["entities"] == [m.entity()]


# ---------------------------------------------------------------- commands
def test_status_reads_the_typed_records_newer_pyfsr_returns():
    class Typed:
        def model_dump(self, by_alias=False):
            return dict(INC) if by_alias else {"id_iri": INC["@id"], "ticketID": INC["ticketID"]}

    reply = CommandHandler(FakeSoar([Typed()])).run(Command(verb="status", ref="INC-123"), "Alex")
    assert reply.startswith("INC-123: Phish on finance")


def test_status_reports_the_incident_fields():
    soar = FakeSoar([INC])
    reply = CommandHandler(soar).run(Command(verb="status", ref="INC-123"), "Ola")
    assert reply == "INC-123: Phish on finance | status Open | severity High"
    assert soar.incidents.queries[0]["ticketID"] == "INC-123"


def test_status_says_when_the_incident_is_missing():
    assert CommandHandler(FakeSoar([])).run(Command(verb="status", ref="INC-9"), "Ola") == \
        "No incident INC-9 was found."


def test_ack_adds_a_comment_on_the_incident_naming_the_responder():
    soar = FakeSoar([INC])
    reply = CommandHandler(soar).run(Command(verb="ack", ref="INC-123"), "Ola On-call")
    assert reply == "Acknowledged INC-123."
    assert soar.comments.created == [("Acknowledged in Teams by Ola On-call.", "/api/3/incidents/abc")]


# ---------------------------------------------------------------- poller
def _listener(tmp_path, *, replies=None, soar=None, after_answer="update", handler="default", card_map=None):
    sink = InMemoryQueueSink()
    if handler == "default":
        handler = CommandHandler(soar or FakeSoar([INC]))
    listener = Listener(
        sink=sink,
        resumer=PlaybookResumer(FakeFsrClient()),
        replies=replies or FakeReplies(),
        dedupe=DedupeStore(tmp_path / "d.sqlite3"),
        card_map=card_map,
        expected_tenant_id=TENANT_ID,
        command_handler=handler,
        after_answer=after_answer,
    )
    return sink, listener


def _text_activity(text, **overrides):
    raw = make_activity(id="txt-1", text=text, **overrides)
    raw.pop("value")
    return raw


def test_text_command_is_answered_and_never_resumes(tmp_path):
    replies = FakeReplies()
    fsr = FakeFsrClient()
    sink, listener = _listener(tmp_path, replies=replies)
    listener.resumer = PlaybookResumer(fsr)
    sink.put(json.dumps(_text_activity("<at>Bot</at> status INC-123")))
    listener.process_once()
    assert replies.replies == [(CONVERSATION_ID, "INC-123: Phish on finance | status Open | severity High")]
    assert fsr.calls == []
    assert sink.pending_count() == 0


def test_unknown_text_gets_the_help_line(tmp_path):
    replies = FakeReplies()
    sink, listener = _listener(tmp_path, replies=replies)
    sink.put(json.dumps(_text_activity("hello there")))
    listener.process_once()
    assert replies.replies == [(CONVERSATION_ID, HELP_TEXT)]


def test_text_without_a_command_handler_is_ignored_silently(tmp_path):
    replies = FakeReplies()
    sink, listener = _listener(tmp_path, replies=replies, handler=None)
    sink.put(json.dumps(_text_activity("status INC-123")))
    listener.process_once()
    assert replies.replies == []
    assert sink.pending_count() == 0


def test_command_failure_becomes_a_user_visible_reply(tmp_path):
    class Broken(CommandHandler):
        def run(self, command, responder_name):
            raise RuntimeError("SOAR down")

    replies = FakeReplies()
    sink, listener = _listener(tmp_path, replies=replies, handler=Broken(FakeSoar()))
    sink.put(json.dumps(_text_activity("status INC-123")))
    listener.process_once()
    assert "Could not answer 'status INC-123'" in replies.replies[0][1]


def test_answer_updates_the_card_in_place(tmp_path):
    replies = FakeReplies()
    card_map = CardMap(tmp_path / "cards.json")
    card_map.put("card-1", SERVICE_URL, CONVERSATION_ID, "card-act-1")
    sink, listener = _listener(tmp_path, replies=replies, card_map=card_map)
    listener.resumer = PlaybookResumer(FakeFsrClient())
    raw = make_activity()
    raw["value"]["cardId"] = "card-1"
    sink.put(json.dumps(raw))
    listener.process_once()
    assert replies.deletes == []
    conv, act, card = replies.updates[0]
    assert (conv, act) == (CONVERSATION_ID, "card-act-1")
    assert card["body"][0]["text"] == "Answered by Sim Teamside User"


def test_failed_update_falls_back_to_delete(tmp_path):
    replies = FakeReplies(fail_update=True)
    card_map = CardMap(tmp_path / "cards.json")
    card_map.put("card-1", SERVICE_URL, CONVERSATION_ID, "card-act-1")
    sink, listener = _listener(tmp_path, replies=replies, card_map=card_map)
    raw = make_activity()
    raw["value"]["cardId"] = "card-1"
    sink.put(json.dumps(raw))
    listener.process_once()
    assert replies.deletes == ["card-act-1"]
    assert sink.pending_count() == 0


def test_after_answer_delete_mode_deletes_the_card(tmp_path):
    replies = FakeReplies()
    card_map = CardMap(tmp_path / "cards.json")
    card_map.put("card-1", SERVICE_URL, CONVERSATION_ID, "card-act-1")
    sink, listener = _listener(tmp_path, replies=replies, card_map=card_map, after_answer="delete")
    raw = make_activity()
    raw["value"]["cardId"] = "card-1"
    sink.put(json.dumps(raw))
    listener.process_once()
    assert replies.updates == [] and replies.deletes == ["card-act-1"]


def test_after_answer_rejects_unknown_mode(tmp_path):
    with pytest.raises(ValueError):
        _listener(tmp_path, after_answer="replace")


# ---------------------------------------------------------------- sender
def _row(**extra):
    return ManualInputRow.model_validate({**ROW_766, **extra})


def test_card_opens_with_the_mention_when_one_is_given():
    row = _row()
    card = sender.build_card(row.input_schema, row.resumable_options(), row.action_id(), "card-x",
                             mention=Mention(aad_object_id="aad-1", name="Ola"))
    assert card["body"][0]["text"] == "On call: <at>Ola</at>"
    plain = sender.build_card(row.input_schema, row.resumable_options(), row.action_id(), "card-x")
    assert plain["body"][0]["type"] == "TextBlock" and "<at>" not in plain["body"][0]["text"]


class _Fsr:
    def __init__(self, rows, parents=None):
        self.manual_input = type("M", (), {"find": lambda self, **kw: rows})()
        self._parents = parents or {}

    def get(self, path):
        """GET /api/wf/api/workflows/<id>/ -> a record carrying parent_wf."""
        wid = int(path.rstrip("/").rsplit("/", 1)[-1])
        return {"@id": path, "parent_wf": self._parents.get(wid)}


def _store(tmp_path):
    return sender.SentStore(tmp_path / "s.sqlite3")


def test_thread_per_incident_roots_once_then_replies_into_the_thread(tmp_path):
    session = FakeSession(post_bodies=[{"id": "root-1"}, {"id": "reply-1"}])
    replies = BotConnectorClient(FakeTokens(), session=session)
    store = _store(tmp_path)
    cards = CardMap(tmp_path / "cards.json")
    rows = [dict(ROW_766, id=766), dict(ROW_766, id=767, step_id=3666889)]
    opts = sender.DeliveryOptions(thread_per_incident=True)
    n = sender.send_pending(_Fsr(rows), replies, cards, store, {TEAMS_IRI}, SERVICE_URL, CONVERSATION_ID,
                            options=opts)
    assert n == 2
    posted = [c[1] for c in session.calls if c[0] == "POST"]
    assert posted[0].endswith("/activities")
    assert ";messageid=" not in posted[0]
    assert unquote(posted[1]).endswith(";messageid=root-1/activities")  # encoded in the path, decoded by the server


def test_personal_delivery_opens_one_chat_and_reuses_it(tmp_path):
    session = FakeSession(post_bodies=[{"id": "19:1on1"}, {"id": "a1"}, {"id": "a2"}])
    replies = BotConnectorClient(FakeTokens(), session=session)
    store = _store(tmp_path)
    cards = CardMap(tmp_path / "cards.json")
    rows = [dict(ROW_766, id=801), dict(ROW_766, id=802, step_id=3666889)]
    opts = sender.DeliveryOptions(personal_aad_object_id="aad-1", bot_app_id="bot-app", tenant_id=TENANT_ID)
    sender.send_pending(_Fsr(rows), replies, cards, store, {TEAMS_IRI}, SERVICE_URL, CONVERSATION_ID, options=opts)
    posts = [c for c in session.calls if c[0] == "POST"]
    assert posts[0][1].endswith("/v3/conversations")  # the 1:1 create
    assert posts[1][1].endswith("/v3/conversations/19%3A1on1/activities")
    assert posts[2][1].endswith("/v3/conversations/19%3A1on1/activities")
    assert len([p for p in posts if p[1].endswith("/v3/conversations")]) == 1


def test_delivery_options_read_from_env():
    opts = sender.delivery_options_from_env({
        "TEAMS_ONCALL_AAD_OBJECT_ID": "aad-1", "TEAMS_ONCALL_NAME": "Ola",
        "TEAMS_THREAD_PER_INCIDENT": "true", "M365_BOT_CLIENT_ID": "bot-app", "M365_TENANT_ID": TENANT_ID,
    })
    assert opts.mention == Mention(aad_object_id="aad-1", name="Ola")
    assert opts.thread_per_incident is True
    assert opts.bot_app_id == "bot-app" and opts.personal_aad_object_id is None


def test_resume_input_merges_datetime_parts():
    from listener.activity import TeamsActivity

    raw = {
        "id": "a1", "type": "message",
        "value": {"action_id": "wf_1_2", "answer__fsr_date": "2026-11-30",
                  "answer__fsr_time": "02:00", "keep": "x"},
        "from": {"aadObjectId": "oid", "name": "Cara Chen"},
    }
    activity = TeamsActivity.from_raw(raw)
    data = activity.resume_input()
    assert data["answer"] == "2026-11-30 02:00"
    assert "answer__fsr_date" not in data and "answer__fsr_time" not in data
    assert data["keep"] == "x"


def test_child_workflow_input_joins_its_parent_run_thread(tmp_path):
    session = FakeSession(post_bodies=[{"id": "root-1"}, {"id": "reply-1"}])
    replies = BotConnectorClient(FakeTokens(), session=session)
    store = _store(tmp_path)
    cards = CardMap(tmp_path / "cards.json")
    rows = [dict(ROW_766, id=901, workflow=5001), dict(ROW_766, id=902, workflow=5002, step_id=3666889)]
    fsr = _Fsr(rows, parents={5002: 5001})  # 5002 is a child workflow of run 5001
    opts = sender.DeliveryOptions(thread_per_incident=True)
    sender.send_pending(fsr, replies, cards, store, {TEAMS_IRI}, SERVICE_URL, CONVERSATION_ID, options=opts)
    posted = [c[1] for c in session.calls if c[0] == "POST"]
    assert ";messageid=" not in posted[0]  # the parent run's first input roots the thread
    assert unquote(posted[1]).endswith(";messageid=root-1/activities")  # the child input replies into it


def test_card_map_keeps_field_labels_for_the_answered_card(tmp_path):
    from listener.cardmap import CardMap

    cards = CardMap(tmp_path / "cards.json")
    cards.put("card-1", SERVICE_URL, CONVERSATION_ID, "act-1", labels={"answer": "Window start"})
    reloaded = CardMap(tmp_path / "cards.json").get("card-1")
    assert reloaded is not None and reloaded.labels == {"answer": "Window start"}


def test_card_map_picks_up_entries_written_by_another_process(tmp_path):
    from listener.cardmap import CardMap

    reader = CardMap(tmp_path / "cards.json")  # started before the sender wrote anything
    assert reader.get("card-2") is None
    CardMap(tmp_path / "cards.json").put("card-2", SERVICE_URL, CONVERSATION_ID, "act-2", labels={"answer": "Window"})
    got = reader.get("card-2")
    assert got is not None and got.labels == {"answer": "Window"}
