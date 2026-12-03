"""Bot Connector REST calls the listener makes outbound (typed payloads).

Endpoint shapes (Bot Framework REST connector API reference + connector
source behavior):

* ack / dedup reply:  POST {serviceUrl}/v3/conversations/{conversation_id}/activities
* card delete:        DELETE {serviceUrl}/v3/conversations/{conversation_id}/activities/{activity_id}

The ``serviceUrl`` always comes from a validated activity (receiver checked
the token's serviceurl claim against it) -- never from anywhere else
(confused-deputy guard, design lock #8). Bearer tokens come from
ReplyTokenProvider (tenant endpoint).

Outbound payloads are typed (:class:`ReplyMessage`, :class:`CardMessage`) so
the wire bytes are a model dump, not a hand-rolled dict; a card send's
response is validated into :class:`SentActivity`  --  Bot Framework always
returns the created activity with its ``id``, which is what the card map
keys on (design lock #4).

The HTTP session is injectable so tests stub everything offline.
"""

from __future__ import annotations

from typing import Any, Literal
from urllib.parse import quote

import requests
from pydantic import BaseModel, ConfigDict

from listener.features import ConversationCreated, OneToOneBody
from listener.token import ReplyTokenProvider

CONVERSATIONS_PATH = "v3/conversations"
ADAPTIVE_CARD_CONTENT_TYPE = "application/vnd.microsoft.card.adaptive"


class ReplyMessage(BaseModel):
    """A plain text reply activity (the ack / dedup message)."""

    type: Literal["message"] = "message"
    text: str


class Attachment(BaseModel):
    """One activity attachment  --  an Adaptive Card envelope."""

    model_config = ConfigDict(extra="ignore")

    contentType: str
    content: dict[str, Any]


class CardMessage(BaseModel):
    """A message carrying an Adaptive Card (and optional @mention entities)."""

    type: Literal["message"] = "message"
    attachments: list[Attachment]
    entities: list[dict[str, Any]] | None = None


class SentActivity(BaseModel):
    """Bot Framework's response to a card send: the created activity.

    ``id`` is required  --  the card map keys on it (design lock #4); a response
    without one is a protocol violation and fails loudly here.
    """

    model_config = ConfigDict(extra="ignore")

    id: str


class BotConnectorClient:
    def __init__(self, token_provider: ReplyTokenProvider, session: requests.Session | None = None):
        self.token_provider = token_provider
        self._session = session or requests.Session()

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.token_provider.get_token()}",
            "Content-Type": "application/json",
        }

    @staticmethod
    def _conversation_url(service_url: str, conversation_id: str) -> str:
        base = service_url.rstrip("/")
        return f"{base}/{CONVERSATIONS_PATH}/{quote(conversation_id, safe='')}/activities"

    def send_reply(self, service_url: str, conversation_id: str, text: str) -> dict:
        """POST a text reply into the conversation."""
        response = self._session.post(
            self._conversation_url(service_url, conversation_id),
            json=ReplyMessage(text=text).model_dump(),
            headers=self._headers(),
            timeout=30,
        )
        response.raise_for_status()
        return response.json() if response.content else {}

    def send_card(
        self,
        service_url: str,
        conversation_id: str,
        card: dict[str, Any],
        entities: list[dict[str, Any]] | None = None,
    ) -> SentActivity:
        """POST an Adaptive Card message; returns the created activity.

        The response's ``id`` is what the sender records as
        ``cardId -> (service_url, conversation_id, activity_id)`` (design
        lock #4) so the poller can delete the right card later. An empty or
        id-less response raises (pydantic) rather than returning a broken
        location.
        """
        payload = CardMessage(attachments=[
            Attachment(contentType=ADAPTIVE_CARD_CONTENT_TYPE, content=card),
        ], entities=entities).model_dump(exclude_none=True)
        response = self._session.post(
            self._conversation_url(service_url, conversation_id),
            json=payload,
            headers=self._headers(),
            timeout=30,
        )
        response.raise_for_status()
        if not response.content:
            raise RuntimeError("card send returned an empty response (no activity id)")
        return SentActivity.model_validate(response.json())

    def update_card(self, service_url: str, conversation_id: str, activity_id: str, card: dict[str, Any]) -> None:
        """PUT the card in place (Bot Framework update activity): the answered card."""
        url = f"{self._conversation_url(service_url, conversation_id)}/{quote(activity_id, safe='')}"
        payload = CardMessage(attachments=[
            Attachment(contentType=ADAPTIVE_CARD_CONTENT_TYPE, content=card),
        ]).model_dump(exclude_none=True)
        response = self._session.put(url, json=payload, headers=self._headers(), timeout=30)
        response.raise_for_status()

    def create_conversation(self, service_url: str, body: OneToOneBody) -> ConversationCreated:
        """Proactive 1:1 chat: POST {serviceUrl}/v3/conversations; returns the new id."""
        url = f"{service_url.rstrip('/')}/{CONVERSATIONS_PATH}"
        response = self._session.post(url, json=body.model_dump(), headers=self._headers(), timeout=30)
        response.raise_for_status()
        if not response.content:
            raise RuntimeError("create conversation returned an empty response (no conversation id)")
        return ConversationCreated.model_validate(response.json())

    def delete_card(self, service_url: str, conversation_id: str, activity_id: str) -> None:
        """DELETE the card message (the connector deletes the card on submit)."""
        url = f"{self._conversation_url(service_url, conversation_id)}/{quote(activity_id, safe='')}"
        response = self._session.delete(url, headers=self._headers(), timeout=30)
        response.raise_for_status()
