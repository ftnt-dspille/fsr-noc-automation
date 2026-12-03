"""FastAPI receiver: POST /api/messages + GET /healthz.

Flow on POST /api/messages (design lock #1 -- 10-15 s response budget, so the
endpoint does ~1 s of work and returns):

1. Require ``Authorization: Bearer <token>`` (401 otherwise).
2. Validate the token with :class:`BotFrameworkJwtValidator` (401/403).
3. Sanity-check the activity: JSON object, ``type == "message"``,
   ``channelId`` in {"msteams", "msframes"}, ``serviceUrl`` and
   ``conversation.id`` present (400 otherwise).
4. Enqueue the RAW body JSON and return 200.

The queue is injected, so the same app object serves tests
(``InMemoryQueueSink``), the smoke run and, later, Azure Functions
(``AzureStorageQueueSink``).
"""

from __future__ import annotations

import json
import logging
from typing import Any, Literal

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, ValidationError

from receiver.jwt_validator import BotFrameworkJwtValidator, JwtRejection
from receiver.queueing import QueueSink

logger = logging.getLogger(__name__)

ACCEPTED_CHANNEL_IDS = {"msteams", "msframes"}

# Universal Actions: a card's Action.Submit arrives as an invoke, not a
# message (live-verified: teams.cloud.microsoft web client, 2026-11). The
# poller only understands message-shaped activities, so the receiver
# normalizes the invoke into one BEFORE the gate checks -- the queue stays
# message-only and the listener is none the wiser.
_INVOKE_ADAPTIVE_CARD_ACTION = "adaptiveCard/action"


def _normalize_card_submit(body: dict[str, Any]) -> dict[str, Any]:
    """Rewrite an ``adaptiveCard/action`` submit invoke into a message activity.

    The invoke's ``value`` is ``{"action": "submit", "actionData": {...}}``
    (the card's Action.Submit data lives in ``actionData``); the message
    shape the poller expects puts that same data directly in ``value``.
    Anything else is returned untouched -- the gate below rejects it with a
    logged reason.
    """
    if body.get("type") != "invoke" or body.get("name") != _INVOKE_ADAPTIVE_CARD_ACTION:
        return body
    value = body.get("value")
    if not isinstance(value, dict):
        return body
    data = value.get("actionData") if isinstance(value.get("actionData"), dict) else value
    if not isinstance(data, dict):
        data = {}
    normalized = dict(body)
    normalized["type"] = "message"
    normalized["value"] = data
    normalized.pop("name", None)
    return normalized


class ConversationRef(BaseModel):
    """The activity's ``conversation`` member (only ``id`` matters here)."""

    model_config = ConfigDict(extra="ignore")

    id: str


class AcceptedActivity(BaseModel):
    """The activity shape the receiver accepts (typed contract).

    The manual checks in the endpoint own the 400 detail strings; this model
    is the same contract expressed as a type, validated after the checks so
    checker/model drift can never slip a malformed body onto the queue.
    """

    model_config = ConfigDict(extra="ignore")

    type: Literal["message"]
    channelId: Literal["msteams", "msframes"]
    serviceUrl: str
    conversation: ConversationRef


def _bearer_token(request: Request) -> str | None:
    authorization = request.headers.get("Authorization", "")
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        return None
    return token.strip()


def create_app(
    sink: QueueSink,
    validator: BotFrameworkJwtValidator | None = None,
    queue_name: str = "teams-activities",
) -> FastAPI:
    app = FastAPI(title="teams-standalone-listener receiver", docs_url=None, redoc_url=None)

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        # Anonymous, read-only: no auth, no side effects.
        return {"status": "ok"}

    @app.post("/api/messages")
    async def messages(request: Request) -> JSONResponse:
        token = _bearer_token(request)
        if token is None:
            raise JwtRejection("missing bearer token", status_code=401)

        raw_body = await request.body()
        try:
            body: Any = json.loads(raw_body)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            return JSONResponse(status_code=400, content={"detail": f"invalid JSON body: {exc}"})
        if not isinstance(body, dict):
            return JSONResponse(status_code=400, content={"detail": "activity must be a JSON object"})

        # Authentication first: a bad token answers 401/403 even if the body
        # is also malformed.
        if validator is not None:
            validator.validate(token, body.get("serviceUrl"))

        body = _normalize_card_submit(body)

        activity_type = body.get("type")
        if activity_type != "message":
            logger.warning("rejecting activity %s: unsupported type %r", body.get("id"), activity_type)
            return JSONResponse(
                status_code=400,
                content={"detail": f"unsupported activity type: {activity_type!r}"},
            )
        channel_id = body.get("channelId")
        if channel_id not in ACCEPTED_CHANNEL_IDS:
            logger.warning("rejecting activity %s: unsupported channelId %r", body.get("id"), channel_id)
            return JSONResponse(
                status_code=400,
                content={"detail": f"unsupported channelId: {channel_id!r}"},
            )
        if not body.get("serviceUrl"):
            logger.warning("rejecting activity %s: no serviceUrl", body.get("id"))
            return JSONResponse(status_code=400, content={"detail": "activity has no serviceUrl"})
        conversation = body.get("conversation") or {}
        if not conversation.get("id"):
            logger.warning("rejecting activity %s: no conversation.id", body.get("id"))
            return JSONResponse(
                status_code=400, content={"detail": "activity has no conversation.id"}
            )

        # Typed contract check (defense in depth, see AcceptedActivity).
        try:
            AcceptedActivity.model_validate(body)
        except ValidationError as exc:
            logger.warning(
                "rejecting activity %s: contract validation failed: %s",
                body.get("id"), exc.errors()[0]["msg"],
            )
            return JSONResponse(
                status_code=400,
                content={
                    "detail": f"activity failed contract validation: {exc.errors()[0]['msg']}"
                },
            )

        # The (post-normalization) activity goes on the queue as JSON -- the
        # listener re-parses it. Re-serializing (instead of the raw bytes) is
        # deliberate: an adaptiveCard/action invoke arrives here rewritten
        # into its message shape, and the queue must carry what was accepted,
        # not what was sent.
        sink.put(json.dumps(body))
        logger.debug("queued activity %s from %s", body.get("id"), queue_name)
        return JSONResponse(status_code=200, content={"status": "queued"})

    @app.exception_handler(JwtRejection)
    async def jwt_rejection_handler(_request: Request, exc: JwtRejection) -> JSONResponse:
        logger.warning("rejecting request: %s", exc)
        return JSONResponse(status_code=exc.status_code, content={"detail": str(exc)})

    return app
