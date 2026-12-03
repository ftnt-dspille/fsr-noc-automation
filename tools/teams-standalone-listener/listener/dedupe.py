"""Dedupe on (conversation.id, activity.id), persisted in local sqlite.

Design lock #1: Teams retries after 15 s and delivery is at-least-once, so a
repeat with the same activity.id is a channel retry -- not a user double
click. The store is a plain sqlite file so listener restarts stay safe.

Marking happens only AFTER the side effect it guards (the SOAR resume)
succeeded or definitively cannot happen again (server says already resumed):
a crash between resume and mark redelivers the message, and the SOAR-side
"already resumed" rejection is the backstop -- the message is never silently
lost, and a resume is never sent twice from this process.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from pydantic import BaseModel


class SeenRecord(BaseModel):
    """One processed activity in the dedupe store (the sqlite row's shape)."""

    conversation_id: str
    activity_id: str
    first_seen_at: str


_SCHEMA = """
CREATE TABLE IF NOT EXISTS seen_activities (
    conversation_id TEXT NOT NULL,
    activity_id     TEXT NOT NULL,
    first_seen_at   TEXT NOT NULL,
    PRIMARY KEY (conversation_id, activity_id)
)
"""


class DedupeStore:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(self.path), check_same_thread=False)
        self._conn.execute(_SCHEMA)
        self._conn.commit()

    def seen(self, conversation_id: str, activity_id: str) -> bool:
        """Read-only check: has this (conversation, activity) been processed?"""
        row = self._conn.execute(
            "SELECT 1 FROM seen_activities WHERE conversation_id = ? AND activity_id = ?",
            (conversation_id, activity_id),
        ).fetchone()
        return row is not None

    def mark(self, conversation_id: str, activity_id: str) -> None:
        record = SeenRecord(
            conversation_id=conversation_id,
            activity_id=activity_id,
            first_seen_at=datetime.now(timezone.utc).isoformat(),
        )
        self._conn.execute(
            "INSERT OR IGNORE INTO seen_activities (conversation_id, activity_id, first_seen_at) "
            "VALUES (?, ?, ?)",
            (record.conversation_id, record.activity_id, record.first_seen_at),
        )
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()
