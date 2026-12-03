"""Default ASGI app for ``uvicorn receiver.main:app`` (and, later, the Azure
Functions AsgiFunctionApp wrapper).

Configuration comes from the environment (see ``ReceiverConfig.from_env``).
The queue sink object is constructed here but holds no network resources --
``AzureStorageQueueSink`` builds its azure-storage-queue client lazily on
first use, never at import.
"""

from __future__ import annotations

from common.envtools import load_default_env

load_default_env()

from receiver.app import create_app  # noqa: E402  (after env loading)
from receiver.config import ReceiverConfig  # noqa: E402
from receiver.queueing import AzureStorageQueueSink, InMemoryQueueSink  # noqa: E402

_config = ReceiverConfig.from_env()
if _config.queue_backend == "memory":
    _sink = InMemoryQueueSink()
else:
    # Construction only stores configuration; the azure-storage-queue client
    # is built lazily on first use (never at import).
    _sink = AzureStorageQueueSink(
        queue_name=_config.queue_name,
        connection_string=_config.storage_connection_string,
        account_url=_config.storage_account_url,
    )
_validator = None
if _config.app_id and _config.tenant_id:
    from receiver.jwt_validator import (  # noqa: E402
        BotFrameworkJwtValidator,
        JwtValidatorConfig,
    )

    _validator = BotFrameworkJwtValidator(
        JwtValidatorConfig(app_id=_config.app_id, tenant_id=_config.tenant_id),
        _config.build_key_source(),
    )

app = create_app(sink=_sink, validator=_validator, queue_name=_config.queue_name)
