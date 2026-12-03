"""Receiver configuration from environment variables (pydantic-typed).

Names align with .env.example (M365_BOT_CLIENT_ID /
M365_BOT_CLIENT_SECRET / M365_TENANT_ID -- reference only, values never
live in this tree). Pydantic
so the Function app fails at startup on a malformed env, not on the first
inbound token.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from pydantic import BaseModel, Field

from receiver.jwks import (
    DEFAULT_JWKS_URL,
    CompositeJWKSKeySource,
    HttpJWKSKeySource,
    KeySource,
    StaticJWKSKeySource,
)
from receiver.jwt_validator import JwtValidatorConfig


class ReceiverConfig(BaseModel):
    app_id: str
    tenant_id: str
    jwks_mode: str = "http"  # http | static
    jwks_url: str = DEFAULT_JWKS_URL
    # Multi-source form (design-lock #2 refinement): a single-tenant bot gets
    # tokens signed by the tenant's Entra keys AND (for the api.botframework.com
    # issuer form) the Bot Framework keys  --  list both URLs.
    jwks_urls: list[str] = Field(default_factory=lambda: [DEFAULT_JWKS_URL])
    jwks_file: str | None = None
    queue_backend: str = "azure"  # azure | memory
    queue_name: str = "teams-activities"
    storage_connection_string: str | None = None
    storage_account_url: str | None = None

    @classmethod
    def from_env(cls, env: dict[str, str] | None = None) -> "ReceiverConfig":
        env = env if env is not None else os.environ
        tenant_id = env.get("M365_TENANT_ID", "")
        app_id = env.get("M365_BOT_APP_ID") or env.get("M365_BOT_CLIENT_ID", "")
        return cls(
            app_id=app_id,
            tenant_id=env.get("M365_EXPECTED_TENANT_ID") or tenant_id,
            jwks_mode=env.get("M365_JWKS_MODE", "http"),
            jwks_url=env.get("M365_JWKS_URL", DEFAULT_JWKS_URL),
            jwks_urls=[
                url
                for url in (env.get("M365_JWKS_URLS") or "").split(",")
                if url.strip()
            ]
            or [env.get("M365_JWKS_URL", DEFAULT_JWKS_URL)],
            jwks_file=env.get("M365_JWKS_FILE"),
            queue_backend=env.get("TEAMS_QUEUE_BACKEND", "azure"),
            queue_name=env.get("AZURE_STORAGE_QUEUE_NAME", "teams-activities"),
            storage_connection_string=env.get("AZURE_STORAGE_QUEUE_CONNECTION_STRING"),
            storage_account_url=env.get("AZURE_STORAGE_ACCOUNT_URL"),
        )

    def build_key_source(self) -> KeySource:
        """The validator's key source for this config.

        * ``jwks_mode == "static"`` + ``jwks_file``: a fixed JWKS document
          from disk (offline smoke / tests).
        * one JWKS URL: a single refreshing ``HttpJWKSKeySource``.
        * several JWKS URLs (``M365_JWKS_URLS``): a
          :class:`CompositeJWKSKeySource`  --  a single-tenant bot is signed by
          BOTH the Bot Framework keys and the tenant's Entra keys, and one
          set's misses must not block the other.
        """
        if self.jwks_mode == "static" and self.jwks_file:
            document = json.loads(Path(self.jwks_file).read_text(encoding="utf-8"))
            return StaticJWKSKeySource(document)
        if len(self.jwks_urls) == 1:
            return HttpJWKSKeySource(self.jwks_urls[0])
        return CompositeJWKSKeySource([HttpJWKSKeySource(url) for url in self.jwks_urls])
