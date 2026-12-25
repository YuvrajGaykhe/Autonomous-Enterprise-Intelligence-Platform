"""
VS03-M1 on constructed input: the people of an account, and the person keys
that name no one (VS-03 plan A3, A6).

Every expected row is written out by hand. The records are built in
tests/unit/vs03_support.py, whose edges come from the real specification
table; the reads against a real database are not tested here.
"""

from __future__ import annotations

import dataclasses

import pytest

from app.accounts.facts import Note
from app.accounts.people import Person, Role, RoleKind, build_people, person_notes
from app.relationships import EdgeBasis
from tests.unit.vs03_support import (
    AS_OF,
    DAY_AFTER,
    DAY_BEFORE,
    account_facts,
    closed_deal,
    customer,
    deal,
    document,
    employee,
    project,
    ticket,
)

pytestmark = pytest.mark.unit

UNOWNED = customer(owner=None)


def people(facts, as_of=AS_OF):
    """Each person as (id, their roles as (kind, ids))."""
    return [(person.record.source_id, [(role.kind.value, role.of) for role in person.roles])
            for person in build_people(facts, as_of)]


def notes(facts, as_of=AS_OF):
    """Each note as (code, entity, id, fields, key)."""
    return [dataclasses.astuple(note) for note in person_notes(facts, as_of)]


# ---------------------------------------------------------------------------
# The vocabulary and the value types
# ---------------------------------------------------------------------------


def test_the_roles_are_the_plans_five_in_the_plans_order():
    assert [kind.value for kind in RoleKind] == [
        "ACCOUNT_OWNER", "DEAL_OWNER", "TICKET_ASSIGNEE", "PROJECT_LEAD", "MANAGER"]
    assert [kind.name for kind in RoleKind] == [kind.value for kind in RoleKind]


def test_a_role_and_a_person_hold_exactly_the_contracts_fields_and_cannot_be_changed():
    assert [field.name for field in dataclasses.fields(Role)] == [
        "kind", "of", "basis", "carrier_field"]
    assert [field.name for field in dataclasses.fields(Person)] == ["record", "roles"]

    person = build_people(account_facts(), AS_OF)[0]
    with pytest.raises(dataclasses.FrozenInstanceError):
        person.roles = ()  # type: ignore[misc]
    with pytest.raises(dataclasses.FrozenInstanceError):
        person.roles[0].of = ()  # type: ignore[misc]


# ---------------------------------------------------------------------------
# Who is on the page (plan A3)
# ---------------------------------------------------------------------------


def test_each_of_the_five_roles_is_read_from_its_own_column():
    facts = account_facts(
        of=customer("CUST-1", owner="EMP-1"), deals=[deal("DEAL-1", owner="EMP-2")],
        tickets=[ticket("TKT-1", assignee="EMP-3")], projects=[project("PROJ-1", lead="EMP-4")],
        employees=[employee("EMP-4", manager="EMP-5")])
    join = EdgeBasis.SOURCE_KEY_JOIN

    assert [person.roles for person in build_people(facts, AS_OF)] == [
        (Role(RoleKind.ACCOUNT_OWNER, ("CUST-1",), join, "customers.owner_source_id"),),
        (Role(RoleKind.DEAL_OWNER, ("DEAL-1",), join, "deals.owner_source_id"),),
        (Role(RoleKind.TICKET_ASSIGNEE, ("TKT-1",), join, "support_tickets.assignee_source_id"),),
        (Role(RoleKind.PROJECT_LEAD, ("PROJ-1",), join, "projects.owner_source_id"),),
        (Role(RoleKind.MANAGER, ("EMP-4",), join, "employees.manager_source_id"),),
    ]


def test_a_person_carries_their_own_record_whole():
    vikram = employee("EMP-7", name="Vikram Pillai", title="Director", department="Sales",
                      status="on_leave", manager="EMP-404")

    (person,) = build_people(
        account_facts(of=customer(owner="EMP-7"), employees=[vikram], unresolved={"EMP-404"}),
        AS_OF)

    assert person.record == vikram


def test_an_account_that_names_no_one_has_no_people():
    facts = account_facts(of=UNOWNED, deals=[deal(owner=None)], tickets=[ticket(assignee=None)],
                          projects=[project(lead=None)], documents=[document()])

    assert build_people(facts, AS_OF) == ()


def test_one_person_in_every_role_is_one_row_with_the_roles_in_order():
    """Their own report owns the account too, so they are a manager as well."""
    facts = account_facts(
        of=customer("CUST-1", owner="EMP-1"), deals=[deal("DEAL-1", owner="EMP-1")],
        tickets=[ticket("TKT-1", assignee="EMP-1"), ticket("TKT-2", assignee="EMP-2")],
        projects=[project("PROJ-1", lead="EMP-1")], employees=[employee("EMP-2", manager="EMP-1")])

    assert people(facts) == [
        ("EMP-1", [("ACCOUNT_OWNER", ("CUST-1",)), ("DEAL_OWNER", ("DEAL-1",)),
                   ("TICKET_ASSIGNEE", ("TKT-1",)), ("PROJECT_LEAD", ("PROJ-1",)),
                   ("MANAGER", ("EMP-2",))]),
        ("EMP-2", [("TICKET_ASSIGNEE", ("TKT-2",))]),
    ]


def test_people_are_ordered_by_their_first_role_and_then_by_id_in_code_point_order():
    """EMP-10 comes before EMP-9, and EMP-99 with an early role before EMP-1 with a late one."""
    facts = account_facts(
        of=customer(owner="EMP-99"),
        deals=[deal("DEAL-1", owner="EMP-9"), deal("DEAL-2", owner="EMP-10")],
        tickets=[ticket("TKT-1", assignee="EMP-5"), ticket("TKT-2", assignee="EMP-10")],
        projects=[project("PROJ-1", lead="EMP-4")],
        employees=[employee("EMP-9", manager="EMP-2"), employee("EMP-4", manager="EMP-1")])

    assert [person_id for person_id, _ in people(facts)] == [
        "EMP-99", "EMP-10", "EMP-9", "EMP-5", "EMP-4", "EMP-1", "EMP-2"]


def test_the_order_does_not_depend_on_the_order_of_the_facts():
    facts = account_facts(
        deals=[deal("DEAL-1", owner="EMP-1"), deal("DEAL-2", owner="EMP-1")],
        tickets=[ticket("TKT-1", assignee="EMP-3"), ticket("TKT-2", assignee="EMP-2")],
        employees=[employee("EMP-2", manager="EMP-8"), employee("EMP-3", manager="EMP-8")])
    shuffled = dataclasses.replace(facts, employees=facts.employees[::-1],
                                   edges=facts.edges[::-1])

    assert build_people(shuffled, AS_OF) == build_people(facts, AS_OF)
    assert people(shuffled) == [
        ("EMP-901", [("ACCOUNT_OWNER", ("CUST-900",))]),
        ("EMP-1", [("DEAL_OWNER", ("DEAL-1", "DEAL-2"))]),
        ("EMP-2", [("TICKET_ASSIGNEE", ("TKT-2",))]),
        ("EMP-3", [("TICKET_ASSIGNEE", ("TKT-1",))]),
        ("EMP-8", [("MANAGER", ("EMP-2", "EMP-3"))]),
    ]


def test_a_closed_deal_still_has_an_owner_on_the_page():
    facts = account_facts(of=UNOWNED, deals=[deal("DEAL-2", owner="EMP-1"),
                                             closed_deal("DEAL-1", owner="EMP-1")])

    assert people(facts) == [("EMP-1", [("DEAL_OWNER", ("DEAL-1", "DEAL-2"))])]


def test_a_key_that_names_nobody_makes_no_person():
    facts = account_facts(of=customer(owner="EMP-404"), tickets=[ticket(assignee="EMP-1")],
                          unresolved={"EMP-404"})

    assert people(facts) == [("EMP-1", [("TICKET_ASSIGNEE", ("TKT-900",))])]


# ---------------------------------------------------------------------------
# Tickets that are not on the page
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(("created", "is_named"), [
    (DAY_BEFORE, True), (AS_OF, True), (DAY_AFTER, False), (None, False)],
    ids=["the day before", "the same day", "the day after", "undated"])
def test_only_a_ticket_on_the_page_names_its_assignee_and_their_manager(created, is_named):
    facts = account_facts(of=UNOWNED, tickets=[ticket("TKT-1", created=created, assignee="EMP-1")],
                          employees=[employee("EMP-1", manager="EMP-2")])

    assert people(facts) == ([("EMP-1", [("TICKET_ASSIGNEE", ("TKT-1",))]),
                              ("EMP-2", [("MANAGER", ("EMP-1",))])] if is_named else [])


def test_a_resolved_ticket_still_names_its_assignee():
    facts = account_facts(of=UNOWNED, tickets=[ticket("TKT-1", resolved=DAY_BEFORE,
                                                      assignee="EMP-1")])

    assert people(facts) == [("EMP-1", [("TICKET_ASSIGNEE", ("TKT-1",))])]


def test_a_later_ticket_is_left_out_of_a_role_that_an_earlier_one_gives():
    facts = account_facts(of=UNOWNED, tickets=[
        ticket("TKT-3", assignee="EMP-1"), ticket("TKT-2", created=DAY_AFTER, assignee="EMP-1"),
        ticket("TKT-1", assignee="EMP-1"), ticket("TKT-0", created=None, assignee="EMP-1")])

    assert people(facts) == [("EMP-1", [("TICKET_ASSIGNEE", ("TKT-1", "TKT-3"))])]


def test_a_ticket_off_the_page_takes_nothing_from_a_record_with_the_same_id():
    """Two tables may hold one id. Only the ticket's edge is dropped."""
    facts = account_facts(of=customer("X-1", owner="EMP-1"), deals=[deal("X-1", owner="EMP-2")],
                          tickets=[ticket("X-1", created=DAY_AFTER, assignee="EMP-3")],
                          projects=[project("X-1", lead="EMP-4")])

    assert people(facts) == [("EMP-1", [("ACCOUNT_OWNER", ("X-1",))]),
                             ("EMP-2", [("DEAL_OWNER", ("X-1",))]),
                             ("EMP-4", [("PROJECT_LEAD", ("X-1",))])]


# ---------------------------------------------------------------------------
# Managers
# ---------------------------------------------------------------------------


def test_a_manager_is_one_level_up_and_no_further():
    facts = account_facts(of=customer(owner="EMP-1"), employees=[
        employee("EMP-1", manager="EMP-2"), employee("EMP-2", manager="EMP-3")])

    assert people(facts) == [("EMP-1", [("ACCOUNT_OWNER", ("CUST-900",))]),
                             ("EMP-2", [("MANAGER", ("EMP-1",))])]


def test_a_manager_counts_only_the_people_on_the_page():
    """EMP-2's only ticket is raised later, so EMP-9 manages one person here and not two."""
    facts = account_facts(of=customer(owner="EMP-1"),
                          tickets=[ticket(created=DAY_AFTER, assignee="EMP-2")],
                          employees=[employee("EMP-1", manager="EMP-9"),
                                     employee("EMP-2", manager="EMP-9")])

    assert people(facts) == [("EMP-1", [("ACCOUNT_OWNER", ("CUST-900",))]),
                             ("EMP-9", [("MANAGER", ("EMP-1",))])]


def test_a_manager_with_no_role_of_their_own_does_not_bring_in_their_manager():
    """
    EMP-2 manages the owner, and is assigned a ticket raised later. The facts
    therefore hold EMP-2's own manager edge, and the page may not follow it.
    """
    facts = account_facts(of=customer(owner="EMP-1"),
                          tickets=[ticket(created=DAY_AFTER, assignee="EMP-2")],
                          employees=[employee("EMP-1", manager="EMP-2"),
                                     employee("EMP-2", manager="EMP-3")])

    assert people(facts) == [("EMP-1", [("ACCOUNT_OWNER", ("CUST-900",))]),
                             ("EMP-2", [("MANAGER", ("EMP-1",))])]
    assert "EMP-3" in {one.source_id for one in facts.employees}


def test_a_person_who_reports_to_themself_is_one_row_with_both_roles():
    facts = account_facts(of=customer(owner="EMP-1"),
                          employees=[employee("EMP-1", manager="EMP-1")])

    assert people(facts) == [("EMP-1", [("ACCOUNT_OWNER", ("CUST-900",)),
                                        ("MANAGER", ("EMP-1",))])]
    assert notes(facts) == []


def test_two_people_who_manage_each_other_are_two_rows():
    facts = account_facts(of=customer(owner="EMP-1"), deals=[deal(owner="EMP-2")],
                          employees=[employee("EMP-1", manager="EMP-2"),
                                     employee("EMP-2", manager="EMP-1")])

    assert people(facts) == [
        ("EMP-1", [("ACCOUNT_OWNER", ("CUST-900",)), ("MANAGER", ("EMP-2",))]),
        ("EMP-2", [("DEAL_OWNER", ("DEAL-900",)), ("MANAGER", ("EMP-1",))])]


# ---------------------------------------------------------------------------
# Person keys that name no one (plan A6)
# ---------------------------------------------------------------------------


def test_an_account_whose_every_key_resolves_draws_no_note():
    """Neither the owner's lack of a manager key nor anything else is worth one."""
    facts = account_facts(deals=[deal(), closed_deal()], tickets=[ticket()], projects=[project()],
                          documents=[document()])

    assert person_notes(facts, AS_OF) == ()


@pytest.mark.parametrize("blank", [None, "", "  "], ids=["null", "empty", "spaces"])
def test_a_blank_key_is_missing_on_each_record_of_the_page_and_the_note_has_no_key(blank):
    facts = account_facts(
        of=customer("CUST-1", owner=blank),
        deals=[deal("DEAL-1", owner=blank), closed_deal("DEAL-2", owner=blank)],
        tickets=[ticket("TKT-1", assignee=blank)], projects=[project("PROJ-1", lead=blank)])

    assert notes(facts) == [
        ("PERSON_KEY_MISSING", "customers", "CUST-1", ("owner_source_id",), None),
        ("PERSON_KEY_MISSING", "deals", "DEAL-1", ("owner_source_id",), None),
        ("PERSON_KEY_MISSING", "deals", "DEAL-2", ("owner_source_id",), None),
        ("PERSON_KEY_MISSING", "projects", "PROJ-1", ("owner_source_id",), None),
        ("PERSON_KEY_MISSING", "support_tickets", "TKT-1", ("assignee_source_id",), None),
    ]


def test_a_key_that_names_nobody_is_unresolved_and_the_note_holds_it():
    lost = [f"EMP-40{digit}" for digit in range(6)]
    facts = account_facts(
        of=customer("CUST-1", owner=lost[0]),
        deals=[deal("DEAL-1", owner=lost[1]), closed_deal("DEAL-2", owner=lost[2])],
        tickets=[ticket("TKT-1", assignee=lost[3]), ticket("TKT-2", assignee="EMP-1")],
        projects=[project("PROJ-1", lead=lost[4])],
        employees=[employee("EMP-1", manager=lost[5])], unresolved=lost)

    assert notes(facts) == [
        ("PERSON_KEY_UNRESOLVED", "customers", "CUST-1", ("owner_source_id",), "EMP-400"),
        ("PERSON_KEY_UNRESOLVED", "deals", "DEAL-1", ("owner_source_id",), "EMP-401"),
        ("PERSON_KEY_UNRESOLVED", "deals", "DEAL-2", ("owner_source_id",), "EMP-402"),
        ("PERSON_KEY_UNRESOLVED", "employees", "EMP-1", ("manager_source_id",), "EMP-405"),
        ("PERSON_KEY_UNRESOLVED", "projects", "PROJ-1", ("owner_source_id",), "EMP-404"),
        ("PERSON_KEY_UNRESOLVED", "support_tickets", "TKT-1", ("assignee_source_id",), "EMP-403"),
    ]


def test_one_lost_key_is_noted_on_every_record_that_carries_it_and_on_no_other():
    facts = account_facts(deals=[deal("DEAL-2", owner="EMP-404"), deal("DEAL-1", owner="EMP-404"),
                                 deal("DEAL-3", owner="EMP-1")], unresolved={"EMP-404"})

    assert [(note.id, note.key) for note in person_notes(facts, AS_OF)] == [
        ("DEAL-1", "EMP-404"), ("DEAL-2", "EMP-404")]


@pytest.mark.parametrize("assignee", [None, "EMP-404"], ids=["no key", "a lost key"])
@pytest.mark.parametrize(("created", "is_noted"), [
    (DAY_BEFORE, True), (AS_OF, True), (DAY_AFTER, False), (None, False)],
    ids=["the day before", "the same day", "the day after", "undated"])
def test_a_ticket_is_noted_only_when_it_is_on_the_page(created, is_noted, assignee):
    facts = account_facts(tickets=[ticket("TKT-1", created=created, assignee=assignee)],
                          unresolved={"EMP-404"})

    assert [note.id for note in person_notes(facts, AS_OF)] == (["TKT-1"] if is_noted else [])


def test_a_lost_manager_key_is_noted_once_however_many_roles_the_person_has():
    facts = account_facts(of=customer(owner="EMP-1"), deals=[deal(owner="EMP-1")],
                          employees=[employee("EMP-1", manager="EMP-404")], unresolved={"EMP-404"})

    assert person_notes(facts, AS_OF) == (
        Note("PERSON_KEY_UNRESOLVED", "employees", "EMP-1", ("manager_source_id",), "EMP-404"),)


@pytest.mark.parametrize("blank", [None, "", " "], ids=["null", "empty", "spaces"])
def test_a_person_without_a_manager_key_is_not_noted(blank):
    """The head of the company has none."""
    facts = account_facts(of=customer(owner="EMP-1"), employees=[employee("EMP-1", manager=blank)])

    assert person_notes(facts, AS_OF) == ()


def test_a_managers_own_manager_is_never_noted():
    """EMP-2's key resolves or not, nobody looked: the facts hold no edge for it either way."""
    facts = account_facts(of=customer(owner="EMP-1"), employees=[
        employee("EMP-1", manager="EMP-2"), employee("EMP-2", manager="EMP-3")])

    assert person_notes(facts, AS_OF) == ()


def test_a_manager_who_also_holds_a_role_is_noted_like_anyone_with_one():
    facts = account_facts(of=customer(owner="EMP-1"), deals=[deal(owner="EMP-2")],
                          employees=[employee("EMP-1", manager="EMP-2"),
                                     employee("EMP-2", manager="EMP-404")], unresolved={"EMP-404"})

    assert [(note.entity, note.id) for note in person_notes(facts, AS_OF)] == [
        ("employees", "EMP-2")]


def test_the_assignee_of_a_later_ticket_is_not_noted_for_a_lost_manager():
    facts = account_facts(of=UNOWNED, tickets=[ticket(created=DAY_AFTER, assignee="EMP-1")],
                          employees=[employee("EMP-1", manager="EMP-404")], unresolved={"EMP-404"})

    assert [note.code for note in person_notes(facts, AS_OF)] == ["PERSON_KEY_MISSING"]
    assert [note.id for note in person_notes(facts, DAY_AFTER)] == ["CUST-900", "EMP-1"]


def test_notes_are_ordered_by_code_then_id_whatever_table_they_come_from():
    """The ids run against the order of the tables, and every MISSING comes before an UNRESOLVED."""
    facts = account_facts(of=customer("Z", owner=None), deals=[deal("Y", owner="EMP-404")],
                          tickets=[ticket("X", assignee=None)],
                          projects=[project("W", lead="EMP-404"), project("X", lead=None)],
                          unresolved={"EMP-404"})

    assert [(note.code, note.id, note.entity) for note in person_notes(facts, AS_OF)] == [
        ("PERSON_KEY_MISSING", "X", "projects"), ("PERSON_KEY_MISSING", "X", "support_tickets"),
        ("PERSON_KEY_MISSING", "Z", "customers"), ("PERSON_KEY_UNRESOLVED", "W", "projects"),
        ("PERSON_KEY_UNRESOLVED", "Y", "deals")]


def test_notes_on_one_id_are_ordered_by_key_before_table():
    """The keys run against the order of the tables."""
    facts = account_facts(
        deals=[deal("X", owner="EMP-409")], projects=[project("X", lead="EMP-405")],
        tickets=[ticket("X", assignee="EMP-404")], unresolved={"EMP-404", "EMP-405", "EMP-409"})

    assert [note.key for note in person_notes(facts, AS_OF)] == ["EMP-404", "EMP-405", "EMP-409"]
