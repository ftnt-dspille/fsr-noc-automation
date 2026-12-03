"""The queue poll loop.

Per message (design locks #1, #3, #7):

1. ``dequeue_count > poison_after`` -> copy to ``<queue>-poison`` + delete.
2. Parse the raw activity JSON (parse failures just fail -> retried -> poison).
3. Dedupe on ``(conversation.id, activity.id)``: a repeat is a channel retry
   -> send the connector's "already submitted" reply, skip the resume, delete
   the message.
4. Identity check ``(channelData.tenant.id, from.aadObjectId)``: missing
   aadObjectId or wrong tenant -> log + reject (no resume, no reply, message
   dropped).
5. Resume via pyfsr. Success -> card delete (map file first, replyToId
   fallback) -> ack reply "Input submitted successfully" -> mark dedupe ->
   delete message. The server's "already resumed" rejection -> "already
   submitted" reply path. Any other failure -> leave the message for
   at-least-once redelivery (visibility timeout).

Ordering note: dedupe is marked only AFTER the resume side effect succeeded,
so a crash between resume and mark redelivers the message and the SOAR-side
already-resumed guard backstops it (see listener/dedupe.py).
"""

from __future__ import annotations

import json
import logging
import time
from typing import Callable

from receiver.queueing import QueueMessage, QueueSink
from listener.activity import TeamsActivity
from listener.commands import CommandHandler
from listener.features import HELP_TEXT, answered_card, parse_command
from listener.cardmap import CardMap
from listener.dedupe import DedupeStore
from listener.replies import BotConnectorClient
from listener.resume import ACK_TEXT, DEDUP_TEXT, AlreadyResumedError, PlaybookResumer

AFTER_ANSWER_MODES = ('update', 'delete')

logger = logging.getLogger(__name__)


class Listener:
    def __init__(
        self,
        sink: QueueSink,
        resumer: PlaybookResumer,
        replies: BotConnectorClient,
        dedupe: DedupeStore,
        card_map: CardMap | None = None,
        expected_tenant_id: str = "",
        poison_after: int = 5,
        sleep: Callable[[float], None] = time.sleep,
        command_handler: CommandHandler | None = None,
        after_answer: str = 'update',
    ):
        if after_answer not in AFTER_ANSWER_MODES:
            raise ValueError(f'after_answer must be one of {AFTER_ANSWER_MODES}, not {after_answer!r}')
        self.sink = sink
        self.resumer = resumer
        self.replies = replies
        self.dedupe = dedupe
        self.card_map = card_map
        self.expected_tenant_id = expected_tenant_id
        self.poison_after = poison_after
        self._sleep = sleep
        self.command_handler = command_handler
        self.after_answer = after_answer

    # -- public loop -------------------------------------------------------
    def process_once(self, max_messages: int = 8, visibility_timeout: float = 300.0) -> int:
        """Receive up to ``max_messages`` and handle them; returns the count."""
        messages = self.sink.receive(
            max_messages=max_messages, visibility_timeout=visibility_timeout
        )
        for message in messages:
            try:
                self._handle(message)
            except Exception:  # noqa: BLE001 - the loop must survive any message
                logger.exception("unexpected failure handling message %s", message.id)
        return len(messages)

    def run(self, poll_interval: float = 5.0, stop: Callable[[], bool] | None = None) -> None:
        """Poll forever; ``stop`` (checked each cycle) ends the loop."""
        while stop is None or not stop():
            handled = self.process_once()
            if not handled:
                self._sleep(poll_interval)

    # -- one message -------------------------------------------------------
    def _handle(self, message: QueueMessage) -> None:
        if message.dequeue_count > self.poison_after:
            logger.error(
                "message %s exceeded %d dequeues -> poison", message.id, self.poison_after
            )
            self.sink.send_to_poison(message)
            return
        try:
            raw = json.loads(message.content)
            activity = TeamsActivity.from_raw(raw)
        except (json.JSONDecodeError, AttributeError, TypeError):
            logger.exception("message %s is not a parseable activity; leaving for retry", message.id)
            return  # at-least-once: it will poison after poison_after failures

        if not activity.id or not activity.conversation_id:
            logger.error("message %s has no activity id or conversation id; dropping", message.id)
            self.sink.delete(message)
            return

        conversation_id = activity.conversation_id

        # 3. dedupe: a repeat activity.id is a channel retry (design lock #1).
        if self.dedupe.seen(conversation_id, activity.id):
            logger.info("activity %s already processed; sending already-submitted reply", activity.id)
            self._best_effort_card_delete(activity)
            self._reply_best_effort_required(activity, DEDUP_TEXT)
            self.sink.delete(message)
            return

        # 4. identity (design lock #3): missing aadObjectId or foreign tenant.
        if not activity.identity_is_acceptable(self.expected_tenant_id):
            logger.error(
                "rejecting activity %s: tenant=%r aadObjectId=%r display_name=%r "
                "(missing identity or foreign tenant; no resume)",
                activity.id,
                activity.tenant_id,
                activity.aad_object_id,
                activity.display_name,
            )
            self.sink.delete(message)
            return

        # 4b. inbound text (no card submit): a command, answered from FortiSOAR.
        if not activity.value and activity.text is not None:
            self._handle_text(message, activity)
            return

        # 5. resume; only success / already-resumed consume the message.
        try:
            self.resumer.resume(activity)
        except AlreadyResumedError:
            logger.info("resume for activity %s rejected as already resumed", activity.id)
            self.dedupe.mark(conversation_id, activity.id)
            self._best_effort_card_delete(activity)
            self._reply_required(activity, DEDUP_TEXT)
            self.sink.delete(message)
            return
        except Exception:
            logger.exception("resume for activity %s failed; message will be redelivered", activity.id)
            return  # not deleted: visibility timeout brings it back

        self.dedupe.mark(conversation_id, activity.id)
        self._after_answer(activity)
        self._reply_required(activity, ACK_TEXT)
        self.sink.delete(message)
        logger.info("activity %s processed: resume ok, card deleted, ack sent", activity.id)

    # -- helpers -----------------------------------------------------------
    def _handle_text(self, message: QueueMessage, activity: TeamsActivity) -> None:
        """A text message: answer a command, or the help line; never a resume."""
        if self.command_handler is None:
            logger.info("text activity %s ignored (no command handler configured)", activity.id)
            self.dedupe.mark(activity.conversation_id or "", activity.id)
            self.sink.delete(message)
            return
        command = parse_command(activity.text)
        if command is None:
            reply = HELP_TEXT
        else:
            try:
                reply = self.command_handler.run(command, activity.display_name)
            except Exception:  # noqa: BLE001 - the reply is the user-visible failure path
                logger.exception("command %s failed for activity %s", command.verb, activity.id)
                reply = f"Could not answer '{command.verb} {command.ref}' right now; try again."
        self._reply_required(activity, reply)
        self.dedupe.mark(activity.conversation_id or "", activity.id)
        self.sink.delete(message)
        logger.info("activity %s answered a text command", activity.id)

    def _after_answer(self, activity: TeamsActivity) -> None:
        """Replace the answered input card in place (default) or delete it."""
        if self.after_answer == "delete":
            self._best_effort_card_delete(activity)
            return
        location = self._resolve_card_location(activity)
        if location is None:
            logger.warning("no card location for activity %s; cannot update the card", activity.id)
            return
        service_url, card_conversation_id, card_activity_id = location
        fields = {k: v for k, v in activity.resume_input().items()
                  if not k.startswith("responder_")}
        labels = self._card_labels(activity)
        shown = {labels.get(k, k): ("" if v is None else str(v)) for k, v in fields.items()}
        card = answered_card(str(activity.value.get("action_id", "")), activity.display_name, shown)
        try:
            self.replies.update_card(service_url, card_conversation_id, card_activity_id, card)
        except Exception:  # noqa: BLE001 - a failed in-place update falls back to the delete
            logger.exception("card update failed for activity %s; deleting the card instead", activity.id)
            self._best_effort_card_delete(activity)

    def _reply_required(self, activity: TeamsActivity, text: str) -> None:
        """A reply the user should see; failure must not silently pass."""
        self.replies.send_reply(activity.service_url, activity.conversation_id, text)

    def _reply_best_effort_required(self, activity: TeamsActivity, text: str) -> None:
        try:
            self._reply_required(activity, text)
        except Exception:  # noqa: BLE001
            logger.exception("reply failed for activity %s", activity.id)

    def _best_effort_card_delete(self, activity: TeamsActivity) -> None:
        location = self._resolve_card_location(activity)
        if location is None:
            logger.warning("no card location for activity %s; skipping card delete", activity.id)
            return
        service_url, card_conversation_id, card_activity_id = location
        try:
            self.replies.delete_card(service_url, card_conversation_id, card_activity_id)
        except Exception:  # noqa: BLE001 - card cleanup never blocks the pipeline
            logger.exception(
                "card delete failed for activity %s (card may already be gone)", activity.id
            )

    def _card_labels(self, activity: TeamsActivity) -> dict[str, str]:
        """Field name -> prompt label, recorded by the sender when it posted the card."""
        if activity.card_id and self.card_map is not None:
            location = self.card_map.get(activity.card_id)
            if location is not None:
                return dict(location.labels)
        return {}

    def _resolve_card_location(self, activity: TeamsActivity) -> tuple[str, str, str] | None:
        """Primary: cardId -> map file (design lock #4). Fallback: replyToId."""
        if activity.card_id and self.card_map is not None:
            location = self.card_map.get(activity.card_id)
            if location is not None:
                return (location.service_url, location.conversation_id, location.activity_id)
        if activity.reply_to_id and activity.service_url and activity.conversation_id:
            return (activity.service_url, activity.conversation_id, activity.reply_to_id)
        return None
