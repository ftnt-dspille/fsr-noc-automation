"""Listener configuration from environment variables (pydantic-typed).

Values come from the environment; ``load_default_env`` preloads
``$TEAMS_LISTENER_ENV_FILE`` / ``./.env``. Credentials are never written
into this tree. The config is a pydantic model so a bad env
value (a non-numeric ``TEAMS_POISON_AFTER``, say) fails at startup with a
named field, not three hours later mid-poll.
"""

from __future__ import annotations

import os
from pathlib import Path

from pydantic import BaseModel


class ListenerConfig(BaseModel):
    # Bot app registration (single-tenant). Token source for Bot Connector REST.
    tenant_id: str
    client_id: str
    client_secret: str
    # Activities from any other tenant are rejected before resume.
    expected_tenant_id: str = ""
    # Dedupe + card lifecycle persistence (restart-safe).
    dedupe_db: Path = Path("teams_listener_dedupe.sqlite3")
    card_map_file: Path = Path("teams_card_map.json")
    # Poison handling (design lock #7): dequeue_count > N -> <queue>-poison.
    poison_after: int = 5
    poll_interval: float = 5.0
    # Queue handoff.
    queue_backend: str = "azure"  # azure | memory
    queue_name: str = "teams-activities"
    storage_connection_string: str | None = None
    storage_account_url: str | None = None
    # FortiSOAR resume.
    fsr_instance: str | None = None
    # Optional people IRI for the resume body's `user` field. The server
    # ignores it on authenticated calls (live-verified, MANUAL_INPUT_CHANNELS.md
    # section 6); the responder identity rides the input keys instead.
    resume_user: str = ""

    @classmethod
    def from_env(cls, env: dict[str, str] | None = None) -> "ListenerConfig":
        env = env if env is not None else os.environ
        tenant_id = env.get("M365_TENANT_ID", "")
        return cls(
            tenant_id=tenant_id,
            client_id=env.get("M365_BOT_CLIENT_ID", ""),
            client_secret=env.get("M365_BOT_CLIENT_SECRET", ""),
            expected_tenant_id=env.get("M365_EXPECTED_TENANT_ID") or tenant_id,
            dedupe_db=Path(env.get("TEAMS_DEDUPE_DB", "teams_listener_dedupe.sqlite3")),
            card_map_file=Path(env.get("TEAMS_CARD_MAP_FILE", "teams_card_map.json")),
            poison_after=int(env.get("TEAMS_POISON_AFTER", "5")),
            poll_interval=float(env.get("TEAMS_POLL_INTERVAL", "5")),
            queue_backend=env.get("TEAMS_QUEUE_BACKEND", "azure"),
            queue_name=env.get("AZURE_STORAGE_QUEUE_NAME", "teams-activities"),
            storage_connection_string=env.get("AZURE_STORAGE_QUEUE_CONNECTION_STRING"),
            storage_account_url=env.get("AZURE_STORAGE_ACCOUNT_URL"),
            fsr_instance=env.get("FSR_INSTANCE") or None,
            resume_user=env.get("FSR_RESUME_USER", ""),
        )
