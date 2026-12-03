"""Dedupe on (conversation.id, activity.id), restart-safe via sqlite."""

from __future__ import annotations

from listener.dedupe import DedupeStore
from tests.conftest import CONVERSATION_ID


def test_first_sight_is_new_second_is_duplicate(tmp_path):
    store = DedupeStore(tmp_path / "dedupe.sqlite3")
    assert store.seen(CONVERSATION_ID, "activity-1") is False
    store.mark(CONVERSATION_ID, "activity-1")
    assert store.seen(CONVERSATION_ID, "activity-1") is True


def test_same_activity_id_other_conversation_is_not_a_duplicate(tmp_path):
    store = DedupeStore(tmp_path / "dedupe.sqlite3")
    store.mark("conv-a", "activity-1")
    assert store.seen("conv-b", "activity-1") is False


def test_survives_restart(tmp_path):
    path = tmp_path / "dedupe.sqlite3"
    first = DedupeStore(path)
    first.mark(CONVERSATION_ID, "activity-1")
    first.close()

    # A new process opens the same file: the activity is still seen.
    second = DedupeStore(path)
    assert second.seen(CONVERSATION_ID, "activity-1") is True


def test_duplicate_mark_is_idempotent(tmp_path):
    store = DedupeStore(tmp_path / "dedupe.sqlite3")
    store.mark(CONVERSATION_ID, "activity-1")
    store.mark(CONVERSATION_ID, "activity-1")  # INSERT OR IGNORE: no error
    assert store.seen(CONVERSATION_ID, "activity-1") is True
