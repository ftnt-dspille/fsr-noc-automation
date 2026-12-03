"""Offline test fixtures: RSA keypairs, Bot-Framework-style token minting, a
local HTTP stub server for the token + serviceUrl endpoints.

Everything runs without any external network -- the very reason the JWT
validator takes an injectable KeySource and the token provider takes an
injectable token URL.
"""

from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import quote

import jwt as pyjwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from jwt.algorithms import RSAAlgorithm

from receiver.jwt_validator import BOTFRAMEWORK_ISSUER, JwtValidatorConfig, BotFrameworkJwtValidator
from receiver.jwks import StaticJWKSKeySource

TENANT_ID = "11111111-1111-1111-1111-111111111111"
APP_ID = "00000000-0000-0000-0000-0000000000aa"
SERVICE_URL = "https://smba.trafficmanager.net/amer/"
CONVERSATION_ID = "19:simthread@thread.tacv2"
KID = "test-key-1"

ISSUER_STS = f"https://sts.windows.net/{TENANT_ID}/"
ISSUER_LOGIN_V2 = f"https://login.microsoftonline.com/{TENANT_ID}/v2.0"


def make_keypair() -> rsa.RSAPrivateKey:
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def jwk_for(key: rsa.RSAPrivateKey, kid: str) -> dict[str, Any]:
    jwk = json.loads(RSAAlgorithm.to_jwk(key.public_key()))
    jwk.update({"kid": kid, "alg": "RS256", "use": "sig"})
    return jwk


def mint(
    private_key: rsa.RSAPrivateKey,
    *,
    kid: str | None = KID,
    iss: str = BOTFRAMEWORK_ISSUER,
    aud: str = APP_ID,
    serviceurl: str | None = SERVICE_URL,
    tid: str | None = None,
    now: int | None = None,
    expires_in: int = 600,
    extra: dict[str, Any] | None = None,
    alg: str = "RS256",
) -> str:
    now = int(now if now is not None else time.time())
    claims: dict[str, Any] = {
        "aud": aud,
        "iss": iss,
        "sub": aud,
        "nbf": now - 10,
        "exp": now + expires_in,
    }
    if serviceurl is not None:
        claims["serviceurl"] = serviceurl
    if tid is not None:
        claims["tid"] = tid
    claims.update(extra or {})
    headers: dict[str, Any] = {}
    if kid is not None:
        headers["kid"] = kid
    if alg != "RS256":
        headers["alg"] = alg
    key = private_key if alg == "RS256" else "unit-test-hmac-secret"
    return pyjwt.encode(claims, key, algorithm=alg, headers=headers)


def make_activity(**overrides: Any) -> dict[str, Any]:
    """The exact activity a real card click produces (shape from
    replayed real card click)."""
    activity = {
        "id": "activity-1",
        "type": "message",
        "channelId": "msteams",
        "serviceUrl": SERVICE_URL,
        "from": {
            "id": "29:1simUser",
            "name": "Sim Teamside User",
            "aadObjectId": "aad-object-sim-0001",
        },
        "conversation": {"id": CONVERSATION_ID},
        "recipient": {"id": "bot-1"},
        "channelData": {"tenant": {"id": TENANT_ID}},
        "replyToId": "card-message-1",
        "value": {
            "probe_value": "simulated-click",
            "severity": "High",
            "value": "/api/3/workflow_steps/77777777-7777-7777-7777-777777777777",
            "action_id": "429099_1000_3644208",
        },
    }
    activity.update(overrides)
    return activity


@pytest.fixture(scope="session")
def trusted_key() -> rsa.RSAPrivateKey:
    return make_keypair()


@pytest.fixture(scope="session")
def rogue_key() -> rsa.RSAPrivateKey:
    """A second keypair whose public key is NOT in the JWKS."""
    return make_keypair()


@pytest.fixture(scope="session")
def jwks(trusted_key: rsa.RSAPrivateKey) -> dict[str, Any]:
    return {"keys": [jwk_for(trusted_key, KID)]}


@pytest.fixture
def validator(jwks: dict[str, Any]) -> BotFrameworkJwtValidator:
    return BotFrameworkJwtValidator(
        JwtValidatorConfig(app_id=APP_ID, tenant_id=TENANT_ID),
        StaticJWKSKeySource(jwks),
    )


# --- local HTTP stub server --------------------------------------------------


class _StubHandler(BaseHTTPRequestHandler):
    def _respond(self) -> None:
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else b""
        record = {
            "method": self.command,
            "path": self.path,
            "headers": {k.lower(): v for k, v in self.headers.items()},
            "body": body,
        }
        with self.server.lock:
            self.server.requests.append(record)
        entry = self.server.routes.get((self.command, self.path))
        if entry is None:
            self.send_response(404)
            self.end_headers()
            self.wfile.write(b'{"error": "no such route"}')
            return
        status, payload = entry
        encoded = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)

    do_GET = _respond
    do_POST = _respond
    do_DELETE = _respond
    do_PUT = _respond

    def log_message(self, *args: Any) -> None:  # silence request logging
        pass


class StubServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self):
        super().__init__(("127.0.0.1", 0), _StubHandler)
        self.routes: dict[tuple[str, str], tuple[int, Any]] = {}
        self.requests: list[dict[str, Any]] = []
        self.lock = threading.Lock()

    @property
    def base_url(self) -> str:
        host, port = self.server_address[:2]
        return f"http://{host}:{port}"

    def route(self, method: str, path: str, status: int = 200, body: Any | None = None) -> None:
        self.routes[(method, path)] = (status, body if body is not None else {})

    def calls(self, method: str | None = None, path: str | None = None) -> list[dict[str, Any]]:
        with self.lock:
            return [
                r
                for r in self.requests
                if (method is None or r["method"] == method)
                and (path is None or r["path"] == path)
            ]


@pytest.fixture
def stub_server() -> StubServer:
    server = StubServer()
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()


def conversations_path(conversation_id: str, suffix: str = "") -> str:
    """Build the Bot Connector REST path the listener must hit."""
    path = f"/v3/conversations/{quote(conversation_id, safe='')}/activities"
    if suffix:
        path = f"{path}/{quote(suffix, safe='')}"
    return path
