/**
 * The pipeline view (DERIVED from `app/api/v1/pipeline_schemas.py`, VS-02 M4).
 *
 * Amounts, rates, shares and probabilities are decimal strings. The view is shown exactly as the
 * API computed it: nothing here or above adds, converts or re-hashes an amount.
 */

import { z } from 'zod';

import { count, decimalText, integer, isoDate, sha256Hex } from './common';

export const pipelineBand = z.enum(['CRITICAL', 'ELEVATED', 'WATCH', 'NONE', 'UNASSESSED']);

export const pipelineLimitationCode = z.enum([
  'NO_LOST_STAGE',
  'NO_ACTUAL_CLOSE_DATE',
  'NO_DEAL_HISTORY',
  'FX_STATED_ASSUMPTION',
  'SHARES_FOLLOW_RATES',
  'SOURCE_STATED_PROBABILITY',
  'SINGLE_SOURCE_SYSTEM',
  'PERIOD_HORIZON',
  'BAND_IS_NOT_MONEY',
]);

export const pipelineNoteCode = z.enum([
  'INCOMPLETE_DEAL',
  'NEGATIVE_AMOUNT',
  'STAGE_ACTIVITY_MISMATCH',
  'OWNER_KEY_MISSING',
  'OWNER_KEY_UNRESOLVED',
  'CUSTOMER_KEY_MISSING',
  'CUSTOMER_KEY_UNRESOLVED',
  'EXPECTED_CLOSE_MISSING',
  'NO_ASSESSMENT_FOR_SCOPE',
]);

const amount = z.strictObject({
  currency: z.string(),
  unweighted: decimalText,
  weighted: decimalText,
});

const bucketFields = {
  key: z.string(),
  deal_count: count,
  deal_ids: z.array(z.string()),
  /** One entry per currency; never added together. */
  native: z.array(amount),
  base: amount,
};
const bucket = z.strictObject(bucketFields);

const concentration = z.strictObject({
  currency: z.string(),
  rate_set_version: z.string(),
  total: decimalText,
  holder_count: count,
  top: z.array(
    z.strictObject({
      key: z.string(),
      /** True for a bucket that is no customer or employee, such as UNLINKED. */
      pseudo: z.boolean(),
      amount: decimalText,
      share: decimalText,
    }),
  ),
  cumulative: z.array(z.strictObject({ holders: count, share: decimalText })),
  hhi: decimalText.nullable(),
  reason: z.literal('NO_OPEN_EXPOSURE').nullable(),
});
const concentrationPair = z.strictObject({ unweighted: concentration, weighted: concentration });

const openDeal = z.strictObject({
  id: z.string(),
  state: z.enum(['OPEN_VALUED', 'OPEN_UNVALUED']),
  stage: z.string().nullable(),
  is_active: z.literal(true),
  amount: decimalText.nullable(),
  currency: z.string().nullable(),
  probability: decimalText.nullable(),
  expected_close_date: isoDate.nullable(),
  owner_source_id: z.string().nullable(),
  owner: z.string().nullable(),
  customer_source_id: z.string().nullable(),
  customer: z.string().nullable(),
  native_weighted: decimalText.nullable(),
  base_unweighted: decimalText.nullable(),
  base_weighted: decimalText.nullable(),
});

export const pipelineView = z.strictObject({
  view_version: z.literal(1),
  scope: z.strictObject({
    source_system: z.string(),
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
  }),
  versions: z.strictObject({
    pipeline_version: integer,
    rules_version: integer,
    linker_version: z.string(),
  }),
  fx: z.strictObject({
    base_currency: z.string(),
    rate_set_version: z.string(),
    rate_as_of_date: isoDate,
    rate_set_digest: sha256Hex,
    standing: z.literal('STATED_ASSUMPTION'),
    source_note: z.string(),
    rates: z.array(z.strictObject({ currency: z.string(), rate_to_base: decimalText })),
    used_currencies: z.array(z.string()),
  }),
  deal_counts: z.strictObject({
    total: count,
    open: count,
    open_valued: count,
    open_unvalued: count,
    closed: count,
    unvalued_deal_ids: z.array(z.string()),
    by_stage: z.array(
      z.strictObject({ stage: z.string(), total: count, open: count, closed: count }),
    ),
  }),
  open_pipeline: bucket,
  by_currency: z.array(z.strictObject({ ...bucketFields, rate_to_base: decimalText })),
  by_stage: z.array(bucket),
  by_owner: z.array(
    z.strictObject({
      ...bucketFields,
      kind: z.enum(['EMPLOYEE', 'UNASSIGNED', 'UNRESOLVED']),
      basis: z.literal('SOURCE_KEY_JOIN').nullable(),
      carrier_field: z.literal('deals.owner_source_id').nullable(),
      unresolved_keys: z.array(z.string()),
    }),
  ),
  by_expected_close: z.array(
    z.strictObject({
      ...bucketFields,
      kind: z.enum(['OVERDUE', 'MONTH', 'LATER', 'UNDATED']),
    }),
  ),
  by_risk_band: z.array(
    z.strictObject({
      ...bucketFields,
      customer_count: count,
      customer_ids: z.array(z.string()),
    }),
  ),
  by_customer: z.array(
    z.strictObject({
      ...bucketFields,
      kind: z.enum(['CUSTOMER', 'UNLINKED']),
      band: pipelineBand.nullable(),
      executive_worthy: z.boolean().nullable(),
    }),
  ),
  /** Customers at WATCH or above that hold an open deal. */
  risk_coincidence: z.array(z.string()),
  concentration: z.strictObject({ by_customer: concentrationPair, by_owner: concentrationPair }),
  open_deals: z.array(openDeal),
  closed_deals: z.array(
    z.strictObject({
      id: z.string(),
      stage: z.string().nullable(),
      is_active: z.literal(false),
    }),
  ),
  data_quality: z.array(
    z.strictObject({
      code: pipelineNoteCode,
      entity: z.literal('deals').nullable(),
      id: z.string().nullable(),
      fields: z.array(z.string()),
      key: z.string().nullable(),
    }),
  ),
  limitations: z.array(pipelineLimitationCode),
});

export const pipelineViewResponse = z.strictObject({
  view_hash: sha256Hex,
  view: pipelineView,
  limitation_texts: z.array(z.strictObject({ code: pipelineLimitationCode, text: z.string() })),
  citations: z.array(
    z.strictObject({
      kind: z.literal('record'),
      entity: z.literal('deals'),
      id: z.string(),
      field: z.string(),
    }),
  ),
});

export type PipelineBand = z.infer<typeof pipelineBand>;
export type PipelineView = z.infer<typeof pipelineView>;
export type PipelineViewResponse = z.infer<typeof pipelineViewResponse>;
