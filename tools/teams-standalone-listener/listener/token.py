"""Bot Connector REST token: client_credentials from the TENANT endpoint.

Design lock #8 (and research finding 4): the connector's constant.py uses the
``botframework.com`` pseudo-tenant endpoint because Fortinet's app is
multi-tenant; OUR single-tenant bot must fetch from

    https://login.microsoftonline.com/{tenant_id}/oauth2/v2.0/token

with scope ``https://api.botframework.com/.default`` (live-verified: the
botframework.com endpoint fails for single-tenant apps). One token covers
reply/update/delete against any validated serviceUrl.

Plain requests-based fetch with a simple cache (no MSAL dependency); the
cache hands back the cached token until ~5 minutes before expiry. The token
URL is injectable so tests can stub the endpoint offline. The endpoint's
response is validated into :class:`TokenResponse` so a malformed token
document fails loudly (ReplyTokenError) instead of leaking ``None``.
"""

from __future__ import annotations

import threading
import time
from typing import Callable

import requests
from pydantic import BaseModel, ConfigDict, ValidationError

TOKEN_URL_TEMPLATE = "https://login.microsoftonline.com/{tenant_id}/oauth2/v2.0/token"
BOTFRAMEWORK_SCOPE = "https://api.botframework.com/.default"
# Refresh 5 minutes before expiry (design lock #8).
REFRESH_EARLY_SECONDS = 300


class ReplyTokenError(RuntimeError):
    pass


class TokenResponse(BaseModel):
    """The OAuth2 client_credentials token document (typed contract)."""

    model_config = ConfigDict(extra="ignore")

    access_token: str
    token_type: str | None = None
    expires_in: float = 3600.0


class ReplyTokenProvider:
    def __init__(
        self,
        tenant_id: str,
        client_id: str,
        client_secret: str,
        *,
        token_url: str | None = None,
        scope: str = BOTFRAMEWORK_SCOPE,
        session: requests.Session | None = None,
        refresh_early: float = REFRESH_EARLY_SECONDS,
        now: Callable[[], float] = time.time,
    ):
        self.tenant_id = tenant_id
        self.client_id = client_id
        self.client_secret = client_secret
        self.token_url = token_url or TOKEN_URL_TEMPLATE.format(tenant_id=tenant_id)
        self.scope = scope
        self.refresh_early = refresh_early
        self._session = session or requests.Session()
        self._now = now
        self._lock = threading.Lock()
        self._cached_token: str | None = None
        self._expires_at: float = float("-inf")

    def get_token(self) -> str:
        with self._lock:
            if self._cached_token and self._now() < self._expires_at:
                return self._cached_token
            token, expires_in = self._fetch()
            self._cached_token = token
            self._expires_at = self._now() + max(expires_in - self.refresh_early, 0)
            return token

    def _fetch(self) -> tuple[str, float]:
        response = self._session.post(
            self.token_url,
            data={
                "grant_type": "client_credentials",
                "client_id": self.client_id,
                "client_secret": self.client_secret,
                "scope": self.scope,
            },
            timeout=30,
        )
        if response.status_code != 200:
            raise ReplyTokenError(
                f"token endpoint returned {response.status_code}: {response.text[:200]}"
            )
        try:
            parsed = TokenResponse.model_validate(response.json())
        except ValidationError as exc:
            raise ReplyTokenError(
                f"token endpoint returned an unexpected payload: {exc.errors()[0]['msg']}"
            ) from exc
        return parsed.access_token, parsed.expires_in
