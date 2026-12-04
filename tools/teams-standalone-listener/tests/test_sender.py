"""Offline tests for the listener-side sender (delivery decision "A").

The card fixture is the REAL pending input 766 (run 432013 on the lab box):
title "M365 listener test", one text field ``ack_note``, one primary button
"Acknowledge" whose ``step_iri`` is the branch target.
"""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from listener import sender
from listener.cardmap import CardMap
from listener.models import ADAPTIVE_CARD_SCHEMA, InputSchema, InputVariable, ManualInputRow, ResponseOption
from listener.replies import BotConnectorClient
from listener.token import ReplyTokenProvider
from listener.activity import RESERVED_CARD_KEYS

TEAMS_IRI = "/api/3/picklists/99999999-9999-9999-9999-999999999999"
OTHER_IRI = "/api/3/picklists/00000000-0000-0000-0000-000000000000"

STEP_IRI = "/api/3/workflow_steps/88888888-8888-8888-8888-888888888888"

ROW_766 = {
    "id": 766,
    "workflow": 432013,
    "step_id": 3666888,
    "type": "InputBased",
    "is_approval": False,
    "external_channel_list": [TEAMS_IRI],
    "record": "",
    "response_mapping": {
        "options": [{"option": "Acknowledge", "primary": True, "step_iri": STEP_IRI}],
        "duplicateOption": False,
    },
    "input": {
        "schema": {
            "title": "M365 listener test",
            "description": "Acknowledge the M365 listener lab prompt.",
            "inputVariables": [
                {"name": "ack_note", "type": "string", "label": "Ack note", "title": "Text",
                 "dataType": "text", "formType": "text", "required": False},
            ],
        },
    },
}


class FakeFsr:
    class _ManualInput:
        def __init__(self, outer):
            self._outer = outer

        def find(self, *, typed=True, **kwargs):
            self._outer.calls.append(kwargs)
            return self._outer._rows

    class _Connectors:
        def __init__(self, outer):
            self._outer = outer

        def execute(self, connector, operation, *, config=None, params=None):
            self._outer.connector_calls.append((connector, operation, config, params))
            return SimpleNamespace(data=self._outer._user)

    class _Users:
        def __init__(self, outer):
            self._outer = outer

        def get(self, uuid):
            # The row's person IRI is a FortiSOAR user; the email is what the
            # connector then resolves to an AAD object id.
            return SimpleNamespace(email=self._outer._person_email)

    def __init__(self, rows, user=None, person_email="approver@example.com"):
        self._rows = rows
        self.calls = []
        self.connector_calls = []
        self._user = user or {}
        self._person_email = person_email
        self.manual_input = self._ManualInput(self)
        self.connectors = self._Connectors(self)
        self.users = self._Users(self)


class _StubHandler(BaseHTTPRequestHandler):
    responses = {  # path -> (status, body)
        "/token": (200, {"access_token": "test-token", "expires_in": 3600}),
    }

    def do_POST(self):  # noqa: N802
        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length)
        try:
            parsed = json.loads(body) if body else None
        except json.JSONDecodeError:  # the token endpoint posts form data
            parsed = {"_raw": body.decode(errors="replace")}
        _StubHandler.last = {
            "path": self.path,
            "auth": self.headers.get("Authorization", ""),
            "body": parsed,
        }
        status, payload = self.responses.get(self.path, (200, {"id": "act-stub-1"}))
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(payload).encode())

    def log_message(self, *args):  # silence
        pass


@pytest.fixture()
def stub_server():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _StubHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}", server
    server.shutdown()


def make_client(service_url: str) -> BotConnectorClient:
    provider = ReplyTokenProvider("tid", "cid", "secret", token_url=service_url + "/token")
    return BotConnectorClient(provider)


# ----------------------------------------------------------------- card shape
def test_card_matches_shipped_shape():
    schema = InputSchema.model_validate(ROW_766["input"]["schema"])
    options = [ResponseOption.model_validate(o) for o in ROW_766["response_mapping"]["options"]]
    card = sender.build_card(schema, options, "432013_766_3666888", "card-432013_766_3666888")
    assert card["type"] == "AdaptiveCard"
    assert card["$schema"] == ADAPTIVE_CARD_SCHEMA
    assert card["version"] == "1.4"
    assert card["body"][0]["text"] == "**M365 listener test**\n\nAcknowledge the M365 listener lab prompt."
    fields = [b for b in card["body"] if b.get("type", "").startswith("Input.")]
    assert len(fields) == 1
    assert fields[0]["type"] == "Input.Text"
    assert fields[0]["id"] == "ack_note"
    assert len(card["actions"]) == 1
    action = card["actions"][0]
    assert action["type"] == "Action.Submit"
    assert action["title"] == "Acknowledge"
    assert action["data"] == {
        "value": STEP_IRI,
        "action_id": "432013_766_3666888",
        "cardId": "card-432013_766_3666888",
    }


def test_card_data_keys_are_all_reserved():
    card = sender.build_card(InputSchema(), [ResponseOption(option="Go", step_iri=STEP_IRI)], "w_i_s", "c")
    assert set(card["actions"][0]["data"]) <= set(RESERVED_CARD_KEYS)


def test_required_label_gets_suffix():
    blocks = sender.generate_field_blocks(
        InputVariable.model_validate({"name": "f", "label": "Field", "formType": "text", "required": True})
    )
    assert blocks[0]["text"] == "Field *(required)"
    assert blocks[1]["isRequired"] is True


@pytest.mark.parametrize(
    "form_type,expected_type,index,extra",
    [
        ("text", "Input.Text", 1, {}),
        ("textarea", "Input.Text", 1, {"isMultiline": True}),
        ("integer", "Input.Number", 1, {}),
        ("email", "Input.Text", 1, {"inputType": "email"}),
        ("url", "Input.Text", 1, {"inputType": "url"}),
        ("dynamicList", "Input.ChoiceSet", 1, {}),
        ("date", "Input.Date", 1, {}),
        ("checkbox", "Input.Toggle", 0, {}),   # toggle carries the label itself
        ("mystery", None, 0, {}),
    ],
)
def test_field_type_dispatch(form_type, expected_type, index, extra):
    blocks = sender.generate_field_blocks(
        InputVariable.model_validate({"name": "f", "label": "F", "formType": form_type,
                                      "options": ["a", "b"] if form_type == "dynamicList" else []})
    )
    if expected_type is None:
        assert blocks == []
        return
    assert blocks[index]["type"] == expected_type
    for key, value in extra.items():
        assert blocks[index][key] == value


def test_dynamic_list_choices():
    blocks = sender.generate_field_blocks(
        InputVariable.model_validate({"name": "f", "label": "F", "formType": "dynamicList", "options": ["a", "b"]})
    )
    assert blocks[1]["choices"] == [{"title": "a", "value": "a"}, {"title": "b", "value": "b"}]


# ----------------------------------------------------------------- row filter
def test_row_model_parses_the_live_shape():
    row = ManualInputRow.model_validate(ROW_766)
    assert row.action_id() == "432013_766_3666888"
    assert row.input_schema is not None
    assert row.input_schema.title == "M365 listener test"
    assert row.resumable_options()[0].option == "Acknowledge"


def test_row_model_ignores_unmodeled_live_fields():
    # live rows carry agent_id, owners, timeout_details, ...  --  ignored, not rejected
    row = ManualInputRow.model_validate(dict(ROW_766, agent_id="x", owners=[], timeout_details={}))
    assert row.id == 766


def test_row_model_rejects_non_numeric_ids():
    # a non-numeric workflow cannot form a valid action_id: fail loudly, skip
    with pytest.raises(ValidationError):
        ManualInputRow.model_validate(dict(ROW_766, workflow="fernet-token"))


def test_row_model_rejects_missing_required_ids():
    incomplete = {k: v for k, v in ROW_766.items() if k != "step_id"}
    with pytest.raises(ValidationError):
        ManualInputRow.model_validate(incomplete)


def test_is_teams_row():
    row = ManualInputRow.model_validate(ROW_766)
    assert row.is_teams({TEAMS_IRI})
    assert not row.is_teams({OTHER_IRI})
    assert not ManualInputRow.model_validate(dict(ROW_766, external_channel_list=[])).is_teams({TEAMS_IRI})


def test_resumable_options_drops_missing_step_iri():
    row = ManualInputRow.model_validate(dict(ROW_766, response_mapping={"options": [
        {"option": "Acknowledge", "step_iri": STEP_IRI},
        {"option": "Dead end", "step_iri": None},
    ]}))
    options = row.resumable_options()
    assert [o.option for o in options] == ["Acknowledge"]


# ------------------------------------------------------------------ delivery
def test_send_card_posts_adaptive_attachment(stub_server):
    base, _ = stub_server
    client = make_client(base)
    row = ManualInputRow.model_validate(ROW_766)
    card = sender.build_card(row.input_schema, row.resumable_options(), "a", "c")
    result = client.send_card(base + "/", "19:conv@thread.tacv2", card)
    assert result.id == "act-stub-1"
    sent = _StubHandler.last
    assert sent["path"] == "/v3/conversations/19%3Aconv%40thread.tacv2/activities"
    assert sent["auth"].startswith("Bearer ")
    attachment = sent["body"]["attachments"][0]
    assert attachment["contentType"] == "application/vnd.microsoft.card.adaptive"
    assert attachment["content"]["type"] == "AdaptiveCard"


def test_send_pending_delivers_marks_and_maps(stub_server, tmp_path):
    base, _ = stub_server
    fsr = FakeFsr([ROW_766])
    card_map = CardMap(tmp_path / "map.json")
    sent = sender.SentStore(tmp_path / "sent.sqlite3")
    client = make_client(base)

    count = sender.send_pending(
        fsr, client, card_map, sent, {TEAMS_IRI},
        service_url=base + "/", conversation_id="19:conv@thread.tacv2",
    )
    assert count == 1
    location = card_map.get("card-432013_766_3666888")
    assert location is not None
    assert location.activity_id == "act-stub-1"
    assert location.conversation_id == "19:conv@thread.tacv2"
    assert sent.sent(766)
    # restart-safe: a fresh store reading the same db still skips
    assert not sender.SentStore(tmp_path / "sent.sqlite3").sent(999)


def test_send_pending_is_idempotent(stub_server, tmp_path):
    base, _ = stub_server
    fsr = FakeFsr([ROW_766])
    card_map = CardMap(tmp_path / "map.json")
    sent = sender.SentStore(tmp_path / "sent.sqlite3")
    client = make_client(base)
    kwargs = dict(
        replies=client, card_map=card_map, sent=sent, channel_iris={TEAMS_IRI},
        service_url=base + "/", conversation_id="19:conv@thread.tacv2",
    )
    assert sender.send_pending(fsr, **kwargs) == 1
    assert sender.send_pending(fsr, **kwargs) == 0


def test_send_pending_skips_non_teams_and_undeliverable(stub_server, tmp_path):
    base, _ = stub_server
    other = dict(ROW_766, id=800, external_channel_list=[OTHER_IRI])
    dead_end = dict(ROW_766, id=801, response_mapping={
        "options": [{"option": "Dead end", "step_iri": None}]})
    no_ids = dict(ROW_766, id=802, workflow="fernet")
    fsr = FakeFsr([other, dead_end, no_ids])
    card_map = CardMap(tmp_path / "map.json")
    sent = sender.SentStore(tmp_path / "sent.sqlite3")
    client = make_client(base)
    count = sender.send_pending(
        fsr, client, card_map, sent, {TEAMS_IRI},
        service_url=base + "/", conversation_id="19:conv@thread.tacv2",
    )
    assert count == 0
    assert not sent.sent(800) and not sent.sent(801) and not sent.sent(802)


# --------------------------------------------- per-row person routing (send loop)
PERSON_ROW = dict(
    ROW_766, id=900, workflow=432099, step_id=3666999,
    # The engine stores assignedToPerson as a list (live shape on 8.0.1);
    # a FortiSOAR user IRI, since that is what makes the gate answerable.
    owner_details={"isAssigned": True,
                  "assignedToPerson": ["/api/3/people/22222222-3333-4444-5555-666666666666"]},
)


def test_send_pending_routes_person_assigned_row_out_of_the_channel(stub_server, tmp_path):
    base, _ = stub_server
    fsr = FakeFsr([PERSON_ROW], user={"id": "11111111-2222-3333-4444-555555555555",
                                      "displayName": "Approver"})
    card_map = CardMap(tmp_path / "map.json")
    sent = sender.SentStore(tmp_path / "sent.sqlite3")
    client = make_client(base)
    options = sender.DeliveryOptions(bot_app_id="bot-app", tenant_id="tenant-id")
    count = sender.send_pending(
        fsr, client, card_map, sent, {TEAMS_IRI},
        service_url=base + "/", conversation_id="19:conv@thread.tacv2",
        options=options,
    )
    assert count == 1
    # The user IRI was resolved through the box's Teams connector (user
    # email -> AAD object id)...
    assert fsr.connector_calls == [
        ("microsoft-teams-v2", "get_users", "M365 Lab",
         {"based_on": "User Principal Name", "id": "approver@example.com"}),
    ]
    # ...and the card did NOT land in the configured channel: it opened a 1:1
    # conversation (the stub answers the conversation create with a fresh id).
    location = card_map.get("card-432099_900_3666999")
    assert location is not None
    assert location.conversation_id != "19:conv@thread.tacv2"


def test_send_pending_unresolvable_person_falls_back_to_the_channel(stub_server, tmp_path):
    base, _ = stub_server
    # No box connector configured: the UPN cannot be resolved.
    row = dict(PERSON_ROW, id=901, step_id=3667001)
    fsr = FakeFsr([row])
    fsr.connectors = None  # resolution must fail, not raise out of the loop
    card_map = CardMap(tmp_path / "map.json")
    sent = sender.SentStore(tmp_path / "sent.sqlite3")
    client = make_client(base)
    options = sender.DeliveryOptions(bot_app_id="bot-app", tenant_id="tenant-id",
                                     routing_connector="", routing_config="")
    count = sender.send_pending(
        fsr, client, card_map, sent, {TEAMS_IRI},
        service_url=base + "/", conversation_id="19:conv@thread.tacv2",
        options=options,
    )
    assert count == 1
    location = card_map.get("card-432099_901_3667001")
    assert location.conversation_id == "19:conv@thread.tacv2"
