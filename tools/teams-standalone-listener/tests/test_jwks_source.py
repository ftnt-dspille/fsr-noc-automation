"""HttpJWKSKeySource refresh behavior with a fake session + fake clock."""

from __future__ import annotations

from receiver.jwks import HttpJWKSKeySource
from tests.conftest import jwk_for, make_keypair


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload

    def raise_for_status(self) -> None:
        pass

    def json(self):
        return self.payload


class FakeSession:
    def __init__(self, payload):
        self.payload = payload
        self.calls = 0

    def get(self, url, timeout=None):
        self.calls += 1
        return FakeResponse(self.payload)


class FakeClock:
    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t


def make_source(clock: FakeClock, payload) -> tuple[HttpJWKSKeySource, FakeSession]:
    session = FakeSession(payload)
    source = HttpJWKSKeySource(
        "https://jwks.example/keys", session=session, refresh_after=86400, now=clock
    )
    return source, session


def test_fetches_once_and_serves_cached_keys():
    key = make_keypair()
    jwk = jwk_for(key, "kid-1")
    source, session = make_source(FakeClock(), {"keys": [jwk]})

    assert source.get_key("kid-1").model_dump(exclude_none=True) == jwk
    assert source.get_key("kid-1").model_dump(exclude_none=True) == jwk
    assert session.calls == 1  # cached


def test_refresh_after_24h():
    key = make_keypair()
    jwk = jwk_for(key, "kid-1")
    clock = FakeClock()
    source, session = make_source(clock, {"keys": [jwk]})

    source.get_key("kid-1")
    clock.t = 86400 * 2  # well past refresh_after
    source.get_key("kid-1")
    assert session.calls == 2


def test_unknown_kid_triggers_throttled_refetch():
    key1, key2 = make_keypair(), make_keypair()
    clock = FakeClock()
    session = FakeSession({"keys": [jwk_for(key1, "kid-1")]})
    source = HttpJWKSKeySource(
        "u", session=session, refresh_after=86400, unknown_kid_refetch_after=300, now=clock
    )

    assert source.get_key("kid-1") is not None
    assert source.get_key("kid-2") is None
    assert session.calls == 1  # refetch throttled: too soon after the first fetch

    clock.t = 400
    session.payload = {"keys": [jwk_for(key1, "kid-1"), jwk_for(key2, "kid-2")]}
    assert source.get_key("kid-2") is not None  # rotation picked up
    assert session.calls == 2
