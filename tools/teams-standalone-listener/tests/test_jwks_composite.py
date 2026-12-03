"""Composite + multi-URL JWKS coverage.

A single-tenant bot receives inbound tokens signed by BOTH key sets: the
tenant's Entra keys (issuers sts.windows.net/<tid>/ and
login.microsoftonline.com/<tid>/v2.0) and, for the api.botframework.com
issuer form, the Bot Framework keys (login.botframework.com). The composite
key source must answer a kid from either set without one set's misses
blocking the other.
"""

from receiver.config import DEFAULT_JWKS_URL, ReceiverConfig
from receiver.jwks import (
    CompositeJWKSKeySource,
    HttpJWKSKeySource,
    StaticJWKSKeySource,
)


def _jwks(kid: str) -> dict:
    return {"keys": [{"kid": kid, "kty": "RSA", "n": "x", "e": "AQAB"}]}


def test_composite_finds_key_in_first_source():
    first = StaticJWKSKeySource(_jwks("bf-key"))
    second = StaticJWKSKeySource(_jwks("entra-key"))
    composite = CompositeJWKSKeySource([first, second])
    assert composite.get_key("bf-key") == first.get_key("bf-key")


def test_composite_finds_key_in_second_source():
    first = StaticJWKSKeySource(_jwks("bf-key"))
    second = StaticJWKSKeySource(_jwks("entra-key"))
    composite = CompositeJWKSKeySource([first, second])
    assert composite.get_key("entra-key") == second.get_key("entra-key")


def test_composite_unknown_kid_returns_none():
    composite = CompositeJWKSKeySource(
        [StaticJWKSKeySource(_jwks("a")), StaticJWKSKeySource(_jwks("b"))]
    )
    assert composite.get_key("missing") is None


def test_composite_requires_at_least_one_source():
    import pytest

    with pytest.raises(ValueError):
        CompositeJWKSKeySource([])


def test_config_parses_jwks_urls_list():
    config = ReceiverConfig.from_env(
        {
            "M365_BOT_CLIENT_ID": "app",
            "M365_TENANT_ID": "tid",
            "M365_JWKS_URLS": "https://login.botframework.com/v1/.well-known/keys,"
            "https://login.microsoftonline.com/tid/discovery/v2.0/keys",
        }
    )
    assert len(config.jwks_urls) == 2
    source = config.build_key_source()
    assert isinstance(source, CompositeJWKSKeySource)


def test_config_defaults_to_single_bf_source():
    config = ReceiverConfig.from_env({"M365_BOT_CLIENT_ID": "app", "M365_TENANT_ID": "tid"})
    assert config.jwks_urls == [DEFAULT_JWKS_URL]
    source = config.build_key_source()
    assert isinstance(source, HttpJWKSKeySource)
