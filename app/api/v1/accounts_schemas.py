"""
Pydantic response models for the customer account (VS-03 plan, Appendix A).

Each model is one object type of Appendix A, key for key. The view is hashed
before it is served, so what is served must be the JSON value that was
hashed. Every model is therefore closed and strict: a key the plan does not
name is refused, a missing key is refused, no field has a default, and no
value is converted. A field that may be null is still required.

A decimal is a string in VS-01's decimal_text form and a date is a string,
YYYY-MM-DD: both are served as the view states them and never parsed.

This module imports no first-party package. Where the plan closes a
vocabulary, the model states it as a Literal of its own. What a source system
words freely, such as a stage or a priority, stays a string.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

Dec = Annotated[str, Field(description="A decimal in plain notation, as a string")]
IsoDate = Annotated[str, Field(description="A date, YYYY-MM-DD")]
Sha256 = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
CanonicalId = Annotated[str, Field(description="A generated id, as a UUID string")]

SectionName = Literal["risk", "support", "deals", "projects", "contract", "people", "documents",
                      "timeline"]
RecordState = Literal["RECORDED", "NONE_RECORDED"]
AssessmentState = Literal["ASSESSED", "UNASSESSED"]
SourceKeyJoin = Literal["SOURCE_KEY_JOIN"]
AccountEntity = Literal["customers", "deals", "documents", "employees", "projects",
                        "support_tickets"]

AccountLimitationCode = Literal[
    "RECORDS_AS_SNAPSHOT",
    "ABSENCE_OF_RECORD",
    "NO_ACTUAL_CLOSE_DATE",
    "FX_STATED_ASSUMPTION",
    "SOURCE_STATED_PROBABILITY",
    "BUDGET_WITHOUT_CURRENCY",
    "CONTRACT_DATES_WORKED_OUT",
    "DOCUMENTS_NAME_THE_CUSTOMER",
    "DECISIONS_AS_RECORDED_NOW",
]
AccountNoteCode = Literal[
    "CONTRACT_TERMS_NOT_READ",
    "DEAL_RATE_MISSING",
    "EXPECTED_CLOSE_MISSING",
    "INCOMPLETE_DEAL",
    "NEGATIVE_AMOUNT",
    "PERSON_KEY_MISSING",
    "PERSON_KEY_UNRESOLVED",
    "PROJECT_DATE_MISSING",
    "STAGE_ACTIVITY_MISMATCH",
    "TICKET_UNDATED",
]
AccountEventKind = Literal[
    "CUSTOMER_SINCE",
    "CONTRACT_EFFECTIVE",
    "DOCUMENT_DATED",
    "TICKET_RAISED",
    "TICKET_RESOLVED",
    "PROJECT_START",
    "PROJECT_END",
    "DEAL_EXPECTED_CLOSE",
    "CONTRACT_NOTICE_BY",
    "CONTRACT_RENEWAL",
]


class AccountModel(BaseModel):
    """What every object of the response shares: closed, strict and without defaults."""

    model_config = ConfigDict(extra="forbid", strict=True)


# ---------------------------------------------------------------------------
# scope, versions, customer and glance (A1)
# ---------------------------------------------------------------------------


class AccountEntityCounts(AccountModel):
    """Records in scope per canonical entity type, for the whole source system."""

    organizations: int
    employees: int
    customers: int
    deals: int
    projects: int
    support_tickets: int
    documents: int


class AccountScope(AccountModel):
    """The scope the account was computed over. The caller always states its date."""

    source_system: str
    as_of: IsoDate
    layer1_fingerprint: Sha256
    as_of_source: Literal["EXPLICIT"]
    entity_counts: AccountEntityCounts


class AccountVersions(AccountModel):
    """The versions the risk was looked up under, and the rate set's."""

    rules_version: int
    linker_version: str
    rate_set_version: str


class AccountCustomer(AccountModel):
    """The customer as recorded."""

    id: str
    name: str
    segment: str | None
    industry: str | None
    status: str | None
    since: IsoDate | None


class AccountGlance(AccountModel):
    """One line for one section. count is null only for risk that was not assessed."""

    section: SectionName
    state: Literal["RECORDED", "NONE_RECORDED", "ASSESSED", "UNASSESSED"]
    count: int | None


# ---------------------------------------------------------------------------
# The sections (A2)
# ---------------------------------------------------------------------------


class AccountBrief(AccountModel):
    """One stored brief, with its decision status as recorded now."""

    payload_hash: Sha256
    policy_version: int
    decision_status: Literal["PENDING", "APPROVED", "REJECTED"]


class AccountRisk(AccountModel):
    """The stored assessment at this scope. UNASSESSED is not the same as no risk."""

    state: AssessmentState
    band: Literal["CRITICAL", "ELEVATED", "WATCH", "NONE", "UNASSESSED"]
    executive_worthy: bool | None
    satisfied_rules: list[str]
    briefs: list[AccountBrief]


class AccountTicketCounts(AccountModel):
    """The tickets on the page, by VS-01's definitions."""

    total: int
    open: int
    open_high_priority: int
    high_priority_total: int
    sla_breaches: int
    open_high_priority_sla_breaches: int


class AccountWindow(AccountModel):
    """The busiest fourteen days, and the days its own tickets span."""

    start: IsoDate
    end: IsoDate
    count: int
    first_ticket: IsoDate
    last_ticket: IsoDate
    span_days: int


class AccountTicket(AccountModel):
    """A ticket as it stood at as_of. resolved is null while it is open."""

    id: str
    subject: str | None
    priority: str | None
    category: str | None
    state: Literal["OPEN", "RESOLVED"]
    created: IsoDate
    resolved: IsoDate | None
    assignee: str | None


class AccountSupport(AccountModel):
    """The tickets that existed at as_of."""

    state: RecordState
    counts: AccountTicketCounts
    policy_escalation: bool
    busiest_window: AccountWindow | None
    tickets: list[AccountTicket]


class AccountOpenDeal(AccountModel):
    """An open deal. A computed amount is null when it cannot be valued or has no rate."""

    id: str
    name: str
    state: Literal["OPEN_VALUED", "OPEN_UNVALUED"]
    stage: str | None
    amount: Dec | None
    currency: str | None
    probability: Dec | None
    expected_close_date: IsoDate | None
    owner: str | None
    native_weighted: Dec | None
    base_unweighted: Dec | None
    base_weighted: Dec | None


class AccountClosedDeal(AccountModel):
    """A closed deal, listed and never totalled."""

    id: str
    name: str
    stage: str | None
    amount: Dec | None
    currency: str | None
    expected_close_date: IsoDate | None
    owner: str | None


class AccountTotal(AccountModel):
    """The open valued deals in one currency, unweighted and weighted."""

    currency: str
    unweighted: Dec
    weighted: Dec


class AccountFx(AccountModel):
    """The rate set behind the base amounts. It is a stated assumption."""

    base_currency: str
    rate_set_version: str
    rate_as_of_date: IsoDate
    standing: Literal["STATED_ASSUMPTION"]
    source_note: str
    missing_currencies: list[str]


class AccountDeals(AccountModel):
    """The customer's deals. base_total is null when nothing is valued or a rate is missing."""

    state: RecordState
    open: list[AccountOpenDeal]
    closed: list[AccountClosedDeal]
    native_totals: list[AccountTotal]
    base_total: AccountTotal | None
    fx: AccountFx


class AccountProject(AccountModel):
    """A project as recorded. Its budget has no recorded currency."""

    id: str
    name: str
    status: str | None
    is_active: bool
    start_date: IsoDate | None
    end_date: IsoDate | None
    end_date_passed: bool | None
    budget: Dec | None
    budget_currency: None
    lead: str | None


class AccountProjects(AccountModel):
    """The customer's projects."""

    state: RecordState
    projects: list[AccountProject]


class AccountQuote(AccountModel):
    """Exact words of a document, and where they stand in its citable text."""

    text: str
    start: int
    end: int


class AccountContract(AccountModel):
    """A contract's terms, quoted, and the dates worked out from them; or not read, all null."""

    document_id: str
    title: str | None
    terms_state: Literal["READ", "NOT_READ"]
    effective_date: IsoDate | None
    term_months: int | None
    notice_days: int | None
    first_renewal: IsoDate | None
    next_renewal: IsoDate | None
    notice_by: IsoDate | None
    notice_state: Literal["OPEN", "PASSED"] | None
    quotes: list[AccountQuote]


class AccountContracts(AccountModel):
    """The contract documents that name the customer."""

    state: RecordState
    contracts: list[AccountContract]


class AccountRole(AccountModel):
    """One role, the ids it is about, and the stored column that gives it."""

    role: Literal["ACCOUNT_OWNER", "DEAL_OWNER", "TICKET_ASSIGNEE", "PROJECT_LEAD", "MANAGER"]
    of: list[str]
    basis: SourceKeyJoin
    carrier_field: Literal["customers.owner_source_id", "deals.owner_source_id",
                           "support_tickets.assignee_source_id", "projects.owner_source_id",
                           "employees.manager_source_id"]


class AccountPerson(AccountModel):
    """One person with every role. No email address is read or stated."""

    id: str
    name: str
    title: str | None
    department: str | None
    status: str | None
    roles: list[AccountRole]


class AccountPeople(AccountModel):
    """Everyone with a role on the page, each once."""

    state: RecordState
    people: list[AccountPerson]


class AccountDocument(AccountModel):
    """A document that names the customer.

    links holds the words that tie it to the customer and their span. Like
    VS-01's citations, each is published as an opaque object.
    """

    id: str
    title: str | None
    type: str | None
    created: IsoDate | None
    updated: IsoDate | None
    links: list[dict[str, str | int]]


class AccountDocuments(AccountModel):
    """The documents that name the customer."""

    state: RecordState
    documents: list[AccountDocument]


class AccountEvent(AccountModel):
    """One dated event. basis says if its date is recorded, planned or worked out."""

    date: IsoDate
    kind: AccountEventKind
    entity: Literal["customers", "deals", "documents", "projects", "support_tickets"]
    id: str
    basis: Literal["RECORDED", "PLANNED", "WORKED_OUT"]


class AccountTimeline(AccountModel):
    """The events up to as_of, those after it, and how many later records were left out."""

    state: RecordState
    past: list[AccountEvent]
    ahead: list[AccountEvent]
    later_records: int


class AccountNote(AccountModel):
    """A data-quality note on one record."""

    code: AccountNoteCode
    entity: AccountEntity
    id: str
    fields: list[str]
    key: str | None


# ---------------------------------------------------------------------------
# The view and the response (A1, A5, A7)
# ---------------------------------------------------------------------------


class AccountViewBody(AccountModel):
    """The canonical account, exactly as it was hashed."""

    view_version: Literal[1]
    scope: AccountScope
    versions: AccountVersions
    customer: AccountCustomer
    glance: list[AccountGlance]
    risk: AccountRisk
    support: AccountSupport
    deals: AccountDeals
    projects: AccountProjects
    contract: AccountContracts
    people: AccountPeople
    documents: AccountDocuments
    timeline: AccountTimeline
    data_quality: list[AccountNote]
    limitations: list[AccountLimitationCode]


class AccountBriefReference(AccountModel):
    """A stored brief's id, by the payload hash the view states."""

    id: CanonicalId
    payload_hash: Sha256


class AccountReferences(AccountModel):
    """The generated ids of the stored assessment and its briefs, to open them by."""

    assessment_id: CanonicalId | None
    briefs: list[AccountBriefReference]


class AccountLimitationText(AccountModel):
    """One limitation code of the view, with its wording."""

    code: AccountLimitationCode
    text: str


class AccountRecordCitation(AccountModel):
    """The canonical field a stated value was read from."""

    kind: Literal["record"]
    entity: AccountEntity
    id: str
    field: str


class AccountDocumentCitation(AccountModel):
    """The span of a document's citable text that a statement rests on."""

    kind: Literal["document"]
    document_id: str
    start: int
    end: int


AccountCitation = Annotated[AccountRecordCitation | AccountDocumentCitation,
                            Field(discriminator="kind")]


class AccountCitations(AccountModel):
    """The citations behind the customer and behind each section."""

    customer: list[AccountCitation]
    risk: list[AccountCitation]
    support: list[AccountCitation]
    deals: list[AccountCitation]
    projects: list[AccountCitation]
    contract: list[AccountCitation]
    people: list[AccountCitation]
    documents: list[AccountCitation]
    timeline: list[AccountCitation]


class AccountViewResponse(AccountModel):
    """One customer's account at one date.

    account_hash is the SHA-256 of the view's canonical JSON. references,
    limitation_texts and citations stand beside the view, outside the hash.
    """

    account_hash: Sha256
    view: AccountViewBody
    references: AccountReferences
    limitation_texts: list[AccountLimitationText]
    citations: AccountCitations
