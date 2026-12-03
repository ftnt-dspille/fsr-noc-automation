"""The poll loop end-to-end against the in-memory queue and fake services."""

from __future__ import annotations

import json
import logging
import time

import pytest

from listener.cardmap import CardMap
from listener.dedupe import DedupeStore
from listener.poller import Listener
from listener.resume import ACK_TEXT, DEDUP_TEXT, PlaybookResumer
from receiver.queueing import InMemoryQueueSink
from tests.conftest import CONVERSATION_ID, SERVICE_URL, TENANT_ID, make_activity

# test_resume covers the resumer; here the fake stands in for pyfsr entirely.
from tests.test_resume import FakeFsrClient


class FakeReplies:
    def __init__(self, fail_reply: bool = False, fail_delete: bool = False):
        self.replies: list[tuple[str, str, str]] = []
        self.deletes: list[tuple[str, str, str]] = []
        self.fail_reply = fail_reply
        self.fail_delete = fail_delete

    def send_reply(self, service_url, conversation_id, text):
        if self.fail_reply:
            raise RuntimeError("connector down")
        self.replies.append((service_url, conversation_id, text))
        return {"id": "reply-x"}

    def delete_card(self, service_url, conversation_id, activity_id):
        if self.fail_delete:
            raise RuntimeError("delete failed")
        self.deletes.append((service_url, conversation_id, activity_id))


def build_listener(tmp_path, fsr=None, replies=None, card_map=None, **kwargs):
    sink = InMemoryQueueSink()
    listener = Listener(
        sink=sink,
        resumer=PlaybookResumer(fsr if fsr is not None else FakeFsrClient()),
        replies=replies if replies is not None else FakeReplies(),
        dedupe=DedupeStore(tmp_path / "dedupe.sqlite3"),
        card_map=card_map,
        expected_tenant_id=TENANT_ID,
        **kwargs,
    )
    return sink, listener


def seed(sink: InMemoryQueueSink, activity: dict) -> None:
    sink.put(json.dumps(activity))


def drain_one(sink: InMemoryQueueSink) -> dict:
    items = sink.drain()
    assert len(items) == 1
    return json.loads(items[0]["content"])


# --- happy path ---------------------------------------------------------------


def test_happy_path_resumes_deletes_card_and_acks(tmp_path):
    fsr, replies = FakeFsrClient(), FakeReplies()
    sink, listener = build_listener(tmp_path, fsr=fsr, replies=replies)
    seed(sink, make_activity())

    assert listener.process_once() == 1

    (call,) = fsr.calls
    assert call["workflow_id"] == 429099
    (reply,) = replies.replies
    assert reply == (SERVICE_URL, CONVERSATION_ID, ACK_TEXT)
    (deleted,) = replies.deletes
    assert deleted == (SERVICE_URL, CONVERSATION_ID, "card-message-1")  # replyToId fallback
    assert sink.pending_count() == 0  # message deleted


def test_card_id_map_is_primary_over_reply_to_id(tmp_path):
    fsr, replies = FakeFsrClient(), FakeReplies()
    card_map = CardMap(tmp_path / "cards.json")
    card_map.put("card-uuid-1", SERVICE_URL, CONVERSATION_ID, "1750000-mapped")

    sink, listener = build_listener(tmp_path, fsr=fsr, replies=replies, card_map=card_map)
    activity = make_activity(value={**make_activity()["value"], "cardId": "card-uuid-1"})
    seed(sink, activity)
    listener.process_once()

    (deleted,) = replies.deletes
    assert deleted[2] == "1750000-mapped"  # from the map, not replyToId


def test_missing_card_map_entry_falls_back_to_reply_to_id(tmp_path):
    fsr, replies = FakeFsrClient(), FakeReplies()
    sink, listener = build_listener(
        tmp_path, fsr=fsr, replies=replies, card_map=CardMap(tmp_path / "cards.json")
    )
    activity = make_activity(value={**make_activity()["value"], "cardId": "unknown-card"})
    seed(sink, activity)
    listener.process_once()

    (deleted,) = replies.deletes
    assert deleted[2] == "card-message-1"


# --- dedupe -------------------------------------------------------------------


def test_redelivered_activity_is_deduped(tmp_path):
    fsr, replies = FakeFsrClient(), FakeReplies()
    sink, listener = build_listener(tmp_path, fsr=fsr, replies=replies)
    content = json.dumps(make_activity())
    sink.put(content)  # first delivery
    listener.process_once()
    sink.put(content)  # channel retry / redelivery of the same activity id
    listener.process_once()

    assert len(fsr.calls) == 1  # no second resume
    assert [r[2] for r in replies.replies] == [ACK_TEXT, DEDUP_TEXT]
    assert sink.pending_count() == 0


def test_same_activity_id_in_another_conversation_is_not_deduped(tmp_path):
    fsr, replies = FakeFsrClient(), FakeReplies()
    sink, listener = build_listener(tmp_path, fsr=fsr, replies=replies)
    other = make_activity(
        id="activity-1", conversation={"id": "19:other@thread.tacv2"}
    )
    seed(sink, make_activity(id="activity-1"))
    listener.process_once()
    seed(sink, other)
    listener.process_once()
    assert len(fsr.calls) == 2


# --- identity (design lock #3) ------------------------------------------------


def test_missing_aad_object_id_is_rejected_without_resume(tmp_path, caplog):
    fsr, replies = FakeFsrClient(), FakeReplies()
    sink, listener = build_listener(tmp_path, fsr=fsr, replies=replies)
    activity = make_activity()
    del activity["from"]["aadObjectId"]
    seed(sink, activity)

    with caplog.at_level(logging.ERROR, logger="listener.poller"):
        listener.process_once()

    assert fsr.calls == []
    assert replies.replies == []  # no reply to an unauthorized clicker
    assert replies.deletes == []  # and no card delete either
    assert sink.pending_count() == 0  # dropped
    assert any("rejecting activity" in record.getMessage() for record in caplog.records)


def test_foreign_tenant_is_rejected_without_resume(tmp_path):
    fsr, replies = FakeFsrClient(), FakeReplies()
    sink, listener = build_listener(tmp_path, fsr=fsr, replies=replies)
    seed(sink, make_activity(channelData={"tenant": {"id": "22222222-2222-2222-2222-222222222222"}}))
    listener.process_once()
    assert fsr.calls == []
    assert replies.replies == []
    assert sink.pending_count() == 0


# --- failure / poison paths ---------------------------------------------------


def test_transient_resume_failure_leaves_message_for_redelivery(tmp_path):
    fsr = FakeFsrClient(error=RuntimeError("SOAR unreachable"))
    sink, listener = build_listener(tmp_path, fsr=fsr)
    seed(sink, make_activity())

    listener.process_once(visibility_timeout=0.001)
    assert sink.pending_count() == 1  # not deleted, will be redelivered
    assert sink.poison == []

    # Recovery: the error clears; the redelivered message resumes again --
    # at-least-once means a failed attempt is retried, not skipped.
    fsr.error = None
    time.sleep(0.02)  # the 1 ms visibility window must lapse before redelivery (wall clock)
    listener.process_once(visibility_timeout=0.001)
    assert len(fsr.calls) == 2  # attempt #1 failed, attempt #2 succeeded
    assert sink.pending_count() == 0


def test_already_resumed_from_server_sends_dedup_reply(tmp_path):
    fsr = FakeFsrClient(
        error=RuntimeError(
            "APIError: The linked playbook is either no longer active or has "
            "already been resumed."
        )
    )
    replies = FakeReplies()
    sink, listener = build_listener(tmp_path, fsr=fsr, replies=replies)
    seed(sink, make_activity())

    listener.process_once()
    assert len(fsr.calls) == 1
    assert [r[2] for r in replies.replies] == [DEDUP_TEXT]
    assert sink.pending_count() == 0  # consumed, not retried


def test_dequeue_count_over_limit_moves_to_poison(tmp_path):
    # A resume that fails every time drives the message to poison after
    # poison_after+1 dequeues (design lock #7: DIY poison for external listeners).
    fsr = FakeFsrClient(error=RuntimeError("SOAR down"))
    replies = FakeReplies()
    sink, listener = build_listener(tmp_path, fsr=fsr, replies=replies, poison_after=5)
    content = json.dumps(make_activity())
    sink.put(content)

    for _ in range(10):  # visibility_timeout=0 makes each redelivery immediate
        listener.process_once(visibility_timeout=0)
        if sink.poison:
            break

    assert sink.poison == [content]
    assert replies.replies == []  # nothing was ever acked
    assert sink.pending_count() == 0


def test_malformed_json_poisons_after_repeated_failures(tmp_path):
    sink, listener = build_listener(tmp_path, poison_after=2)
    sink.put("this is not json")

    for _ in range(3):  # poison_after=2 -> the 3rd dequeue (>2) poisons
        listener.process_once(visibility_timeout=0)

    assert sink.poison == ["this is not json"]


def test_listener_run_loop_stops_on_flag(tmp_path):
    sink, listener = build_listener(tmp_path)
    sleeps: list[float] = []
    listener._sleep = sleeps.append
    seen = {"n": 0}

    def stop() -> bool:
        seen["n"] += 1
        return seen["n"] > 1

    listener.run(poll_interval=0.01, stop=stop)
    assert sleeps  # idle cycle slept once with nothing queued
