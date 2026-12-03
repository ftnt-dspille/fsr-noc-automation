"""Queue abstraction between the receiver and the workstation listener.

``QueueSink`` is the whole contract the receiver and the poller code against.
Two implementations:

* ``InMemoryQueueSink`` -- tests and the offline smoke. Faithful enough to be
  meaningful: FIFO, at-least-once redelivery after the visibility timeout,
  dequeue_count tracking, and a poison side list.
* ``AzureStorageQueueSink`` -- the real handoff (Azure Storage Queue). The
  azure-storage-queue client is constructed lazily on first use, never at
  import, so importing this module offline is safe.

Poison handling is DIY for external listeners (design lock #7): on
``dequeue_count > N`` the poller copies the message to ``<queue>-poison`` and
deletes the original.
"""

from __future__ import annotations

import logging
import threading
import time
import uuid
from typing import Any, Protocol

from pydantic import BaseModel

logger = logging.getLogger(__name__)


class QueueMessage(BaseModel):
    """One received queue message (typed contract between sink and poller)."""

    id: str
    content: str
    dequeue_count: int = 1
    # Opaque handle (Azure pop receipt / InMemory inflight token). The sink
    # that produced the message interprets it.
    receipt: Any = None


class QueueSink(Protocol):
    def put(self, content: str) -> None: ...

    def receive(
        self, max_messages: int = 1, visibility_timeout: float = 300.0
    ) -> list[QueueMessage]: ...

    def delete(self, message: QueueMessage) -> None: ...

    def send_to_poison(self, message: QueueMessage) -> None: ...


class InMemoryQueueSink:
    """Thread-safe in-memory queue with at-least-once semantics.

    ``receive`` removes messages from the ready queue into an in-flight set;
    messages whose visibility timeout lapses reappear on the next receive.
    ``delete`` removes them for good; ``send_to_poison`` copies to the poison
    list first. ``poison`` and ``delivered`` are exposed for test assertions.
    """

    def __init__(self, name: str = "teams-activities"):
        self.name = name
        self.poison_name = f"{name}-poison"
        self._lock = threading.Lock()
        self._ready: list[QueueMessage] = []
        self._inflight: dict[str, tuple[QueueMessage, float]] = {}
        self.poison: list[str] = []

    def _new_id(self) -> str:
        # uuid4 alone is collision-proof; no lock needed here (and none may be
        # taken: callers already hold self._lock).
        return uuid.uuid4().hex

    def put(self, content: str) -> None:
        with self._lock:
            self._ready.append(QueueMessage(id=self._new_id(), content=content, dequeue_count=0))

    def _revive_expired_locked(self, now: float) -> None:
        expired = [mid for mid, (_, due) in self._inflight.items() if due <= now]
        for mid in expired:
            message, _ = self._inflight.pop(mid)
            self._ready.append(message)

    def receive(
        self, max_messages: int = 1, visibility_timeout: float = 300.0
    ) -> list[QueueMessage]:
        received: list[QueueMessage] = []
        with self._lock:
            self._revive_expired_locked(time.time())
            while self._ready and len(received) < max_messages:
                message = self._ready.pop(0)
                message.dequeue_count += 1
                self._inflight[message.id] = (message, time.time() + visibility_timeout)
                received.append(message)
        return received

    def delete(self, message: QueueMessage) -> None:
        with self._lock:
            self._inflight.pop(message.id, None)

    def send_to_poison(self, message: QueueMessage) -> None:
        with self._lock:
            self._inflight.pop(message.id, None)
            self.poison.append(message.content)
        logger.warning("message %s moved to %s", message.id, self.poison_name)

    # -- test/diagnostic helpers ------------------------------------------
    def pending_count(self) -> int:
        with self._lock:
            self._revive_expired_locked(time.time())
            return len(self._ready) + len(self._inflight)

    def drain(self) -> list[dict[str, Any]]:
        """Pop everything currently pending (visible or in flight)."""
        out: list[dict[str, Any]] = []
        while True:
            batch = self.receive(max_messages=32, visibility_timeout=0.001)
            if not batch:
                break
            out.extend(
                {"id": m.id, "content": m.content, "dequeue_count": m.dequeue_count}
                for m in batch
            )
            for m in batch:
                self.delete(m)
        return out


class AzureStorageQueueSink:
    """Azure Storage Queue implementation of ``QueueSink``.

    Construction only stores configuration -- the azure-storage-queue client
    is created on first use (never at import), so this class can be imported
    and configured on machines without Azure reachable.

    Auth: ``connection_string`` (Storage Queue Data plane) or, for Entra auth,
    ``account_url`` plus a ``credential`` (DefaultAzureCredential / client
    secret credential). Design lock #7: the listener's SP is Storage Queue
    Data Message Processor at queue scope; the function app's MI is Sender.
    """

    def __init__(
        self,
        queue_name: str = "teams-activities",
        connection_string: str | None = None,
        account_url: str | None = None,
        credential: Any = None,
        message_visibility_timeout: float = 300.0,
    ):
        if not connection_string and not account_url:
            raise ValueError(
                "AzureStorageQueueSink needs AZURE_STORAGE_QUEUE_CONNECTION_STRING "
                "or AZURE_STORAGE_ACCOUNT_URL"
            )
        self.queue_name = queue_name
        self.poison_queue_name = f"{queue_name}-poison"
        self.connection_string = connection_string
        self.account_url = account_url
        self.credential = credential
        self.message_visibility_timeout = message_visibility_timeout
        self._service: Any = None
        self._receivers: dict[str, Any] = {}

    def _get_service(self) -> Any:
        if self._service is None:
            from azure.storage.queue import QueueServiceClient

            if self.connection_string:
                self._service = QueueServiceClient.from_connection_string(
                    self.connection_string
                )
            else:
                credential = self.credential
                if credential is None:
                    # Entra/managed-identity path (design lock #7): the
                    # function app's MI authenticates with DefaultAzureCredential.
                    from azure.identity import DefaultAzureCredential

                    credential = DefaultAzureCredential()
                self._service = QueueServiceClient(
                    account_url=self.account_url, credential=credential
                )
        return self._service

    def _get_queue_client(self, name: str) -> Any:
        service = self._get_service()
        if name not in self._receivers:
            # NO create_queue here: the function MI holds only Storage Queue
            # Data Message Sender (design lock #7), which cannot create
            # queues -- the eager create made every first delivery fail with
            # AuthorizationFailure (live-verified: PUT /<queue> -> 403). The
            # queues are infrastructure, provisioned by the respin script.
            client = service.get_queue_client(name)
            self._receivers[name] = client
        return self._receivers[name]

    def put(self, content: str) -> None:
        self._get_queue_client(self.queue_name).send_message(content)

    def receive(
        self, max_messages: int = 1, visibility_timeout: float | None = None
    ) -> list[QueueMessage]:
        client = self._get_queue_client(self.queue_name)
        timeout = (
            self.message_visibility_timeout if visibility_timeout is None else visibility_timeout
        )
        messages = list(
            client.receive_messages(messages_per_page=max_messages, visibility_timeout=timeout)
        )
        return [
            QueueMessage(
                id=m.id,
                content=m.content,
                dequeue_count=m.dequeue_count or 1,
                receipt=m,
            )
            for m in messages
        ]

    def delete(self, message: QueueMessage) -> None:
        self._get_queue_client(self.queue_name).delete_message(message.receipt)

    def send_to_poison(self, message: QueueMessage) -> None:
        logger.warning("message %s moved to %s", message.id, self.poison_queue_name)
        self._get_queue_client(self.poison_queue_name).send_message(message.content)
        self.delete(message)
