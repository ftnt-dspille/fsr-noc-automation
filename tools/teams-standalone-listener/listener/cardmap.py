"""cardId -> card location map, persisted as JSON next to the listener.

Why the map exists: when a card is submitted, Teams EMBEDS the card in the
inbound activity, and the shipped connector deletes the original card message
so a stale form can't be submitted twice. Deleting requires knowing WHERE the
card lives (serviceUrl + conversation + activity id) -- information only the
POST response and stores it in this JSON map file. The listener uses the
map as the PRIMARY source for the card delete; the incoming activity's
``replyToId`` is the fallback ("not guaranteed in busy channels").

The map lives next to the listener (``TEAMS_CARD_MAP_FILE``) and is written
atomically (tmp + rename) so a concurrent reader never sees a torn file.

``CardLocation`` is a pydantic model validated on every read: a malformed
entry (or a broken map file) degrades to the replyToId fallback, never to a
wrong delete.
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError


class CardLocation(BaseModel):
    """Where one delivered card lives (the JSON map's value shape)."""

    model_config = ConfigDict(populate_by_name=True)

    service_url: str = Field(alias="serviceUrl")
    conversation_id: str = Field(alias="conversationId")
    activity_id: str = Field(alias="activityId")
    # field name -> the prompt's label, so the answered card can show labels
    labels: dict[str, str] = Field(default_factory=dict)

    def is_complete(self) -> bool:
        return bool(self.service_url and self.conversation_id and self.activity_id)


class CardMap:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self._entries: dict[str, dict[str, Any]] = {}
        if self.path.is_file():
            try:
                self._entries = json.loads(self.path.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                # A broken map degrades to the replyToId fallback, never to a
                # wrong delete: the listener logs and moves on.
                self._entries = {}

    def _reload_if_changed(self) -> None:
        """The sender writes this file from another process: re-read it when it changes."""
        try:
            mtime = self.path.stat().st_mtime_ns
        except OSError:
            return
        if mtime == getattr(self, "_mtime", None):
            return
        self._mtime = mtime
        try:
            self._entries = json.loads(self.path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            self._entries = {}

    def get(self, card_id: str) -> CardLocation | None:
        self._reload_if_changed()
        entry = self._entries.get(card_id)
        if not entry:
            return None
        try:
            location = CardLocation.model_validate(entry)
        except ValidationError:
            return None  # malformed entry: degrade to the replyToId fallback
        if not location.is_complete():
            return None
        return location

    def put(
        self, card_id: str, service_url: str, conversation_id: str, activity_id: str,
        labels: dict[str, str] | None = None,
    ) -> None:
        """Record one card location and its field labels (sender side) and persist."""
        location = CardLocation(
            service_url=service_url, conversation_id=conversation_id, activity_id=activity_id,
            labels=labels or {},
        )
        self._entries[card_id] = location.model_dump(by_alias=True)
        self._save()

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        handle = tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", dir=self.path.parent, delete=False, suffix=".tmp"
        )
        try:
            json.dump(self._entries, handle, indent=1)
            handle.flush()
            os.fsync(handle.fileno())
        finally:
            handle.close()
        os.replace(handle.name, self.path)
