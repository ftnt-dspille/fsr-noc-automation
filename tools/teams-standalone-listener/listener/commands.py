"""Inbound text commands answered from FortiSOAR (pyfsr).

``status INC-123`` reads the incident; ``ack INC-123`` adds an acknowledgement
comment naming the Teams responder. Both are identity-gated by the poller
(the responder must have a tenant-checked aadObjectId) before this runs.

The client is duck-typed: ``client.incidents.list(params)`` (GET on the
incidents collection, filtered by ``ticketID``) and
``client.comments.create(content, record=<iri>)``. Tests inject a fake.
"""

from __future__ import annotations

import logging
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from listener.features import Command

logger = logging.getLogger(__name__)


class IncidentSummary(BaseModel):
    """The incident fields a Teams reply shows (act-on fields only; rest ignored)."""

    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    iri: str = Field(alias="@id")
    ticketID: str
    name: str | None = None
    status: Any = None
    severity: Any = None

    @staticmethod
    def _label(value: Any) -> str:
        if isinstance(value, dict):
            return str(value.get("itemValue") or value.get("name") or value.get("@id") or "")
        return "" if value is None else str(value)

    def status_text(self) -> str:
        return self._label(self.status) or "unknown"

    def severity_text(self) -> str:
        return self._label(self.severity) or "unknown"


class CommandHandler:
    def __init__(self, fsr_client: Any):
        self.fsr = fsr_client

    def _find(self, ticket: str) -> IncidentSummary | None:
        response = self.fsr.incidents.list({"ticketID": ticket, "$limit": 1})
        members = response.get("hydra:member") or response.get("member") or []
        if not members:
            return None
        # Newer pyfsr returns typed records; the summary reads the wire names ("@id").
        record = members[0]
        if hasattr(record, "model_dump"):
            record = record.model_dump(by_alias=True)
        return IncidentSummary.model_validate(record)

    def run(self, command: Command, responder_name: str | None) -> str:
        """Return the reply text for one command."""
        incident = self._find(command.ticket)
        if incident is None:
            return f"No incident {command.ticket} was found."
        if command.verb == "status":
            return (f"{incident.ticketID}: {incident.name or '(no name)'} | "
                    f"status {incident.status_text()} | severity {incident.severity_text()}")
        who = responder_name or "a Teams responder"
        self.fsr.comments.create(f"Acknowledged in Teams by {who}.", record=incident.iri)
        logger.info("acknowledged %s for %s", incident.ticketID, who)
        return f"Acknowledged {incident.ticketID}."
