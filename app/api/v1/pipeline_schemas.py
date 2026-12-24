"""
Pydantic response models for the pipeline view (VS-02 plan A14, A15).

Each model is one object type of plan A14, key for key. The view is hashed
before it is served, so what is served must be the JSON value that was
hashed (plan A14.10 item 4). Every model is therefore closed and strict: a
key the plan does not name is refused, a missing key is refused, no field has
a default, and no value is converted. A field that may be null is still
required. Nothing here has an alias or a computed field.

A decimal is a string in VS-01's decimal_text form and a date is a string,
YYYY-MM-DD: both are served as the view states them and never parsed.

This module imports no first-party package (plan A22.4). Where the plan
closes a vocabulary, the model states it as a Literal of its own.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

Dec = Annotated[str, Field(description="A decimal in plain notation, as a string")]
IsoDate = Annotated[str, Field(description="A date, YYYY-MM-DD")]
Sha256 = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]

LimitationCode = Literal[
    "NO_LOST_STAGE",
    "NO_ACTUAL_CLOSE_DATE",
    "NO_DEAL_HISTORY",
    "FX_STATED_ASSUMPTION",
    "SHARES_FOLLOW_RATES",
    "SOURCE_STATED_PROBABILITY",
    "SINGLE_SOURCE_SYSTEM",
    "PERIOD_HORIZON",
    "BAND_IS_NOT_MONEY",
]
NoteCode = Literal[
    "INCOMPLETE_DEAL",
    "NEGATIVE_AMOUNT",
    "STAGE_ACTIVITY_MISMATCH",
    "OWNER_KEY_MISSING",
    "OWNER_KEY_UNRESOLVED",
    "CUSTOMER_KEY_MISSING",
    "CUSTOMER_KEY_UNRESOLVED",
    "EXPECTED_CLOSE_MISSING",
    "NO_ASSESSMENT_FOR_SCOPE",
]


class PipelineModel(BaseModel):
    """What every object of the response shares: closed, strict and without defaults."""

    model_config = ConfigDict(extra="forbid", strict=True)


# ---------------------------------------------------------------------------
# scope, versions and fx (plan A14.3)
# ---------------------------------------------------------------------------


class PipelineEntityCounts(PipelineModel):
    """Records in scope per canonical entity type."""

    organizations: int
    employees: int
    customers: int
    deals: int
    projects: int
    support_tickets: int
    documents: int


class PipelineScope(PipelineModel):
    """The scope the view was computed over. The caller always states its date."""

    source_system: str
    as_of: IsoDate
    layer1_fingerprint: Sha256
    as_of_source: Literal["EXPLICIT"]
    entity_counts: PipelineEntityCounts


class PipelineVersions(PipelineModel):
    """The pipeline methodology, and the two versions the risk bands were joined under."""

    pipeline_version: int
    rules_version: int
    linker_version: str


class PipelineRate(PipelineModel):
    """One currency's rate: units of the base currency per unit of this one."""

    currency: str
    rate_to_base: Dec


class PipelineFx(PipelineModel):
    """The whole rate set. It is a stated assumption, not a market quotation."""

    base_currency: str
    rate_set_version: str
    rate_as_of_date: IsoDate
    rate_set_digest: Sha256
    standing: Literal["STATED_ASSUMPTION"]
    source_note: str
    rates: list[PipelineRate]
    used_currencies: list[str]


# ---------------------------------------------------------------------------
# Amounts and buckets (plan A14.4)
# ---------------------------------------------------------------------------


class PipelineAmount(PipelineModel):
    """An open exposure in one currency, unweighted and weighted by stated probability."""

    currency: str
    unweighted: Dec
    weighted: Dec


class PipelineBucket(PipelineModel):
    """Open valued deals under one key. native is per currency and is never summed."""

    key: str
    deal_count: int
    deal_ids: list[str]
    native: list[PipelineAmount]
    base: PipelineAmount


class PipelineCurrencyBucket(PipelineBucket):
    """The deals held in one currency, and the rate applied to them."""

    rate_to_base: Dec


class PipelineOwnerBucket(PipelineBucket):
    """One employee's deals, or those with no owner key, or with a key naming no employee."""

    kind: Literal["EMPLOYEE", "UNASSIGNED", "UNRESOLVED"]
    basis: Literal["SOURCE_KEY_JOIN"] | None
    carrier_field: Literal["deals.owner_source_id"] | None
    unresolved_keys: list[str]


class PipelinePeriodBucket(PipelineBucket):
    """The deals expected to close in one calendar month, or outside the twelve."""

    kind: Literal["OVERDUE", "MONTH", "LATER", "UNDATED"]


class PipelineBandBucket(PipelineBucket):
    """The deals of the customers in one risk band. A band groups and is never applied."""

    customer_count: int
    customer_ids: list[str]


class PipelineCustomerBucket(PipelineBucket):
    """One customer's deals with its stored band and verdict, or the deals with no customer."""

    kind: Literal["CUSTOMER", "UNLINKED"]
    band: Literal["CRITICAL", "ELEVATED", "WATCH", "NONE", "UNASSESSED"] | None
    executive_worthy: bool | None


# ---------------------------------------------------------------------------
# Counts, concentration, deals and notes (plan A14.5 to A14.9)
# ---------------------------------------------------------------------------


class PipelineStageCount(PipelineModel):
    """Every deal at one stage; the row UNSTAGED is the deals whose stage is null."""

    stage: str
    total: int
    open: int
    closed: int


class PipelineDealCounts(PipelineModel):
    """Every deal in scope, counted by state and by stage."""

    total: int
    open: int
    open_valued: int
    open_unvalued: int
    closed: int
    unvalued_deal_ids: list[str]
    by_stage: list[PipelineStageCount]


class PipelineHolder(PipelineModel):
    """One of the largest holders. pseudo marks a bucket that is not a customer or employee."""

    key: str
    pseudo: bool
    amount: Dec
    share: Dec


class PipelineCumulativeShare(PipelineModel):
    """The share of the total held by the largest holders, up to this many."""

    holders: int
    share: Dec


class PipelineConcentration(PipelineModel):
    """How concentrated one total is. With no open exposure it states no share and says why."""

    currency: str
    rate_set_version: str
    total: Dec
    holder_count: int
    top: list[PipelineHolder]
    cumulative: list[PipelineCumulativeShare]
    hhi: Dec | None
    reason: Literal["NO_OPEN_EXPOSURE"] | None


class PipelineConcentrationPair(PipelineModel):
    """Concentration of the unweighted and of the weighted total."""

    unweighted: PipelineConcentration
    weighted: PipelineConcentration


class PipelineConcentrations(PipelineModel):
    """Concentration by customer and by owner."""

    by_customer: PipelineConcentrationPair
    by_owner: PipelineConcentrationPair


class PipelineOpenDeal(PipelineModel):
    """An open deal as stored. The three computed amounts are null when it cannot be valued."""

    id: str
    state: Literal["OPEN_VALUED", "OPEN_UNVALUED"]
    stage: str | None
    is_active: Literal[True]
    amount: Dec | None
    currency: str | None
    probability: Dec | None
    expected_close_date: IsoDate | None
    owner_source_id: str | None
    owner: str | None
    customer_source_id: str | None
    customer: str | None
    native_weighted: Dec | None
    base_unweighted: Dec | None
    base_weighted: Dec | None


class PipelineClosedDeal(PipelineModel):
    """A closed deal: its stage and its activity, and no amount."""

    id: str
    stage: str | None
    is_active: Literal[False]


class PipelineNote(PipelineModel):
    """A data-quality note on one deal, or on the scope when entity and id are null."""

    code: NoteCode
    entity: Literal["deals"] | None
    id: str | None
    fields: list[str]
    key: str | None


# ---------------------------------------------------------------------------
# The view and the response (plan A14.2, A15)
# ---------------------------------------------------------------------------


class PipelineViewBody(PipelineModel):
    """The canonical view, exactly as it was hashed."""

    view_version: Literal[1]
    scope: PipelineScope
    versions: PipelineVersions
    fx: PipelineFx
    deal_counts: PipelineDealCounts
    open_pipeline: PipelineBucket
    by_currency: list[PipelineCurrencyBucket]
    by_stage: list[PipelineBucket]
    by_owner: list[PipelineOwnerBucket]
    by_expected_close: list[PipelinePeriodBucket]
    by_risk_band: list[PipelineBandBucket]
    by_customer: list[PipelineCustomerBucket]
    risk_coincidence: list[str]
    concentration: PipelineConcentrations
    open_deals: list[PipelineOpenDeal]
    closed_deals: list[PipelineClosedDeal]
    data_quality: list[PipelineNote]
    limitations: list[LimitationCode]


class PipelineLimitationText(PipelineModel):
    """One limitation code of the view, with its wording."""

    code: LimitationCode
    text: str


class PipelineCitation(PipelineModel):
    """The canonical deal field a stated value was read from."""

    kind: Literal["record"]
    entity: Literal["deals"]
    id: str
    field: str


class PipelineViewResponse(PipelineModel):
    """The pipeline view of one source system at one date.

    view_hash is the SHA-256 of the view's canonical JSON. limitation_texts
    and citations are rendered from the view and are outside the hash.
    """

    view_hash: Sha256
    view: PipelineViewBody
    limitation_texts: list[PipelineLimitationText]
    citations: list[PipelineCitation]
