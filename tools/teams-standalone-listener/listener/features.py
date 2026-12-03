"""Teams features beyond the card round trip (pydantic-typed, offline).

* :class:`Mention` -- @mention an on-call user in a card (``<at>`` text plus
  the activity ``mention`` entity). Teams addresses an org user as
  ``8:orgid:<aadObjectId>``.
* :func:`one_to_one_body` -- the body of ``POST {serviceUrl}/v3/conversations``
  that opens a proactive 1:1 chat with a user (bot must be installed for them).
  The member id is the plain AAD object id: Bot Framework returns 400 for "8:orgid:" here.
* :func:`thread_conversation_id` -- a channel thread is addressed as
  ``<channel conversation id>;messageid=<root activity id>``.
* :class:`Command` / :func:`parse_command` -- inbound text commands
  (``status INC-123``, ``ack INC-123``). Teams prefixes channel messages with
  ``<at>Bot</at>``; that is stripped before parsing.
* :func:`answered_card` -- the read-only card that replaces the input card
  after an answer (the PUT-in-place update).
"""

from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from listener.models import AdaptiveCard

AT_TAG_RE = re.compile(r"<at>.*?</at>", re.IGNORECASE | re.DOTALL)
MESSAGEID_SUFFIX = ";messageid="
COMMAND_RE = re.compile(
    r"^\s*(?P<verb>status|ack)\s+(?P<ref>[A-Za-z]{2,10}-\d{1,9})\s*$",
    re.IGNORECASE,
)


class Mention(BaseModel):
    """An on-call user to @mention in a card."""

    model_config = ConfigDict(extra="forbid")

    aad_object_id: str = Field(min_length=1)
    name: str = Field(min_length=1)

    @property
    def user_id(self) -> str:
        return f"8:orgid:{self.aad_object_id}"

    @property
    def at_text(self) -> str:
        return f"<at>{self.name}</at>"

    def entity(self) -> dict[str, Any]:
        """The activity-level ``mention`` entity that makes the <at> tag real."""
        return {
            "type": "mention",
            "mentioned": {"id": self.user_id, "name": self.name},
            "text": self.at_text,
        }

    def text_block(self, lead: str = "On call:") -> dict[str, Any]:
        return {"type": "TextBlock", "text": f"{lead} {self.at_text}", "wrap": True, "weight": "bolder"}


class OneToOneBody(BaseModel):
    """Body of the proactive 1:1 conversation create (Bot Framework REST)."""

    model_config = ConfigDict(extra="forbid")

    isGroup: Literal[False] = False
    bot: dict[str, str]
    members: list[dict[str, str]]
    channelData: dict[str, Any]


def one_to_one_body(aad_object_id: str, bot_app_id: str, tenant_id: str) -> OneToOneBody:
    """The create-conversation body for a 1:1 chat with one org user."""
    return OneToOneBody(
        bot={"id": f"28:{bot_app_id}"},
        members=[{"id": aad_object_id}],  # plain AAD object id; "8:orgid:" is rejected (400)
        channelData={"tenant": {"id": tenant_id}},
    )


class ConversationCreated(BaseModel):
    """Bot Framework's create-conversation response: the new conversation id."""

    model_config = ConfigDict(extra="ignore")

    id: str = Field(min_length=1)


def thread_conversation_id(conversation_id: str, root_activity_id: str) -> str:
    """Address a reply into the channel thread rooted at ``root_activity_id``."""
    base = conversation_id.split(MESSAGEID_SUFFIX, 1)[0]
    return f"{base}{MESSAGEID_SUFFIX}{root_activity_id}"


def strip_mentions(text: str) -> str:
    return AT_TAG_RE.sub("", text or "").strip()


class Command(BaseModel):
    """A parsed inbound text command."""

    model_config = ConfigDict(extra="forbid")

    verb: Literal["status", "ack"]
    ref: str

    @property
    def ticket(self) -> str:
        return self.ref.upper()


def parse_command(text: str | None) -> Command | None:
    """``status INC-123`` / ``ack INC-123`` (case-insensitive); anything else is None."""
    if not text:
        return None
    match = COMMAND_RE.match(strip_mentions(text))
    if match is None:
        return None
    return Command(verb=match.group("verb").lower(), ref=match.group("ref"))


HELP_TEXT = "Commands: `status INC-123` (incident status) or `ack INC-123` (acknowledge)."


def answered_card(action_id: str, responder: str | None, fields: dict[str, Any]) -> dict[str, Any]:
    """The read-only card that replaces the input card once it is answered."""
    who = responder or "an unidentified responder"
    lines = [{"type": "TextBlock", "text": f"Answered by {who}", "wrap": True, "weight": "bolder"},
             {"type": "TextBlock", "text": f"Input {action_id}", "wrap": True, "isSubtle": True, "size": "small"}]
    for name, value in fields.items():
        lines.append({"type": "TextBlock", "text": f"{name}: {value}", "wrap": True})
    return AdaptiveCard(body=lines).dump()
