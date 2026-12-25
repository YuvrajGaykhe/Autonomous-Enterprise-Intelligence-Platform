"""
The people of one account: one row each, with every role (VS-03 plan A3, A6).

A role is a person edge read backwards. The edge runs from a record to the
person it names, so the person is its target and what the role is about is
its source. How the role is known, its basis and its carrier column, is
taken off the edge and never written here.

    direct role   the customer's owner, a deal's owner, a ticket's assignee
                  or a project's lead. A ticket that is not on the page at
                  as_of gives none, although AccountFacts holds its edge.
    MANAGER       the direct manager of someone who holds a direct role,
                  one level up only.

person_notes says which records on the page name no person, and which name
one that the source system does not hold. The two never collapse into one.

Everything here is pure: a function of the facts and the date.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from enum import StrEnum

from app.accounts.facts import AccountFacts, EmployeeRecord, Note
from app.relationships import Edge, EdgeBasis, EdgeType, spec_for


class RoleKind(StrEnum):
    """Plan A3. The declaration order is the order of roles and of people."""

    ACCOUNT_OWNER = "ACCOUNT_OWNER"
    DEAL_OWNER = "DEAL_OWNER"
    TICKET_ASSIGNEE = "TICKET_ASSIGNEE"
    PROJECT_LEAD = "PROJECT_LEAD"
    MANAGER = "MANAGER"


@dataclass(frozen=True)
class Role:
    """One role of one person, the ids it is about, ascending, and how it is known."""

    kind: RoleKind
    of: tuple[str, ...]
    basis: EdgeBasis
    carrier_field: str


@dataclass(frozen=True)
class Person:
    """One person of the account, with at least one role, in the order of RoleKind."""

    record: EmployeeRecord
    roles: tuple[Role, ...]


#: The edge each role is read from.
_EDGE_OF = {
    RoleKind.ACCOUNT_OWNER: EdgeType.CUSTOMER_OWNED_BY,
    RoleKind.DEAL_OWNER: EdgeType.DEAL_OWNED_BY,
    RoleKind.TICKET_ASSIGNEE: EdgeType.TICKET_ASSIGNED_TO,
    RoleKind.PROJECT_LEAD: EdgeType.PROJECT_OWNED_BY,
    RoleKind.MANAGER: EdgeType.EMPLOYEE_REPORTS_TO,
}
_RANK = {kind: rank for rank, kind in enumerate(RoleKind)}

_MISSING = "PERSON_KEY_MISSING"
_UNRESOLVED = "PERSON_KEY_UNRESOLVED"


def build_people(facts: AccountFacts, as_of: date) -> tuple[Person, ...]:
    """Everyone with a role on the page, by their first role and then by id (plan A3)."""
    direct = _direct_edges(facts, as_of)
    holders = _people(direct)
    managing = [edge for edge in facts.edges
                if edge.edge_type is EdgeType.EMPLOYEE_REPORTS_TO
                and edge.source.source_id in holders]
    held = direct + managing
    named = _people(held)
    people = [
        Person(record, _roles([edge for edge in held
                               if edge.target.source_id == record.source_id]))
        for record in facts.employees if record.source_id in named
    ]
    return tuple(sorted(people, key=_by_first_role))


def person_notes(facts: AccountFacts, as_of: date) -> tuple[Note, ...]:
    """
    The person keys on the page that name no one (plan A6), by code, id, then key.

    A record without a key is MISSING. A key that no edge follows is
    UNRESOLVED. A direct role holder whose manager key names nobody is noted
    on the employee. One without a manager key is not noted, because the head
    of the company has none, and a manager's own manager is never looked at.
    """
    resolved = {(edge.edge_type, edge.source.source_id) for edge in facts.edges}
    holders = _people(_direct_edges(facts, as_of))
    records = [
        (EdgeType.CUSTOMER_OWNED_BY, facts.customer.source_id, facts.customer.owner_source_id),
        *((EdgeType.DEAL_OWNED_BY, deal.source_id, deal.owner_source_id)
          for deal in facts.deals),
        *((EdgeType.TICKET_ASSIGNED_TO, ticket.source_id, ticket.assignee_source_id)
          for ticket in facts.tickets if ticket.is_on_page(as_of)),
        *((EdgeType.PROJECT_OWNED_BY, project.source_id, project.owner_source_id)
          for project in facts.projects),
        *((EdgeType.EMPLOYEE_REPORTS_TO, person.source_id, person.manager_source_id)
          for person in facts.employees
          if person.source_id in holders and not _is_blank(person.manager_source_id)),
    ]
    notes = [_note(edge_type, source_id, key) for edge_type, source_id, key in records
             if (edge_type, source_id) not in resolved]
    return tuple(sorted(notes, key=_note_order))


def _direct_edges(facts: AccountFacts, as_of: date) -> list[Edge]:
    """The edges behind the first four roles, without those of tickets not on the page."""
    off_page = {ticket.source_id for ticket in facts.tickets if not ticket.is_on_page(as_of)}
    return [edge for edge in facts.edges
            if edge.edge_type is not EdgeType.EMPLOYEE_REPORTS_TO
            and not (edge.edge_type is EdgeType.TICKET_ASSIGNED_TO
                     and edge.source.source_id in off_page)]


def _people(edges: Iterable[Edge]) -> set[str]:
    return {edge.target.source_id for edge in edges}


def _roles(edges: list[Edge]) -> tuple[Role, ...]:
    """One person's edges as roles: one for each kind they hold."""
    roles = []
    for kind, edge_type in _EDGE_OF.items():
        mine = [edge for edge in edges if edge.edge_type is edge_type]
        if mine:
            roles.append(Role(kind=kind, of=tuple(sorted(edge.source.source_id for edge in mine)),
                              basis=mine[0].basis, carrier_field=mine[0].carrier_field))
    return tuple(roles)


def _note(edge_type: EdgeType, source_id: str, key: str | None) -> Note:
    """The note on one record. Its entity and its field are the edge's own carrier."""
    entity, field = spec_for(edge_type).carrier_field.split(".")
    if _is_blank(key):
        return Note(_MISSING, entity, source_id, (field,))
    return Note(_UNRESOLVED, entity, source_id, (field,), key)


def _is_blank(key: str | None) -> bool:
    return key is None or not key.strip()


def _by_first_role(person: Person) -> tuple[int, str]:
    return _RANK[person.roles[0].kind], person.record.source_id


def _note_order(note: Note) -> tuple[str, str, str, str]:
    """Code, id, key. The entity last, because two tables may hold the same id."""
    return note.code, note.id, note.key or "", note.entity
