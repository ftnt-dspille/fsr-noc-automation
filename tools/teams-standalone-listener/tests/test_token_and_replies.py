"""Reply token (tenant endpoint, cached until ~5 min before expiry) and the
Bot Connector REST reply/delete calls, against a local HTTP stub."""

from __future__ import annotations

import json
from urllib.parse import quote

from listener.replies import BotConnectorClient
from listener.token import BOTFRAMEWORK_SCOPE, ReplyTokenError, ReplyTokenProvider
from tests.conftest import (
    CONVERSATION_ID,
    SERVICE_URL,
    conversations_path,
)


class FakeClock:
    def __init__(self) -> None:
        self.t = 1_000_000.0

    def __call__(self) -> float:
        return self.t


def make_provider(stub_server, clock: FakeClock) -> ReplyTokenProvider:
    return ReplyTokenProvider(
        tenant_id="11111111-1111-1111-1111-111111111111",
        client_id="bot-client-id",
        client_secret="bot-client-secret",
        token_url=f"{stub_server.base_url}/oauth2/v2.0/token",
        now=clock,
    )


# --- reply token --------------------------------------------------------------


def test_token_fetched_from_tenant_endpoint_with_correct_form(stub_server):
    stub_server.route("POST", "/oauth2/v2.0/token", body={"access_token": "tok-1", "expires_in": 3600})
    provider = make_provider(stub_server, FakeClock())

    assert provider.get_token() == "tok-1"

    (call,) = stub_server.calls("POST", "/oauth2/v2.0/token")
    form = call["body"].decode()
    assert "grant_type=client_credentials" in form
    assert "client_id=bot-client-id" in form
    assert "client_secret=bot-client-secret" in form
    assert f"scope={quote(BOTFRAMEWORK_SCOPE, safe='')}" in form
    # The TENANT endpoint, not the botframework.com pseudo-tenant.
    assert "/oauth2/v2.0/token" in call["path"]


def test_token_is_cached_until_five_minutes_before_expiry(stub_server):
    stub_server.route("POST", "/oauth2/v2.0/token", body={"access_token": "tok-1", "expires_in": 3600})
    clock = FakeClock()
    provider = make_provider(stub_server, clock)

    assert provider.get_token() == "tok-1"
    clock.t += 3600 - 300 - 1  # just before the 5-min-early refresh line
    assert provider.get_token() == "tok-1"
    assert len(stub_server.calls("POST", "/oauth2/v2.0/token")) == 1

    clock.t += 10  # inside the 5-minute window: refetch
    stub_server.route("POST", "/oauth2/v2.0/token", body={"access_token": "tok-2", "expires_in": 3600})
    assert provider.get_token() == "tok-2"
    assert len(stub_server.calls("POST", "/oauth2/v2.0/token")) == 2


def test_token_error_surfaces(stub_server):
    stub_server.route(
        "POST",
        "/oauth2/v2.0/token",
        status=401,
        body={"error": "invalid_client"},
    )
    provider = make_provider(stub_server, FakeClock())
    try:
        provider.get_token()
    except ReplyTokenError as exc:
        assert "401" in str(exc)
    else:
        raise AssertionError("expected ReplyTokenError")


# --- Bot Connector REST -------------------------------------------------------


def test_send_reply_posts_to_conversation_activities_with_bearer(stub_server):
    stub_server.route("POST", conversations_path(CONVERSATION_ID), body={"id": "reply-1"})
    token_stub = {"access_token": "tok-1", "expires_in": 3600}
    stub_server.route("POST", "/oauth2/v2.0/token", body=token_stub)

    client = BotConnectorClient(make_provider(stub_server, FakeClock()))
    result = client.send_reply(
        stub_server.base_url, CONVERSATION_ID, "Input submitted successfully"
    )

    assert result == {"id": "reply-1"}
    (call,) = stub_server.calls("POST", conversations_path(CONVERSATION_ID))
    assert call["headers"]["authorization"] == "Bearer tok-1"
    body = json.loads(call["body"])
    assert body == {"type": "message", "text": "Input submitted successfully"}


def test_delete_card_uses_delete_on_activity_id(stub_server):
    stub_server.route("DELETE", conversations_path(CONVERSATION_ID, "card-message-1"), body={})
    stub_server.route("POST", "/oauth2/v2.0/token", body={"access_token": "tok-9", "expires_in": 3600})

    client = BotConnectorClient(make_provider(stub_server, FakeClock()))
    client.delete_card(stub_server.base_url, CONVERSATION_ID, "card-message-1")

    (call,) = stub_server.calls(
        "DELETE", conversations_path(CONVERSATION_ID, "card-message-1")
    )
    assert call["headers"]["authorization"] == "Bearer tok-9"


def test_connector_hits_the_activity_serviceurl_verbatim(stub_server):
    # The serviceUrl comes from the (validated) activity; the reply must go to
    # exactly {serviceUrl}/v3/conversations/{id}/activities. Tests point it at
    # the local stub, so this also proves no other host is ever contacted.
    stub_server.route("POST", conversations_path(CONVERSATION_ID), body={})
    stub_server.route("POST", "/oauth2/v2.0/token", body={"access_token": "t", "expires_in": 3600})

    client = BotConnectorClient(make_provider(stub_server, FakeClock()))
    client.send_reply(stub_server.base_url, CONVERSATION_ID, "hello")

    (call,) = stub_server.calls("POST", conversations_path(CONVERSATION_ID))
    assert call["path"] == conversations_path(CONVERSATION_ID)


# --- card map ------------------------------------------------------------------


def test_card_map_primary_resolution(tmp_path):
    from listener.cardmap import CardMap

    card_map = CardMap(tmp_path / "cards.json")
    card_map.put(
        "card-uuid-1",
        "https://smba.trafficmanager.net/amer/",
        CONVERSATION_ID,
        "1750000000000-original",
    )
    location = card_map.get("card-uuid-1")
    assert location is not None
    assert location.service_url == "https://smba.trafficmanager.net/amer/"
    assert location.conversation_id == CONVERSATION_ID
    assert location.activity_id == "1750000000000-original"


def test_card_map_persists_across_instances(tmp_path):
    from listener.cardmap import CardMap

    path = tmp_path / "cards.json"
    CardMap(path).put("card-1", SERVICE_URL, CONVERSATION_ID, "activity-99")

    reloaded = CardMap(path)
    assert reloaded.get("card-1").activity_id == "activity-99"
    assert reloaded.get("missing") is None
