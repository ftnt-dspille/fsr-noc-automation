"""Receiver end-to-end over the FastAPI TestClient with the test JWKS injected."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from receiver.app import create_app
from receiver.queueing import InMemoryQueueSink
from tests.conftest import (
    APP_ID,
    ISSUER_LOGIN_V2,
    ISSUER_STS,
    SERVICE_URL,
    TENANT_ID,
    make_activity,
    mint,
)


@pytest.fixture
def sink() -> InMemoryQueueSink:
    return InMemoryQueueSink()


@pytest.fixture
def client(sink, validator) -> TestClient:
    return TestClient(create_app(sink=sink, validator=validator))


def post(client: TestClient, activity, token: str | None = None):
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    return client.post("/api/messages", json=activity, headers=headers)


# --- happy paths --------------------------------------------------------------


@pytest.mark.parametrize(
    "issuer_kwargs",
    [
        {},
        {"iss": ISSUER_STS, "tid": TENANT_ID},
        {"iss": ISSUER_LOGIN_V2, "tid": TENANT_ID},
    ],
    ids=["botframework", "sts-windows", "login-v2"],
)
def test_valid_post_returns_200_and_enqueues_raw_body(client, sink, trusted_key, issuer_kwargs):
    activity = make_activity()
    response = post(client, activity, mint(trusted_key, **issuer_kwargs))
    assert response.status_code == 200
    assert response.json() == {"status": "queued"}

    items = sink.drain()
    assert len(items) == 1
    # The RAW body lands on the queue verbatim.
    assert json.loads(items[0]["content"]) == activity


def test_healthz_is_anonymous(client):
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


# --- auth rejections (401/403 mapping) ---------------------------------------


def test_missing_bearer_token(client, sink):
    assert post(client, make_activity()).status_code == 401
    assert sink.pending_count() == 0


def test_non_bearer_scheme(client, sink):
    response = client.post(
        "/api/messages", json=make_activity(), headers={"Authorization": "Basic abc"}
    )
    assert response.status_code == 401
    assert sink.pending_count() == 0


def test_garbage_token(client, sink):
    assert post(client, make_activity(), "garbage").status_code == 401
    assert sink.pending_count() == 0


def test_wrong_aud(client, sink, trusted_key):
    token = mint(trusted_key, aud="another-app")
    assert post(client, make_activity(), token).status_code == 401
    assert sink.pending_count() == 0


def test_expired_token(client, sink, trusted_key):
    import time

    token = mint(trusted_key, now=int(time.time()) - 700, expires_in=60)
    assert post(client, make_activity(), token).status_code == 401
    assert sink.pending_count() == 0


def test_serviceurl_claim_mismatch_is_403(client, sink, trusted_key):
    token = mint(trusted_key, serviceurl="https://smba.trafficmanager.net/emea/")
    response = post(client, make_activity(), token)
    assert response.status_code == 403
    assert sink.pending_count() == 0


def test_wrong_signature_is_401(client, sink, rogue_key):
    token = mint(rogue_key)  # kid points at the trusted key, signature does not
    assert post(client, make_activity(), token).status_code == 401
    assert sink.pending_count() == 0


def test_unknown_issuer_is_401(client, sink, trusted_key):
    token = mint(trusted_key, iss="https://evil.example.com")
    assert post(client, make_activity(), token).status_code == 401
    assert sink.pending_count() == 0


def test_entra_issuer_with_foreign_tid_claim_is_403(client, sink, trusted_key):
    # Issuer is on OUR allow-list (sts.windows.net/<our tenant>/) but the tid
    # claim names a different tenant -> authenticated, not allowed -> 403.
    # (A fully foreign issuer URL is off-list -> 401; covered at validator level.)
    token = mint(
        trusted_key,
        iss=ISSUER_STS,
        tid="22222222-2222-2222-2222-222222222222",
    )
    assert post(client, make_activity(), token).status_code == 403
    assert sink.pending_count() == 0


# --- activity sanity checks (400) --------------------------------------------


def test_non_message_activity_rejected(client, sink, trusted_key):
    activity = make_activity(type="conversationUpdate")
    assert post(client, activity, mint(trusted_key)).status_code == 400
    assert sink.pending_count() == 0


def test_adaptive_card_action_invoke_is_normalized_and_queued(client, sink, trusted_key):
    # Universal Actions: the web client submits an Action.Submit button as an
    # invoke named adaptiveCard/action, with the card data nested in
    # value.actionData. The receiver rewrites it into the message shape the
    # poller parses (value = the card data) before queueing.
    card_data = {
        "value": "/api/3/workflow_steps/77777777-7777-7777-7777-777777777777",
        "action_id": "429099_1000_3644208",
        "cardId": "card-429099_1000_3644208",
    }
    invoke = make_activity(
        type="invoke",
        name="adaptiveCard/action",
        value={"action": "submit", "actionData": card_data},
    )
    response = post(client, invoke, mint(trusted_key))
    assert response.status_code == 200
    items = sink.drain()
    assert len(items) == 1
    queued = json.loads(items[0]["content"])
    assert queued["type"] == "message"
    assert "name" not in queued
    assert queued["value"] == card_data


def test_invoke_other_than_card_action_is_rejected(client, sink, trusted_key):
    activity = make_activity(type="invoke", name="composeExtension/query", value={})
    assert post(client, activity, mint(trusted_key)).status_code == 400
    assert sink.pending_count() == 0


def test_unsupported_channel_rejected(client, sink, trusted_key):
    activity = make_activity(channelId="slack")
    assert post(client, activity, mint(trusted_key)).status_code == 400
    assert sink.pending_count() == 0


def test_missing_conversation_rejected(client, sink, trusted_key):
    activity = make_activity()
    del activity["conversation"]
    assert post(client, activity, mint(trusted_key)).status_code == 400
    assert sink.pending_count() == 0


def test_missing_serviceurl_is_rejected_by_the_token_check_first(client, sink, trusted_key):
    # Auth failures take precedence over body sanity checks: a body without
    # serviceUrl can never match the token's serviceurl claim -> 403.
    activity = make_activity()
    del activity["serviceUrl"]
    response = post(client, activity, mint(trusted_key))
    assert response.status_code == 403
    assert sink.pending_count() == 0


def test_missing_serviceurl_without_token_claim_checks(client, sink):
    # Without a validator configured (not production shape), the sanity check
    # answers 400.
    from fastapi.testclient import TestClient as _TC

    bare = _TC(create_app(sink=sink, validator=None))
    activity = make_activity()
    del activity["serviceUrl"]
    response = bare.post(
        "/api/messages", json=activity, headers={"Authorization": "Bearer anything"}
    )
    assert response.status_code == 400


def test_invalid_json_body(client, sink, trusted_key):
    response = client.post(
        "/api/messages",
        content=b"{not json",
        headers={
            "Authorization": f"Bearer {mint(trusted_key)}",
            "Content-Type": "application/json",
        },
    )
    assert response.status_code == 400
    assert sink.pending_count() == 0


def test_json_array_body_rejected(client, sink, trusted_key):
    response = client.post(
        "/api/messages",
        content=b"[]",
        headers={
            "Authorization": f"Bearer {mint(trusted_key)}",
            "Content-Type": "application/json",
        },
    )
    assert response.status_code == 400
    assert sink.pending_count() == 0


def test_receiver_without_validator_still_sanity_checks(sink):
    from fastapi.testclient import TestClient as _TC

    client = _TC(create_app(sink=sink, validator=None))
    assert post(client, make_activity()).status_code == 401  # still needs a bearer
    headers = {"Authorization": "Bearer anything"}
    ok = client.post("/api/messages", json=make_activity(), headers=headers)
    assert ok.status_code == 200
    assert sink.pending_count() == 1
