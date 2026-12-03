"""Pluggable JWKS key sources for inbound Bot Framework token validation.

The Bot Framework publishes its signing keys at
https://login.botframework.com/v1/.well-known/keys. The validator never talks
to the network itself: it asks a ``KeySource`` for the JWK matching a token's
``kid``. That seam is what keeps every test offline (tests inject a
``StaticJWKSKeySource`` built from a locally generated RSA keypair) while the
production path stays a plain HTTP fetch with a 24 h refresh (design lock #2).

JWKs are typed (:class:`Jwk`): ``kid`` is required (sources index by it),
every other member is optional so RSA and EC keys both load. A malformed key
in an HTTP-fetched document is skipped with a warning  --  one bad key never
takes down the whole key set.

Production alternative note (README): the Microsoft 365 Agents SDK ships
``JwtAuthorizationMiddleware`` which does all of this for you. We implement it
by hand here because the offline tests need injectable keys and because the
SDK's issuer/serviceUrl defaults are opt-in (design lock #2).
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Callable, Protocol

import requests
from pydantic import BaseModel, ConfigDict, ValidationError

logger = logging.getLogger(__name__)

DEFAULT_JWKS_URL = "https://login.botframework.com/v1/.well-known/keys"
# Design lock #2: JWKS refresh <= 24 h.
DEFAULT_REFRESH_AFTER_SECONDS = 24 * 60 * 60
# When a token carries an unknown kid, retry the fetch at most this often
# (key rotation happens between full refreshes).
DEFAULT_UNKNOWN_KID_REFETCH_SECONDS = 300


class Jwk(BaseModel):
    """A JSON Web Key from a JWKS document (typed contract).

    ``kid`` is required  --  both sources index by it and the validator looks
    keys up by the token's ``kid`` header. Everything else is optional so the
    model tolerates RSA and EC members alike; only RSA keys are converted
    (``jwk_to_public_key``), matching the Bot Framework's RS256 keys.
    """

    model_config = ConfigDict(extra="ignore")

    kid: str
    kty: str | None = None
    use: str | None = None
    alg: str | None = None
    # RSA members
    n: str | None = None
    e: str | None = None
    d: str | None = None
    p: str | None = None
    q: str | None = None
    dp: str | None = None
    dq: str | None = None
    qi: str | None = None
    # EC members
    crv: str | None = None
    x: str | None = None
    y: str | None = None
    # X.509 members
    x5c: list[str] | None = None
    x5t: str | None = None
    x5u: str | None = None
    # JWK member restrictions (e.g. ["verify"])  --  carried, not enforced
    key_ops: list[str] | None = None

    def to_json(self) -> str:
        """The JSON form PyJWT's ``RSAAlgorithm.from_jwk`` consumes."""
        return self.model_dump_json(exclude_none=True)


class KeySource(Protocol):
    """Returns the JWK for a token's ``kid``, or None when unknown."""

    def get_key(self, kid: str) -> Jwk | None: ...


class CompositeJWKSKeySource:
    """Tries each child ``KeySource`` in order; first hit wins.

    Needed because a single-tenant bot receives inbound tokens signed by BOTH
    key sets: Bot Framework's (login.botframework.com  --  the api.botframework.com
    issuer form) and the tenant's own Entra keys (the sts.windows.net/<tid>/
    and login.microsoftonline.com/<tid>/v2.0 issuer forms both validate against
    the tenant's discovery keys). Each child caches and refreshes
    independently, so an unknown kid in one set does not stop the other set
    from answering.
    """

    def __init__(self, sources: list[KeySource]):
        if not sources:
            raise ValueError("CompositeJWKSKeySource needs at least one source")
        self._sources = sources

    def get_key(self, kid: str) -> Jwk | None:
        for source in self._sources:
            key = source.get_key(kid)
            if key is not None:
                return key
        return None


class StaticJWKSKeySource:
    """A fixed JWKS document. Tests and the offline smoke use this."""

    def __init__(self, jwks: dict):
        if "keys" not in jwks:
            raise ValueError("JWKS document must have a 'keys' array")
        self._keys: dict[str, Jwk] = {}
        for key in jwks["keys"]:
            if not key.get("kid"):
                continue
            self._keys[key["kid"]] = Jwk.model_validate(key)

    def get_key(self, kid: str) -> Jwk | None:
        return self._keys.get(kid)


class HttpJWKSKeySource:
    """Fetches the JWKS over HTTP, cached and refreshed at most every 24 h.

    Thread-safe. An unknown ``kid`` triggers one opportunistic refetch at most
    every ``unknown_kid_refetch_after`` seconds so key rotation is picked up
    without letting a burst of bad tokens hammer the endpoint. A failed fetch
    keeps serving the previously fetched keys.
    """

    def __init__(
        self,
        url: str = DEFAULT_JWKS_URL,
        *,
        refresh_after: float = DEFAULT_REFRESH_AFTER_SECONDS,
        unknown_kid_refetch_after: float = DEFAULT_UNKNOWN_KID_REFETCH_SECONDS,
        session: requests.Session | None = None,
        timeout: float = 10.0,
        now: Callable[[], float] = time.time,
    ):
        self.url = url
        self.refresh_after = refresh_after
        self.unknown_kid_refetch_after = unknown_kid_refetch_after
        self.timeout = timeout
        self._session = session or requests.Session()
        self._now = now
        self._lock = threading.Lock()
        self._keys: dict[str, Jwk] | None = None
        self._fetched_at: float = float("-inf")

    def get_key(self, kid: str) -> Jwk | None:
        with self._lock:
            now = self._now()
            stale = self._keys is None or (now - self._fetched_at) >= self.refresh_after
            unknown = (
                self._keys is not None
                and kid not in self._keys
                and (now - self._fetched_at) >= self.unknown_kid_refetch_after
            )
            if stale or unknown:
                self._fetch_locked(now)
            return (self._keys or {}).get(kid)

    def _fetch_locked(self, now: float) -> None:
        try:
            response = self._session.get(self.url, timeout=self.timeout)
            response.raise_for_status()
            document = response.json()
        except Exception:  # noqa: BLE001 - keep serving stale keys on any failure
            logger.exception("JWKS fetch failed for %s; keeping cached keys", self.url)
            if self._keys is None:
                self._fetched_at = now  # back off before the next attempt
            return
        keys: dict[str, Jwk] = {}
        for key in document.get("keys", []):
            if not key.get("kid"):
                continue
            try:
                keys[key["kid"]] = Jwk.model_validate(key)
            except ValidationError:
                # One malformed key must not take down the whole key set.
                logger.warning("skipping malformed JWK %r from %s", key.get("kid"), self.url)
        self._keys = keys
        self._fetched_at = now
        logger.info("JWKS refreshed from %s (%d keys)", self.url, len(keys))


def jwk_to_public_key(jwk: Jwk):
    """Convert a JWK to a cryptography public key for PyJWT."""
    from jwt.algorithms import RSAAlgorithm

    return RSAAlgorithm.from_jwk(jwk.to_json())
