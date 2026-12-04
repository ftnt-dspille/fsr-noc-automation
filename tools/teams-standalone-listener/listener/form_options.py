"""Choice resolution for picklist/lookup manual-input fields (box side).

Mirror of the shipped connector's ``bot_utils/form_option_resolver``: the pure
extraction helpers are identical, the fetch layer is pyfsr (the standalone
listener's box transport -- never raw HTTP).

A ``picklist`` / ``multiselectpicklist`` variable names its managed list
(``picklist: <name>`` key or a ``listName__name`` filter in
``dataSource.query``); a ``lookup`` variable names its target module in
``type``. Neither carries the choices on the row, so the card builder fetches
them at build time.

Picklists resolve through ``client.picklists.all()`` -- the two unfiltered
bulk calls pyfsr makes (name map + every item), cached for the sender's
lifetime, so one card build costs at most two box calls and the box's
query-API filter state is irrelevant. A lookup takes one capped page of the
target module; the full total is reported so the card builder can choose
between a complete dropdown and a free-text IRI field.
"""

from __future__ import annotations

import logging
import re
from typing import Any

logger = logging.getLogger("listener.form_options")

#: How many module records a lookup dropdown is willing to enumerate. A module
#: bigger than this is treated as unbounded and the field falls back to text.
LOOKUP_CAP = 50

_MODULE_RE = re.compile(r"^[a-z][a-z0-9_]*$")

#: ``type`` values that are not module names (guards against a malformed row).
_NON_MODULES = {"lookup", "picklists", "string", "integer", "number",
                "boolean", "array", "object"}


def picklist_name_from_variable(variable: Any) -> str | None:
    """The managed picklist name a variable is bound to, or ``None``.

    Handles both wire shapes: the ``picklist: <name>`` key the API authoring
    path writes, and the designer's ``dataSource.query.filters`` entry
    (``{"field": "listName__name", "operator": "eq", "value": <name>}``).
    """
    if not isinstance(variable, dict):
        return None
    name = variable.get("picklist")
    if isinstance(name, str) and name:
        return name
    source = variable.get("dataSource")
    if isinstance(source, dict):
        query = source.get("query") or {}
        for flt in query.get("filters") or []:
            if isinstance(flt, dict) and flt.get("field") == "listName__name":
                value = flt.get("value")
                if isinstance(value, str) and value:
                    return value
    return None


def lookup_module_from_variable(variable: Any) -> str | None:
    """The target module of a ``lookup`` variable, or ``None``.

    ``type`` carries the module name (``people``, ``alerts``); anything that
    is not a module-shaped name is refused so a malformed row cannot build a
    bad request.
    """
    if not isinstance(variable, dict):
        return None
    module = variable.get("type")
    if not isinstance(module, str) or module in _NON_MODULES:
        return None
    if not _MODULE_RE.match(module):
        return None
    return module


class OptionSources:
    """The box-side choice fetches the card builder needs.

    ``picklist(name)`` -> ``[{"title": ..., "value": <itemValue>}, ...]``
    ``records(module)`` -> ``([{"title": ..., "value": <IRI>}, ...], total)``

    ``value`` shapes are what the resume path submits: the ``itemValue``
    string (a list of them for multiselectpicklist) and the record IRI --
    both live-verified to round-trip through ``wfinput_resume`` verbatim.
    Fetch errors log and yield empties; the card builder then renders an
    answerable free-text fallback instead of a dead field.
    """

    def __init__(self, fsr_client: Any):
        self._client = fsr_client
        self._catalog = None

    def picklist(self, list_name: str) -> list[dict[str, Any]]:
        try:
            if self._catalog is None:
                self._catalog = self._client.picklists.all()
            catalog = self._catalog
            items = (catalog.root if hasattr(catalog, "root") else catalog).get(list_name)
        except Exception as exc:  # box unreachable / picklist API down
            logger.warning("picklist %r choices unavailable: %s", list_name, exc)
            return []
        out = []
        for item in items or []:
            value = item.get("itemValue")
            if not isinstance(value, str) or not value:
                continue
            order = item.get("orderIndex")
            out.append({
                "title": item.get("display") or value,
                "value": value,
                "order": order if isinstance(order, int) else 0,
            })
        out.sort(key=lambda entry: entry["order"])
        return [{"title": e["title"], "value": e["value"]} for e in out]

    def records(self, module: str) -> tuple[list[dict[str, Any]], int]:
        try:
            page = self._client.records(module).list(limit=LOOKUP_CAP, raw=True)
        except Exception as exc:
            logger.warning("module %r records unavailable: %s", module, exc)
            return [], 0
        members = page.members if hasattr(page, "members") else []
        total = getattr(page, "total", None)
        if not isinstance(total, int):
            total = len(members)
        choices = []
        for member in members:
            if not isinstance(member, dict):
                continue
            iri = member.get("@id")
            if not iri:
                continue
            title = None
            for key in ("name", "email", "itemValue"):
                if isinstance(member.get(key), str) and member.get(key):
                    title = member.get(key)
                    break
            choices.append({"title": title or iri.rsplit("/", 1)[-1], "value": iri})
        return choices, total
