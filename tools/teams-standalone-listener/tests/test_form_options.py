"""Offline tests for picklist/lookup choice resolution (listener/form_options.py)
and the sender field blocks it feeds.

The box transport is faked: ``OptionSources`` gets a client whose
``picklists.all()`` and ``records(module).list(...)`` answer with canned data,
so the grouping, ordering, display-fallback and error-degradation behaviour is
pinned without a box. The card-builder dispatch (dropdown vs free-text
fallback) is tested through ``sender.generate_field_blocks``.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from listener.form_options import (
    OptionSources,
    lookup_module_from_variable,
    picklist_name_from_variable,
)
from listener.models import InputVariable
from listener.sender import generate_field_blocks


# ---------------------------------------------------------------- the pure helpers

def test_picklist_name_from_the_api_authoring_key():
    assert picklist_name_from_variable({"picklist": "Severity"}) == "Severity"


def test_picklist_name_from_the_designer_data_source():
    variable = {"dataSource": {"model": "picklists", "query": {"filters": [
        {"field": "listName__name", "operator": "eq", "value": "Severity"},
        {"field": "orderIndex", "operator": "order", "value": "ASC"},
    ]}}}
    assert picklist_name_from_variable(variable) == "Severity"


def test_picklist_name_is_none_without_either_shape():
    assert picklist_name_from_variable({"formType": "picklist"}) is None
    assert picklist_name_from_variable({}) is None


def test_lookup_module_reads_type_and_refuses_non_modules():
    assert lookup_module_from_variable({"type": "people"}) == "people"
    assert lookup_module_from_variable({"type": "lookup"}) is None
    assert lookup_module_from_variable({"type": "picklists"}) is None
    assert lookup_module_from_variable({"type": "../evil"}) is None
    assert lookup_module_from_variable({}) is None


# ---------------------------------------------------------------- the box transport

class FakeCatalog:
    """A picklists.all()-style catalog: {name: [item, ...]}."""

    def __init__(self, mapping):
        self.root = mapping


class FakePicklists:
    def __init__(self, outer):
        self._outer = outer

    def all(self):
        self._outer.picklist_calls += 1
        if self._outer.raise_on_picklist:
            raise RuntimeError("box unreachable")
        return FakeCatalog(self._outer.picklists_map)


class FakeRecordSet:
    def __init__(self, outer, members, total):
        self._outer = outer
        self._members = members
        self._total = total

    def list(self, limit=None, raw=False):
        self._outer.record_calls.append(limit)
        return SimpleNamespace(members=self._members, total=self._total)


class FakeRecords:
    def __init__(self, outer):
        self._outer = outer

    def __call__(self, module):
        if self._outer.raise_on_records:
            raise RuntimeError("box unreachable")
        return FakeRecordSet(self._outer, self._outer.members, self._outer.total)


class FakeClient:
    def __init__(self, picklists=None, members=None, total=0,
                 raise_on_picklist=False, raise_on_records=False):
        self.picklists = FakePicklists(self)
        self.records = FakeRecords(self)
        self.picklists_map = picklists or {}
        self.picklist_calls = 0
        self.record_calls = []
        self.members = members or []
        self.total = total
        self.raise_on_picklist = raise_on_picklist
        self.raise_on_records = raise_on_records


SEV = [
    {"@id": "/api/3/picklists/h", "itemValue": "High", "display": None, "orderIndex": 3},
    {"@id": "/api/3/picklists/m", "itemValue": "Medium", "display": "Med display", "orderIndex": 2},
    {"@id": "/api/3/picklists/l", "itemValue": "Low", "display": None, "orderIndex": 1},
]


def test_picklist_choices_group_order_and_title_fallback():
    client = FakeClient(picklists={"Severity": SEV, "Other": []})
    sources = OptionSources(client)
    assert sources.picklist("Severity") == [
        {"title": "Low", "value": "Low"},
        {"title": "Med display", "value": "Medium"},
        {"title": "High", "value": "High"},
    ]


def test_picklist_is_bulk_cached_across_calls():
    client = FakeClient(picklists={"Severity": SEV})
    sources = OptionSources(client)
    sources.picklist("Severity")
    sources.picklist("Severity")
    assert client.picklist_calls == 1  # the catalog is fetched once, not per field


def test_picklist_unknown_list_returns_empty():
    client = FakeClient(picklists={"Severity": SEV})
    assert OptionSources(client).picklist("Missing") == []


def test_picklist_fetch_error_degrades_to_empty():
    client = FakeClient(raise_on_picklist=True)
    assert OptionSources(client).picklist("Severity") == []


def test_module_record_choices_and_total():
    client = FakeClient(
        members=[
            {"@id": "/api/3/people/u1", "name": "Alicia Archer", "email": "a@example.com"},
            {"@id": "/api/3/people/u2"},
        ],
        total=11,
    )
    sources = OptionSources(client)
    choices, total = sources.records("people")
    assert total == 11
    assert choices[0] == {"title": "Alicia Archer", "value": "/api/3/people/u1"}
    assert choices[1]["title"] == "u2"
    assert client.record_calls == [50]


def test_module_record_fetch_error_degrades_to_empty():
    client = FakeClient(raise_on_records=True)
    choices, total = OptionSources(client).records("people")
    assert choices == [] and total == 0


# ---------------------------------------------------------------- the card dispatch

def _field(blocks):
    fields = [b for b in blocks if b.get("type", "").startswith("Input.")]
    assert len(fields) == 1, blocks
    return fields[0]


def test_picklist_renders_a_dropdown_when_resolved():
    client = FakeClient(picklists={"Severity": SEV})
    variable = InputVariable.model_validate(
        {"name": "sev", "label": "Severity", "formType": "picklist", "picklist": "Severity"})
    blocks = generate_field_blocks(variable, OptionSources(client))
    field = _field(blocks)
    assert field["type"] == "Input.ChoiceSet"
    assert [c["value"] for c in field["choices"]] == ["Low", "Medium", "High"]


def test_picklist_without_sources_is_a_text_fallback():
    variable = InputVariable.model_validate(
        {"name": "sev", "label": "Severity", "formType": "picklist", "picklist": "Severity"})
    field = _field(generate_field_blocks(variable))
    assert field["type"] == "Input.Text"
    assert "Severity" in field["placeholder"]


def test_multiselectpicklist_is_a_multi_dropdown_without_value():
    # Bot Framework rejects a ChoiceSet value that is a list; the multi field
    # therefore ships isMultiSelect with no value key.
    client = FakeClient(picklists={"Severity": SEV})
    variable = InputVariable.model_validate(
        {"name": "sevs", "label": "Sevs", "formType": "multiselectpicklist",
         "picklist": "Severity", "defaultValue": ["Low"]})
    field = _field(generate_field_blocks(variable, OptionSources(client)))
    assert field["type"] == "Input.ChoiceSet" and field["isMultiSelect"] is True
    assert "value" not in field


def test_lookup_renders_a_dropdown_for_a_small_module():
    client = FakeClient(members=[{"@id": "/api/3/people/u1", "name": "Alicia"}], total=1)
    variable = InputVariable.model_validate(
        {"name": "lead", "label": "Lead", "formType": "lookup", "type": "people"})
    field = _field(generate_field_blocks(variable, OptionSources(client)))
    assert field["type"] == "Input.ChoiceSet"
    assert field["choices"][0]["value"] == "/api/3/people/u1"


def test_lookup_renders_text_for_an_unbounded_module():
    client = FakeClient(members=[{"@id": "/api/3/indicators/1", "name": "i"}], total=10_000)
    variable = InputVariable.model_validate(
        {"name": "ind", "label": "Indicator", "formType": "lookup", "type": "indicators"})
    field = _field(generate_field_blocks(variable, OptionSources(client)))
    assert field["type"] == "Input.Text"
    assert field["placeholder"] == "Record IRI, e.g. /api/3/indicators/<uuid>"


def test_lookup_without_sources_is_text():
    variable = InputVariable.model_validate(
        {"name": "lead", "label": "Lead", "formType": "lookup", "type": "people"})
    assert _field(generate_field_blocks(variable))["type"] == "Input.Text"


def test_password_is_masked():
    variable = InputVariable.model_validate(
        {"name": "pw", "label": "Password", "formType": "password"})
    assert _field(generate_field_blocks(variable))["isPassword"] is True


@pytest.mark.parametrize("form_type", ["richtext", "html"])
def test_rich_text_is_multiline(form_type):
    variable = InputVariable.model_validate(
        {"name": "rt", "label": "RT", "formType": form_type})
    assert _field(generate_field_blocks(variable))["isMultiline"] is True
