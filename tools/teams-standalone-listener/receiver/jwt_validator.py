"""Inbound Bot Framework JWT validation, implemented by hand with PyJWT.

Spec (design lock #2, from the deep-research report + Bot Framework connector
auth docs):

* Bearer token required; RS256 only; signature checked against the JWKS key
  matching the token's ``kid``.
* ``aud`` must equal our bot app id.
* Issuer allow-list (exactly)::

      https://api.botframework.com
      https://sts.windows.net/<tenant_id>/
      https://login.microsoftonline.com/<tenant_id>/v2.0

  Anything else is rejected. Entra-form issuers must also carry ``tid`` equal
  to our tenant id.
* The ``serviceurl`` claim must equal the activity body's ``serviceUrl``
  (anti confused-deputy; design locks #2 and #8). Failure is a 403.
* 5 minute clock skew allowance; JWKS refresh <= 24 h (see ``jwks.py``).
* Every real inbound token has iss/aud/tid/serviceurl/ver logged (feeds the
  delivery-matrix work).

Status mapping: authentication failures (malformed/expired/bad signature/wrong
aud/unknown issuer) are 401; authenticated-but-not-allowed (tenant mismatch,
serviceUrl mismatch) are 403.

Production alternative: the Microsoft 365 Agents SDK's
``jwt_authorization_middleware`` implements this matrix (issuer validation is
opt-in and serviceUrl enforcement is off by default -- which is exactly why
the allow-list and claim check live here in our own code).
"""

from __future__ import annotations

import logging
from typing import Any

import jwt
from pydantic import BaseModel, ConfigDict

from receiver.jwks import KeySource, jwk_to_public_key

logger = logging.getLogger(__name__)

BOTFRAMEWORK_ISSUER = "https://api.botframework.com"
STS_WINDOWS_TEMPLATE = "https://sts.windows.net/{tenant}/"
LOGIN_V2_TEMPLATE = "https://login.microsoftonline.com/{tenant}/v2.0"

DEFAULT_LEEWAY_SECONDS = 300  # design lock #2: 5 min clock skew
REQUIRED_ALGORITHM = "RS256"


class JwtRejection(Exception):
    """Raised for any inbound-token failure; carries the HTTP status."""

    def __init__(self, message: str, status_code: int = 401):
        super().__init__(message)
        self.status_code = status_code


def unauthorized(message: str) -> JwtRejection:
    return JwtRejection(message, status_code=401)


def forbidden(message: str) -> JwtRejection:
    return JwtRejection(message, status_code=403)


class JwtValidatorConfig(BaseModel):
    """Validator settings (frozen: configuration, not state)."""

    model_config = ConfigDict(frozen=True)

    app_id: str
    tenant_id: str
    leeway_seconds: int = DEFAULT_LEEWAY_SECONDS


class JwtClaims(BaseModel):
    """The validated token's claims, typed for the decisions we make on them.

    Only the claims the validator acts on are modeled; everything else is
    ignored. ``serviceurl`` drives the confused-deputy guard (design lock #8),
    ``tid`` the tenant check for Entra-issued tokens.
    """

    model_config = ConfigDict(extra="ignore")

    iss: str = ""
    aud: str | list[str] | None = None
    tid: str | None = None
    appid: str | None = None
    serviceurl: str | None = None
    ver: str | None = None
    nonce: str | None = None


class BotFrameworkJwtValidator:
    """Validates Bot Framework -> bot bearer tokens against our design locks."""

    def __init__(self, config: JwtValidatorConfig, key_source: KeySource):
        self.config = config
        self.key_source = key_source
        self._key_cache: dict[str, Any] = {}

    def allowed_issuers(self) -> tuple[str, ...]:
        tenant = self.config.tenant_id
        return (
            BOTFRAMEWORK_ISSUER,
            STS_WINDOWS_TEMPLATE.format(tenant=tenant),
            LOGIN_V2_TEMPLATE.format(tenant=tenant),
        )

    @staticmethod
    def _is_entra_issuer(issuer: str) -> bool:
        return issuer.startswith("https://sts.windows.net/") or issuer.startswith(
            "https://login.microsoftonline.com/"
        )

    def _signing_key(self, kid: str):
        if kid in self._key_cache:
            return self._key_cache[kid]
        jwk = self.key_source.get_key(kid)
        if jwk is None:
            return None
        key = jwk_to_public_key(jwk)
        self._key_cache[kid] = key
        return key

    def validate(self, token: str, service_url: str | None) -> JwtClaims:
        """Validate one bearer token; returns its claims or raises JwtRejection.

        ``service_url`` is the activity body's serviceUrl; a mismatch with the
        token's ``serviceurl`` claim is rejected with 403 (confused-deputy
        guard). Pass None only when the caller has already 400'd a body
        without one.
        """
        try:
            header = jwt.get_unverified_header(token)
        except jwt.PyJWTError as exc:
            raise unauthorized(f"malformed token: {exc}") from exc

        if header.get("alg") != REQUIRED_ALGORITHM:
            raise unauthorized(f"algorithm not allowed: {header.get('alg')!r}")
        kid = header.get("kid")
        if not kid:
            raise unauthorized("token header has no kid")

        key = self._signing_key(kid)
        if key is None:
            raise unauthorized(f"unknown signing key (kid={kid!r})")

        try:
            claims_dict: dict[str, Any] = jwt.decode(
                token,
                key=key,
                algorithms=[REQUIRED_ALGORITHM],
                audience=self.config.app_id,
                leeway=self.config.leeway_seconds,
                options={
                    # issuer is checked against OUR allow-list below, not a
                    # single PyJWT issuer string.
                    "verify_iss": False,
                    "require": ["exp"],
                },
            )
        except jwt.ExpiredSignatureError as exc:
            raise unauthorized("token expired") from exc
        except jwt.InvalidAudienceError as exc:
            raise unauthorized(f"wrong audience: {exc}") from exc
        except jwt.MissingRequiredClaimError as exc:
            raise unauthorized(f"missing required claim: {exc}") from exc
        except jwt.PyJWTError as exc:
            raise unauthorized(f"token validation failed: {exc}") from exc
        claims = JwtClaims.model_validate(claims_dict)

        issuer = claims.iss
        if issuer not in self.allowed_issuers():
            raise unauthorized(f"issuer not allowed: {issuer!r}")

        if self._is_entra_issuer(issuer):
            tid = claims.tid
            if not tid:
                raise forbidden("Entra-issued token carries no tid claim")
            if tid != self.config.tenant_id:
                raise forbidden(f"tid {tid!r} is not our tenant")

        token_service_url = claims.serviceurl
        if not token_service_url:
            raise forbidden("token carries no serviceurl claim")
        if service_url is None or token_service_url != service_url:
            raise forbidden("token serviceurl claim does not match the activity serviceUrl")

        logger.info(
            "inbound token: iss=%r aud=%r tid=%r serviceurl=%r ver=%r",
            issuer,
            claims.aud,
            claims.tid,
            token_service_url,
            claims.ver,
        )
        return claims
