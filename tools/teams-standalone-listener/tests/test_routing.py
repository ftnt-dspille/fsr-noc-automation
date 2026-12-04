"""Offline tests for per-row delivery routing (listener/routing.py).

A pending manual-input row carries its audience in ``owner_details``:
assigned to a person -> 1:1 chat with that person; assigned to a team or
unassigned -> the configured channel. The engine stores assignedToPerson as
a list (a string it is given is wrapped in one); person refs resolve to an
AAD object id as UUID (direct), ``/api/3/people/<uuid>`` IRI (user email
then the box's Teams connector ``get_users``), or UPN/email (connector).
"""

from types import SimpleNamespace

from listener.routing import (
    Assignment,
    RoutingContext,
    assignment_from_row,
    conversation_for_aad,
    is_aad_object_id,
    people_uuid_from_iri,
    resolve_person_aad,
    resolve_row_target,
)

AAD = "11111111-2222-3333-4444-555555555555"
UPN = "approver@example.com"
USER_UUID = "22222222-3333-4444-5555-666666666666"
USER_IRI = f"/api/3/people/{USER_UUID}"


def make_ctx(**overrides) -> RoutingContext:
    base = dict(
        default_conversation_id="a:default-channel",
        replies=SimpleNamespace(create_conversation=lambda *a, **k: None),
        sent=SimpleNamespace(chat_for=lambda aad: None, set_chat=lambda aad, cid: None),
        service_url="https://service.example/",
        fsr_client=None,
        routing_connector="microsoft-teams-v2",
        routing_config="M365 Lab",
        bot_app_id="bot-app-id",
        tenant_id="tenant-id",
    )
    base.update(overrides)
    return RoutingContext(**base)


def make_fsr_client(user=None, error=None, person_email=None, person_lookup_error=None):
    client = SimpleNamespace()
    calls = []

    def execute(connector, operation, *, config=None, params=None):
        calls.append((connector, operation, config, params))
        if error:
            raise error
        return SimpleNamespace(data=user)

    class _Users:
        def get(self, uuid):
            if person_lookup_error:
                raise person_lookup_error
            return SimpleNamespace(email=person_email)

    client.connectors = SimpleNamespace(execute=execute)
    client.users = _Users()
    return client, calls


# ------------------------------------------------------------------- parsing
def test_is_aad_object_id():
    assert is_aad_object_id(AAD)
    assert is_aad_object_id(AAD.upper())
    assert not is_aad_object_id(UPN)
    assert not is_aad_object_id("")
    assert not is_aad_object_id("11111111-2222-3333-4444")


def test_assignment_from_dict_row_with_dict_owner_details():
    row = {"id": 1, "owner_details": {"isAssigned": True, "assignedToPerson": UPN}}
    assert assignment_from_row(row) == Assignment(person=UPN)


def test_assignment_from_dict_row_with_json_string_owner_details():
    row = {"id": 1, "owner_details": '{"isAssigned": true, "assignedToTeam": ["t-iri"]}' }
    assert assignment_from_row(row) == Assignment(team="t-iri")


def test_assignment_from_record_object_row():
    row = SimpleNamespace(id=2, owner_details={"isAssigned": True, "assignedToPerson": AAD})
    assert assignment_from_row(row) == Assignment(person=AAD)


def test_assignment_unreadable_reads_as_unassigned():
    assert assignment_from_row({"id": 3}) == Assignment()
    assert assignment_from_row({"id": 4, "owner_details": "not json"}) == Assignment()
    assert assignment_from_row(SimpleNamespace(id=5)) == Assignment()


def test_assignment_team_list_shape():
    row = {"owner_details": {"isAssigned": True, "assignedToTeam": ["team-iri", "second"]}}
    assert assignment_from_row(row) == Assignment(team="team-iri")


def test_assignment_person_list_shape_as_the_engine_writes_it():
    # Live shape on 8.0.1: a string the playbook wrote is wrapped in a list,
    # and the UI writes a list of {"iri", ...} objects.
    row = {"owner_details": {"isAssigned": True, "assignedToPerson": [UPN, "second@example.com"]}}
    assert assignment_from_row(row) == Assignment(person=UPN)
    row = {"owner_details": {"isAssigned": True,
                            "assignedToPerson": [{"iri": USER_IRI, "firstname": "A"}]}}
    assert assignment_from_row(row) == Assignment(person=USER_IRI)


def test_people_uuid_from_iri():
    assert people_uuid_from_iri(USER_IRI) == USER_UUID
    assert people_uuid_from_iri(USER_IRI + "/") == USER_UUID
    assert people_uuid_from_iri(UPN) is None
    assert people_uuid_from_iri("") is None
    assert people_uuid_from_iri("/api/3/teams/abc") is None


# -------------------------------------------------------------- person lookup
def test_aad_object_id_needs_no_lookup():
    ctx = make_ctx(fsr_client=None)
    assert resolve_person_aad(ctx, AAD) == (AAD, AAD)


def test_upn_resolves_through_box_connector():
    fsr, calls = make_fsr_client(user={"id": AAD, "displayName": "Approver"})
    ctx = make_ctx(fsr_client=fsr)
    assert resolve_person_aad(ctx, UPN) == (AAD, "Approver")
    assert calls == [
        ("microsoft-teams-v2", "get_users", "M365 Lab",
         {"based_on": "User Principal Name", "id": UPN}),
    ]


def test_lookup_is_cached_per_pass():
    fsr, calls = make_fsr_client(user={"id": AAD, "displayName": "Approver"})
    ctx = make_ctx(fsr_client=fsr)
    resolve_person_aad(ctx, UPN)
    resolve_person_aad(ctx, UPN)
    assert len(calls) == 1


def test_lookup_fails_when_no_box_connector():
    ctx = make_ctx(fsr_client=None)
    try:
        resolve_person_aad(ctx, UPN)
    except LookupError as exc:
        assert "not an AAD object id" in str(exc)
    else:
        raise AssertionError("expected LookupError")


def test_lookup_fails_when_connector_returns_no_id():
    fsr, _ = make_fsr_client(user={"displayName": "No Id"})
    ctx = make_ctx(fsr_client=fsr)
    try:
        resolve_person_aad(ctx, UPN)
    except LookupError:
        pass
    else:
        raise AssertionError("expected LookupError")


def test_lookup_fails_when_execute_raises():
    fsr, _ = make_fsr_client(error=RuntimeError("boom"))
    ctx = make_ctx(fsr_client=fsr)
    try:
        resolve_person_aad(ctx, UPN)
    except RuntimeError:
        pass
    else:
        raise AssertionError("expected the transport error to propagate")


def test_people_iri_resolves_via_user_email_then_connector():
    fsr, calls = make_fsr_client(
        user={"id": AAD, "displayName": "Approver"},
        person_email=UPN,
    )
    ctx = make_ctx(fsr_client=fsr)
    assert resolve_person_aad(ctx, USER_IRI) == (AAD, "Approver")
    # the connector saw the user's EMAIL, not the IRI
    assert calls == [
        ("microsoft-teams-v2", "get_users", "M365 Lab",
         {"based_on": "User Principal Name", "id": UPN}),
    ]


def test_people_iri_fails_when_user_has_no_email():
    fsr, calls = make_fsr_client(person_email=None)
    ctx = make_ctx(fsr_client=fsr)
    try:
        resolve_person_aad(ctx, USER_IRI)
    except LookupError as exc:
        assert "no email" in str(exc)
    else:
        raise AssertionError("expected LookupError")
    assert calls == []  # never reached the connector


def test_people_iri_fails_when_user_lookup_raises():
    fsr, _ = make_fsr_client(person_lookup_error=RuntimeError("gone"))
    ctx = make_ctx(fsr_client=fsr)
    try:
        resolve_person_aad(ctx, USER_IRI)
    except RuntimeError:
        pass
    else:
        raise AssertionError("expected the user-lookup error to propagate")


# --------------------------------------------------------- conversation open
def test_conversation_reuses_cached_chat():
    sent = SimpleNamespace(chat_for=lambda aad: "a:cached-1to1" if aad == AAD else None,
                           set_chat=lambda aad, cid: None)
    ctx = make_ctx(sent=sent)
    assert conversation_for_aad(ctx, AAD) == "a:cached-1to1"


def test_conversation_opens_new_chat_and_caches_it():
    opened = []
    created = SimpleNamespace(id="a:new-1to1")
    replies = SimpleNamespace(create_conversation=lambda url, body: created)
    sent = SimpleNamespace(chat_for=lambda aad: None,
                           set_chat=lambda aad, cid: opened.append((aad, cid)))
    ctx = make_ctx(replies=replies, sent=sent)
    assert conversation_for_aad(ctx, AAD) == "a:new-1to1"
    assert opened == [(AAD, "a:new-1to1")]


def test_conversation_fails_without_bot_identity():
    ctx = make_ctx(bot_app_id="", tenant_id="tenant-id")
    try:
        conversation_for_aad(ctx, AAD)
    except LookupError:
        pass
    else:
        raise AssertionError("expected LookupError")


# ------------------------------------------------------------------- targets
def test_unassigned_row_keeps_the_fallback():
    ctx = make_ctx()
    target = resolve_row_target({"id": 10, "owner_details": {}}, ctx, ("a:channel", "channel"))
    assert target.conversation_id == "a:channel"
    assert target.label == "channel"


def test_team_assigned_row_keeps_the_fallback():
    ctx = make_ctx()
    row = {"id": 11, "owner_details": {"isAssigned": True, "assignedToTeam": ["team-iri"]}}
    target = resolve_row_target(row, ctx, ("a:thread", "incident thread"))
    assert target.conversation_id == "a:thread"
    assert target.label == "incident thread"


def test_person_assigned_row_gets_the_one_to_one_chat():
    fsr, _ = make_fsr_client(user={"id": AAD, "displayName": "Approver"})
    sent = SimpleNamespace(chat_for=lambda aad: None, set_chat=lambda aad, cid: None)
    replies = SimpleNamespace(create_conversation=lambda url, body: SimpleNamespace(id="a:1to1"))
    ctx = make_ctx(fsr_client=fsr, sent=sent, replies=replies)
    row = {"id": 12, "owner_details": {"isAssigned": True, "assignedToPerson": UPN}}
    target = resolve_row_target(row, ctx, ("a:channel", "channel"))
    assert target.conversation_id == "a:1to1"
    assert target.label.startswith("1:1 chat with")


def test_person_assigned_with_raw_aad_skips_the_lookup():
    fsr, calls = make_fsr_client()
    sent = SimpleNamespace(chat_for=lambda aad: "a:1to1-cached" if aad == AAD else None,
                           set_chat=lambda aad, cid: None)
    ctx = make_ctx(fsr_client=fsr, sent=sent)
    row = {"id": 13, "owner_details": {"isAssigned": True, "assignedToPerson": AAD}}
    target = resolve_row_target(row, ctx, ("a:channel", "channel"))
    assert target.conversation_id == "a:1to1-cached"
    assert calls == []  # no get_users call


def test_unresolvable_person_degrades_to_the_fallback():
    ctx = make_ctx(fsr_client=None)  # no box connector -> UPN cannot resolve
    row = {"id": 14, "owner_details": {"isAssigned": True, "assignedToPerson": UPN}}
    target = resolve_row_target(row, ctx, ("a:channel", "channel"))
    assert target.conversation_id == "a:channel"
    assert "unresolvable" in target.label
