/**
 * The situations between functions and the one decision on each (DERIVED from
 * `app/api/v1/situations_schemas.py`, VS-04 M2; plan Appendix A).
 *
 * A situation's payload is shown exactly as the API computed it: nothing here or above settles,
 * orders or re-hashes anything.
 */

import { z } from 'zod';

import { count, integer, isoDate, isoDateTime, sha256Hex, uuid } from './common';

export const situationFunction = z.enum(['SUPPORT', 'SALES', 'FINANCE']);
export const situationStance = z.enum(['ADVANCE', 'RESTRAIN', 'NEUTRAL']);
export const situationAction = z.enum([
  'ESCALATE_TO_ACCOUNT_OWNER_PER_SLA',
  'SCHEDULE_EXECUTIVE_SPONSOR_CALL',
  'ASSIGN_DEDICATED_SUPPORT_OWNER',
  'PAUSE_DEAL_PUSH_UNTIL_TICKETS_RESOLVED',
  'REVIEW_INVOICE_DISPUTE',
  'ACCELERATE_DEAL_CLOSE',
  'NO_ACTION',
  'RENEW_CONTRACT_BEFORE_DEAL',
]);

export const situationLimitationCode = z.enum([
  'RECORDS_AS_SNAPSHOT',
  'THREE_FUNCTIONS_ASKED',
  'SILENCE_IS_NOT_AGREEMENT',
  'CONTRACT_DATES_WORKED_OUT',
  'RULE_DOCUMENTS_ARE_FIXED',
  'NOTHING_IS_CARRIED_OUT',
  'DECISION_HOLDS_FOR_ITS_DATE',
  'DECISIONS_AS_RECORDED_NOW',
  'CHURN_BRIEF_STANDS_APART',
]);

const text = z.string();
const choice = z.enum(['APPROVED', 'REJECTED']);
const status = z.enum(['PENDING', 'APPROVED', 'REJECTED']);

const citation = z.discriminatedUnion('kind', [
  z.strictObject({
    kind: z.literal('record'),
    entity: z.enum([
      'organizations',
      'employees',
      'customers',
      'deals',
      'projects',
      'support_tickets',
      'documents',
    ]),
    id: text,
    field: text,
  }),
  z.strictObject({ kind: z.literal('document'), document_id: text, start: count, end: count }),
]);

/** A rule's id is there on a rule's evidence, and nowhere else. */
const evidence = z.discriminatedUnion('kind', [
  z.strictObject({
    kind: z.enum(['CANONICAL_FACT', 'DERIVED_RELATIONSHIP', 'DOCUMENT_SPAN']),
    citation,
  }),
  z.strictObject({ kind: z.literal('DETERMINISTIC_RULE'), citation, rule_id: text }),
]);

const position = z.strictObject({
  function: situationFunction,
  stance: situationStance,
  proposed_action: situationAction,
  object_ref: text,
  rationale: text,
  evidence: z.array(evidence),
});

/** A condition's name is not closed: one this page does not know is shown as it is. */
const condition = z.strictObject({
  name: text,
  required: z.union([text, integer]),
  found: z.union([text, integer]),
  holds: z.boolean(),
});

const outcome = z.strictObject({
  state: z.enum(['DECIDED', 'UNDECIDED']),
  rule: text.nullable(),
  recommended_action: situationAction.nullable(),
  rationale: text.nullable(),
  evidence: z.array(evidence),
  conditions: z.array(condition),
  why: z.array(text),
});

const scope = z.strictObject({
  source_system: text,
  as_of: isoDate,
  layer1_fingerprint: sha256Hex,
  as_of_source: z.literal('EXPLICIT'),
  entity_counts: z.strictObject({
    organizations: count,
    employees: count,
    customers: count,
    deals: count,
    projects: count,
    support_tickets: count,
    documents: count,
  }),
});

const payload = z.strictObject({
  situation_version: z.literal(1),
  scope,
  rules: z.strictObject({ conflict_policy: integer, situation_rules: integer }),
  customer: z.strictObject({ entity: z.literal('customers'), id: text, name: text }),
  risk_band: z.enum(['NONE', 'WATCH', 'ELEVATED', 'CRITICAL']),
  object_ref: text,
  object_name: text,
  positions: z.array(position),
  outcome,
});

export const situationDecisionResponse = z.strictObject({
  id: uuid,
  object_ref: text,
  payload_hash: sha256Hex,
  actor: text,
  decision: choice,
  approved_action: situationAction.nullable(),
  note: text.nullable(),
  decided_at: isoDateTime,
  supersedes_id: uuid.nullable(),
});

const situation = z.strictObject({
  payload_hash: sha256Hex,
  payload,
  decision_status: status,
  /** First to head. */
  decisions: z.array(situationDecisionResponse),
  /** VS-01's assessment of the customer at exactly this scope, or null, and its briefs. */
  churn: z.strictObject({
    assessment_id: uuid.nullable(),
    briefs: z.array(
      z.strictObject({
        id: uuid,
        payload_hash: sha256Hex,
        policy_version: integer,
        decision_status: status,
      }),
    ),
  }),
});

export const situationsResponse = z.strictObject({
  scope,
  looked_at: z.strictObject({
    open_deals: count,
    positions: z.array(z.strictObject({ function: situationFunction, open_deals: count })),
  }),
  situations: z.array(situation),
  limitation_texts: z.array(z.strictObject({ code: situationLimitationCode, text })),
});

export const situationDecisionRequest = z.strictObject({
  as_of: isoDate,
  source_system: text,
  object_ref: text,
  payload_hash: sha256Hex,
  actor: text,
  decision: choice,
  /** The approved action: null for a rejection, and may be null for a settled situation. */
  action: situationAction.nullable(),
  note: text.nullable(),
  supersedes_id: uuid.nullable(),
});

export type SituationsResponse = z.infer<typeof situationsResponse>;
export type Situation = z.infer<typeof situation>;
export type SituationPayload = z.infer<typeof payload>;
export type SituationPosition = z.infer<typeof position>;
export type SituationOutcome = z.infer<typeof outcome>;
export type SituationCondition = z.infer<typeof condition>;
export type SituationEvidence = z.infer<typeof evidence>;
export type SituationDecision = z.infer<typeof situationDecisionResponse>;
export type SituationDecisionRequest = z.infer<typeof situationDecisionRequest>;
