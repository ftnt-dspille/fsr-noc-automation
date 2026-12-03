"""Queue contract test against Azurite -- ONLY when azurite is available.

Availability is probed without installing anything: a global ``azurite``
binary on PATH, or ``npx --no-install azurite`` (which refuses to download).
If neither exists the tests skip; npm/docker packages are never installed
from here.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import time

import pytest

from receiver.queueing import AzureStorageQueueSink


def _azurite_available() -> bool:
    if shutil.which("azurite"):
        return True
    try:
        probe = subprocess.run(
            ["npx", "--no-install", "azurite", "--version"],
            capture_output=True,
            timeout=20,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return probe.returncode == 0


pytestmark = pytest.mark.skipif(
    not _azurite_available(),
    reason="azurite not available (npx azurite would install npm packages; skipped)",
)

QUEUE_NAME = "teams-activities-contract"
CONNECTION_STRING = (
    "DefaultEndpointsProtocol=http;"
    "AccountName=devstoreaccount1;"
    "AccountKey=Eby8vdM02xNOcqFlqUwJPLlmEtlCDXJ1OUzFT50uSRZ6IFsuFq2UVErCz4I6tq"
    "/K1SZFPTOtr/KBHBeksoGMGw==;"
    "QueueEndpoint=http://127.0.0.1:{port}/devstoreaccount1;"
)


@pytest.fixture(scope="module")
def azurite():
    """Start azurite (queue only) on a free loopback port."""
    port = _free_port()
    process = subprocess.Popen(
        ["azurite", "--queueHost", "127.0.0.1", "--queuePort", str(port)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    connection_string = CONNECTION_STRING.format(port=port)
    deadline = time.time() + 30
    while time.time() < deadline:
        try:
            sink = AzureStorageQueueSink(queue_name=QUEUE_NAME, connection_string=connection_string)
            sink.receive(max_messages=1)
            break
        except Exception:  # noqa: BLE001 - not up yet
            if process.poll() is not None:
                raise
            time.sleep(0.3)
    else:
        process.terminate()
        raise RuntimeError("azurite did not become ready in 30s")
    yield connection_string
    process.terminate()
    process.wait(timeout=10)


def _free_port() -> int:
    import socket

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def test_put_receive_delete_roundtrip(azurite):
    sink = AzureStorageQueueSink(queue_name=QUEUE_NAME, connection_string=azurite)
    activity = json.dumps({"id": "contract-1", "type": "message"})

    sink.put(activity)
    batch = sink.receive(max_messages=5)
    assert len(batch) == 1
    assert batch[0].content == activity
    assert batch[0].dequeue_count == 1

    sink.delete(batch[0])
    assert sink.receive(max_messages=5) == []


def test_poison_copy_then_delete(azurite):
    sink = AzureStorageQueueSink(queue_name=QUEUE_NAME, connection_string=azurite)
    sink.put(json.dumps({"id": "contract-poison"}))
    (message,) = sink.receive(max_messages=1)

    sink.send_to_poison(message)

    poison = AzureStorageQueueSink(
        queue_name=f"{QUEUE_NAME}-poison", connection_string=azurite
    )
    (poisoned,) = poison.receive(max_messages=1)
    assert json.loads(poisoned.content)["id"] == "contract-poison"
    poison.delete(poisoned)
