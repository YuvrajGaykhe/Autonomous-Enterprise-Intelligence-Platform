"""
Pydantic request and response models for the situations (VS-04 plan §5.3, Appendix A).

A situation's payload is hashed before it is served, and a decision names that hash, so what is
served must be the JSON value that was hashed. Every response model is therefore closed and
strict: a key the plan does not name is refused, a missing key is refused, no field has a
default, and no value is converted. A field that may be null is still required. The one key
that is not always there, a rule's id on a piece of evidence, has a model of its own.

The request body refuses unknown keys, and every text of it that could reach PostgreSQL uses a
shared type that refuses what the database cannot hold.

Where the plan closes a vocabulary, the model states it as a Literal of its own, and this module
imports no domain package. A test pins each Literal to the code that produces the words.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.api.v1.stated import AsOf, SourceId, SourceSystem, StoredText

IsoDate = Annotated[str, Field(description="A date, YYYY-MM-DD")]
Sha256 = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
CanonicalId = Annotated[str, Field(description="A generated id, as a UUID string")]

FunctionName = Literal["SUPPORT", "SALES", "FINANCE"]
StanceName = Literal["ADVANCE", "RESTRAIN", "NEUTRAL"]
ActionName = Literal[
    "ESCALATE_TO_ACCOUNT_OWNER_PER_SLA",
    "SCHEDULE_EXECUTIVE_SPONSOR_CALL",
    "ASSIGN_DEDICATED_SUPPORT_OWNER",
    "PAUSE_DEAL_PUSH_UNTIL_TICKETS_RESOLVED",
    "REVIEW_INVOICE_DISPUTE",
    "ACCELERATE_DEAL_CLOSE",
    "NO_ACTION",
    "RENEW_CONTRACT_BEFORE_DEAL",
]
DecisionName = Literal["APPROVED", "REJECTED"]
StatusName = Literal["PENDING", "APPROVED", "REJECTED"]
SituationLimitationCode = Literal[
    "RECORDS_AS_SNAPSHOT",
    "THREE_FUNCTIONS_ASKED",
    "SILENCE_IS_NOT_AGREEMENT",
    "CONTRACT_DATES_WORKED_OUT",
    "RULE_DOCUMENTS_ARE_FIXED",
    "NOTHING_IS_CARRIED_OUT",
    "DECISION_HOLDS_FOR_ITS_DATE",
    "DECISIONS_AS_RECORDED_NOW",
    "CHURN_BRIEF_STANDS_APART",
]


class SituationModel(BaseModel):
    """What every object of a response shares: closed, strict and without defaults."""

    model_config = ConfigDict(extra="forbid", strict=True)


# ---------------------------------------------------------------------------
# One situation's payload, exactly as it was hashed
# ---------------------------------------------------------------------------


class SituationEntityCounts(SituationModel):
    """Records in scope per canonical entity type, for the whole source system."""

    organizations: int
    employees: int
    customers: int
    deals: int
    projects: int
    support_tickets: int
    documents: int


class SituationScope(SituationModel):
    """The scope the situations were worked out over. The caller always states its date."""

    source_system: str
    as_of: IsoDate
    layer1_fingerprint: Sha256
    as_of_source: Literal["EXPLICIT"]
    entity_counts: SituationEntityCounts


class SituationRuleVersions(SituationModel):
    """The versions of both rule files."""

    conflict_policy: int
    situation_rules: int


class SituationCustomer(SituationModel):
    """The customer whose deal it is."""

    entity: Literal["customers"]
    id: str
    name: str


class SituationRecordCitation(SituationModel):
    """The canonical field a claim was read from."""

    kind: Literal["record"]
    entity: Literal["organizations", "employees", "customers", "deals", "projects",
                    "support_tickets", "documents"]
    id: str
    field: str


class SituationDocumentCitation(SituationModel):
    """The span of a document's citable text that a claim rests on."""

    kind: Literal["document"]
    document_id: str
    start: int
    end: int


SituationCitation = Annotated[SituationRecordCitation | SituationDocumentCitation,
                              Field(discriminator="kind")]


class SituationFactEvidence(SituationModel):
    """A recorded fact, a derived relationship or a span of a document."""

    kind: Literal["CANONICAL_FACT", "DERIVED_RELATIONSHIP", "DOCUMENT_SPAN"]
    citation: SituationCitation


class SituationRuleEvidence(SituationModel):
    """A rule, and the document it rests on."""

    kind: Literal["DETERMINISTIC_RULE"]
    citation: SituationCitation
    rule_id: str


SituationEvidence = Annotated[SituationFactEvidence | SituationRuleEvidence,
                              Field(discriminator="kind")]


class SituationPosition(SituationModel):
    """What one function wants for the deal, with its reason and evidence."""

    function: FunctionName
    stance: StanceName
    proposed_action: ActionName
    object_ref: str
    rationale: str
    evidence: list[SituationEvidence]


class SituationCondition(SituationModel):
    """One condition of the rule, and what it was held against."""

    name: str
    required: str | int
    found: str | int
    holds: bool


class SituationOutcome(SituationModel):
    """How the situation stands. Undecided, it recommends nothing and says why."""

    state: Literal["DECIDED", "UNDECIDED"]
    rule: str | None
    recommended_action: ActionName | None
    rationale: str | None
    evidence: list[SituationEvidence]
    conditions: list[SituationCondition]
    why: list[str]


class SituationPayload(SituationModel):
    """One situation, exactly as it was hashed."""

    situation_version: Literal[1]
    scope: SituationScope
    rules: SituationRuleVersions
    customer: SituationCustomer
    risk_band: Literal["NONE", "WATCH", "ELEVATED", "CRITICAL"]
    object_ref: str
    object_name: str
    positions: list[SituationPosition]
    outcome: SituationOutcome


# ---------------------------------------------------------------------------
# What stands beside a payload, and the two responses
# ---------------------------------------------------------------------------


class SituationDecisionResponse(SituationModel):
    """One recorded decision on a situation. approved_action is null for a rejection."""

    id: uuid.UUID
    object_ref: str
    payload_hash: Sha256
    actor: str
    decision: DecisionName
    approved_action: ActionName | None
    note: str | None
    decided_at: datetime
    supersedes_id: uuid.UUID | None


class SituationChurnBrief(SituationModel):
    """One stored churn brief of the customer, with its decision status as recorded now."""

    id: CanonicalId
    payload_hash: Sha256
    policy_version: int
    decision_status: StatusName


class SituationChurn(SituationModel):
    """The stored assessment of the customer at exactly this scope, or null, and its briefs."""

    assessment_id: CanonicalId | None
    briefs: list[SituationChurnBrief]


class SituationItem(SituationModel):
    """One situation. Only payload is covered by payload_hash."""

    payload_hash: Sha256
    payload: SituationPayload
    decision_status: StatusName
    decisions: list[SituationDecisionResponse]
    churn: SituationChurn


class SituationFunctionCount(SituationModel):
    """On how many open deals one function has a position."""

    function: FunctionName
    open_deals: int


class SituationLookedAt(SituationModel):
    """What was looked at, which explains an empty list."""

    open_deals: int
    positions: list[SituationFunctionCount]


class SituationLimitationText(SituationModel):
    """One limitation code with its wording."""

    code: SituationLimitationCode
    text: str


class SituationsResponse(SituationModel):
    """Every open deal on which two or more functions want different things at one date."""

    scope: SituationScope
    looked_at: SituationLookedAt
    situations: list[SituationItem]
    limitation_texts: list[SituationLimitationText]


# ---------------------------------------------------------------------------
# The one request body
# ---------------------------------------------------------------------------


class SituationDecisionRequest(BaseModel):
    """Record a human decision on a situation as it was shown.

    payload_hash is the hash the person saw. actor is recorded exactly as
    supplied; it is asserted, never authenticated. action is the approved one:
    it must be named for an undecided situation, may be left null for a decided
    one, and is null for a rejection. supersedes_id is null only for the first
    decision, and otherwise names the latest.
    """

    model_config = ConfigDict(extra="forbid")

    as_of: AsOf
    source_system: SourceSystem = "csv_demo"
    object_ref: SourceId
    payload_hash: Sha256
    actor: StoredText = Field(min_length=1, max_length=255)
    decision: DecisionName
    action: StoredText | None = None
    note: StoredText | None = Field(default=None, max_length=2000)
    supersedes_id: uuid.UUID | None = None
