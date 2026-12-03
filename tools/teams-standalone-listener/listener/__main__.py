"""Entry point: ``python -m listener`` (from the repo root).

Wires the env-driven config into the real components:

* queue: Azure Storage queue  --  ``account_url`` + DefaultAzureCredential
  (the workstation's ``az login`` identity or the function's managed identity)
  or a connection string; identities are split least-privilege (receiver MI =
  Message Sender, workstation = Message Processor).
* resume: pyfsr ``InstanceRegistry`` client for ``FSR_INSTANCE`` (registry
  default when unset)  --  the manual-input resume goes through
  ``client.manual_input.resume`` only, never raw HTTP.
* replies: tenant-endpoint token provider + Bot Connector REST client.
* dedupe / card map: local sqlite + JSON (cwd-relative, restart-safe).
"""

from __future__ import annotations

import logging
import os
import sys

from common.envtools import load_default_env

load_default_env()

from listener.cardmap import CardMap  # noqa: E402
from listener.commands import CommandHandler  # noqa: E402
from listener.config import ListenerConfig  # noqa: E402
from listener.dedupe import DedupeStore  # noqa: E402
from listener.fsr_client import import_pyfsr  # noqa: E402
from listener.poller import Listener  # noqa: E402
from listener.replies import BotConnectorClient  # noqa: E402
from listener.resume import PlaybookResumer  # noqa: E402
from listener.token import ReplyTokenProvider  # noqa: E402
from receiver.queueing import AzureStorageQueueSink  # noqa: E402


def build(config: ListenerConfig) -> Listener:
    if not (config.tenant_id and config.client_id and config.client_secret):
        raise SystemExit(
            "M365_TENANT_ID / M365_BOT_CLIENT_ID / M365_BOT_CLIENT_SECRET missing"
        )
    if not (config.storage_account_url or config.storage_connection_string):
        raise SystemExit(
            "queue location missing: set AZURE_STORAGE_ACCOUNT_URL "
            "(DefaultAzureCredential) or AZURE_STORAGE_QUEUE_CONNECTION_STRING"
        )
    sink = AzureStorageQueueSink(
        queue_name=config.queue_name,
        connection_string=config.storage_connection_string,
        account_url=config.storage_account_url,
    )
    pyfsr = import_pyfsr()
    from pyfsr.instances import InstanceRegistry  # noqa: PLC0415

    fsr = InstanceRegistry.load().client(config.fsr_instance)
    return Listener(
        sink=sink,
        resumer=PlaybookResumer(fsr, resume_user=config.resume_user),
        replies=BotConnectorClient(
            ReplyTokenProvider(config.tenant_id, config.client_id, config.client_secret)
        ),
        dedupe=DedupeStore(config.dedupe_db),
        card_map=CardMap(config.card_map_file),
        expected_tenant_id=config.expected_tenant_id,
        poison_after=config.poison_after,
        command_handler=CommandHandler(fsr),
        after_answer=os.environ.get("TEAMS_AFTER_ANSWER", "update"),
    )


def main() -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    config = ListenerConfig.from_env()
    if config.queue_backend != "azure":
        raise SystemExit("only the azure queue backend is wired for live runs")
    listener = build(config)
    log = logging.getLogger("listener.main")
    log.info(
        "polling queue %r; resume via pyfsr instance %r; dedupe db %s",
        config.queue_name,
        config.fsr_instance,
        config.dedupe_db,
    )
    listener.run(poll_interval=config.poll_interval)
    return 0


if __name__ == "__main__":
    sys.exit(main())
