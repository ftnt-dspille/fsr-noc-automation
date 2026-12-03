#!/usr/bin/env python3
"""Offline smoke: run the real receiver over real HTTP on 127.0.0.1 and watch
a fabricated card-click activity land in the (InMemory) queue.

No network beyond localhost, no secrets: an RSA keypair is generated in
memory, its JWKS is injected as the receiver's key source, and the activity
is signed with the matching key -- the same fabrication shape
a real Teams click produces.

    .venv/bin/python scripts/smoke_receiver.py
"""

from __future__ import annotations

import json
import logging
import sys
import threading
import time
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")

import jwt
import requests
import uvicorn
from cryptography.hazmat.primitives.asymmetric import rsa

from receiver.app import create_app
from receiver.jwt_validator import BOTFRAMEWORK_ISSUER, JwtValidatorConfig, BotFrameworkJwtValidator
from receiver.jwks import StaticJWKSKeySource
from receiver.queueing import InMemoryQueueSink

# Fabricated click fixture -- the exact activity shape from
# Fixture shape: a replayed real Teams card click.
ACTIVITY = {
    "id": f"smoke-{uuid.uuid4().hex[:8]}",
    "type": "message",
    "channelId": "msteams",
    "serviceUrl": "https://smba.trafficmanager.net/amer/",
    "from": {
        "id": "29:1simUser",
        "name": "Sim Teamside User",
        "aadObjectId": "aad-object-sim-0001",
    },
    "conversation": {"id": "19:smokethread@thread.tacv2"},
    "recipient": {"id": "smoke-bot"},
    "channelData": {"tenant": {"id": "11111111-1111-1111-1111-111111111111"}},
    "replyToId": "card-message-1",
    "value": {
        "probe_value": "simulated-click",
        "severity": "High",
        "value": "/api/3/workflow_steps/77777777-7777-7777-7777-777777777777",
        "action_id": "429099_1000_3644208",
    },
}

APP_ID = "00000000-0000-0000-0000-0000000000aa"
TENANT_ID = ACTIVITY["channelData"]["tenant"]["id"]


def mint_token(private_key, *, service_url: str) -> str:
    now = int(time.time())
    claims = {
        "aud": APP_ID,
        "iss": BOTFRAMEWORK_ISSUER,
        "sub": APP_ID,
        "serviceurl": service_url,
        "nbf": now - 10,
        "exp": now + 600,
    }
    return jwt.encode(claims, private_key, algorithm="RS256", headers={"kid": "smoke-key-1"})


def main() -> int:
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    from jwt.algorithms import RSAAlgorithm

    jwk = json.loads(RSAAlgorithm.to_jwk(private_key.public_key()))
    jwk["kid"] = "smoke-key-1"
    jwk["alg"] = "RS256"
    jwk["use"] = "sig"

    sink = InMemoryQueueSink(name="teams-activities")
    validator = BotFrameworkJwtValidator(
        JwtValidatorConfig(app_id=APP_ID, tenant_id=TENANT_ID),
        StaticJWKSKeySource({"keys": [jwk]}),
    )
    app = create_app(sink=sink, validator=validator)

    config = uvicorn.Config(app, host="127.0.0.1", port=0, log_level="warning")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.05)

    host, port = server.servers[0].sockets[0].getsockname()[:2]
    base_url = f"http://{host}:{port}"
    try:
        health = requests.get(f"{base_url}/healthz", timeout=5)
        print(f"GET  /healthz      -> {health.status_code} {health.json()}")

        token = mint_token(private_key, service_url=ACTIVITY["serviceUrl"])
        response = requests.post(
            f"{base_url}/api/messages",
            json=ACTIVITY,
            headers={"Authorization": f"Bearer {token}"},
            timeout=5,
        )
        print(f"POST /api/messages -> {response.status_code} {response.json()}")

        unsigned = requests.post(f"{base_url}/api/messages", json=ACTIVITY, timeout=5)
        print(f"POST (no bearer)   -> {unsigned.status_code} {unsigned.json()}")

        queued = sink.drain()
        print(f"queue now holds {len(queued)} item(s); first item == posted body: "
              f"{bool(queued) and json.loads(queued[0]['content']) == ACTIVITY}")
        if queued:
            print("landed activity:", json.dumps(json.loads(queued[0]["content"]), indent=2)[:400])
        ok = response.status_code == 200 and unsigned.status_code == 401 and queued
        print("SMOKE", "PASS" if ok else "FAIL")
        return 0 if ok else 1
    finally:
        server.should_exit = True
        thread.join(timeout=5)


if __name__ == "__main__":
    raise SystemExit(main())
