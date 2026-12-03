"""JWT validator: issuer allow-list, aud, RS256/JWKS, serviceurl claim, skew."""

from __future__ import annotations

import time

import pytest

from receiver.jwt_validator import JwtRejection
from tests.conftest import (
    APP_ID,
    ISSUER_LOGIN_V2,
    ISSUER_STS,
    KID,
    SERVICE_URL,
    TENANT_ID,
    mint,
)

# --- accepted issuer forms (all three) ---------------------------------------


def test_accepts_botframework_issuer(validator, trusted_key):
    claims = validator.validate(
        mint(trusted_key), service_url=SERVICE_URL
    )
    assert claims.aud == APP_ID


def test_accepts_sts_windows_net_issuer_form(validator, trusted_key):
    claims = validator.validate(
        mint(trusted_key, iss=ISSUER_STS, tid=TENANT_ID), service_url=SERVICE_URL
    )
    assert claims.tid == TENANT_ID


def test_accepts_login_microsoftonline_v2_issuer_form(validator, trusted_key):
    claims = validator.validate(
        mint(trusted_key, iss=ISSUER_LOGIN_V2, tid=TENANT_ID), service_url=SERVICE_URL
    )
    assert claims.tid == TENANT_ID


def test_allowed_issuers_are_exactly_the_locked_three(validator):
    assert validator.allowed_issuers() == (
        "https://api.botframework.com",
        f"https://sts.windows.net/{TENANT_ID}/",
        f"https://login.microsoftonline.com/{TENANT_ID}/v2.0",
    )


# --- rejections --------------------------------------------------------------


def test_rejects_wrong_audience(validator, trusted_key):
    token = mint(trusted_key, aud="some-other-app-id")
    with pytest.raises(JwtRejection) as excinfo:
        validator.validate(token, service_url=SERVICE_URL)
    assert excinfo.value.status_code == 401


def test_rejects_expired_token(validator, trusted_key):
    token = mint(trusted_key, now=int(time.time()) - 700, expires_in=60)
    with pytest.raises(JwtRejection) as excinfo:
        validator.validate(token, service_url=SERVICE_URL)
    assert excinfo.value.status_code == 401


def test_accepts_token_expiring_within_clock_skew(validator, trusted_key):
    # 5 min skew: expired 200s ago is still accepted.
    token = mint(trusted_key, now=int(time.time()) - 400, expires_in=200)
    validator.validate(token, service_url=SERVICE_URL)


def test_rejects_token_expired_beyond_clock_skew(validator, trusted_key):
    token = mint(trusted_key, now=int(time.time()) - 1200, expires_in=600)
    with pytest.raises(JwtRejection) as excinfo:
        validator.validate(token, service_url=SERVICE_URL)
    assert excinfo.value.status_code == 401


def test_rejects_serviceurl_claim_mismatch(validator, trusted_key):
    token = mint(trusted_key, serviceurl="https://smba.trafficmanager.net/emea/")
    with pytest.raises(JwtRejection) as excinfo:
        validator.validate(token, service_url=SERVICE_URL)
    assert excinfo.value.status_code == 403


def test_rejects_missing_serviceurl_claim(validator, trusted_key):
    token = mint(trusted_key, serviceurl=None)
    with pytest.raises(JwtRejection) as excinfo:
        validator.validate(token, service_url=SERVICE_URL)
    assert excinfo.value.status_code == 403


def test_rejects_serviceurl_when_body_has_none(validator, trusted_key):
    token = mint(trusted_key)
    with pytest.raises(JwtRejection) as excinfo:
        validator.validate(token, service_url=None)
    assert excinfo.value.status_code == 403


def test_rejects_wrong_signature(validator, trusted_key, rogue_key):
    # Correct kid, but signed by a key that is not in the JWKS.
    token = mint(rogue_key, kid=KID)
    with pytest.raises(JwtRejection) as excinfo:
        validator.validate(token, service_url=SERVICE_URL)
    assert excinfo.value.status_code == 401


def test_rejects_unknown_issuer(validator, trusted_key):
    token = mint(trusted_key, iss="https://evil.example.com")
    with pytest.raises(JwtRejection) as excinfo:
        validator.validate(token, service_url=SERVICE_URL)
    assert excinfo.value.status_code == 401


def test_rejects_issuer_of_another_tenant(validator, trusted_key):
    token = mint(
        trusted_key,
        iss="https://sts.windows.net/22222222-2222-2222-2222-222222222222/",
        tid="22222222-2222-2222-2222-222222222222",
    )
    with pytest.raises(JwtRejection) as excinfo:
        validator.validate(token, service_url=SERVICE_URL)
    assert excinfo.value.status_code == 401


def test_rejects_entra_token_with_tid_mismatch(validator, trusted_key):
    token = mint(trusted_key, iss=ISSUER_STS, tid="22222222-2222-2222-2222-222222222222")
    with pytest.raises(JwtRejection) as excinfo:
        validator.validate(token, service_url=SERVICE_URL)
    assert excinfo.value.status_code == 403


def test_rejects_entra_token_without_tid(validator, trusted_key):
    token = mint(trusted_key, iss=ISSUER_LOGIN_V2, tid=None)
    with pytest.raises(JwtRejection) as excinfo:
        validator.validate(token, service_url=SERVICE_URL)
    assert excinfo.value.status_code == 403


def test_rejects_non_rs256_algorithm(validator, trusted_key):
    token = mint(trusted_key, alg="HS256")
    with pytest.raises(JwtRejection) as excinfo:
        validator.validate(token, service_url=SERVICE_URL)
    assert excinfo.value.status_code == 401


def test_rejects_token_without_kid(validator, trusted_key):
    token = mint(trusted_key, kid=None)
    with pytest.raises(JwtRejection) as excinfo:
        validator.validate(token, service_url=SERVICE_URL)
    assert excinfo.value.status_code == 401


def test_rejects_unknown_kid(validator, trusted_key):
    token = mint(trusted_key, kid="no-such-key")
    with pytest.raises(JwtRejection) as excinfo:
        validator.validate(token, service_url=SERVICE_URL)
    assert excinfo.value.status_code == 401


def test_rejects_garbage_token(validator):
    with pytest.raises(JwtRejection) as excinfo:
        validator.validate("not-a-jwt", service_url=SERVICE_URL)
    assert excinfo.value.status_code == 401
