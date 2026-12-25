/**
 * The customer account (DERIVED from `app/api/v1/accounts_schemas.py`, VS-03 M2; plan Appendix A).
 *
 * Amounts and probabilities are decimal strings and dates are the strings the API sent. The view
 * is shown exactly as the API computed it: nothing here or above adds, converts or re-hashes it.
 */

import { z } from 'zod';

import { count, decimalText, integer, isoDate, sha256Hex, uuid } from './common';

export const accountSectionName = z.enum([
  'risk',
  'support',
  'deals',
  'projects',
  'contract',
  'people',
  'documents',
  'timeline',
]);

export const accountLimitationCode = z.enum([
  'RECORDS_AS_SNAPSHOT',
  'ABSENCE_OF_RECORD',
  'NO_ACTUAL_CLOSE_DATE',
  'FX_STATED_ASSUMPTION',
  'SOURCE_STATED_PROBABILITY',
  'BUDGET_WITHOUT_CURRENCY',
  'CONTRACT_DATES_WORKED_OUT',
  'DOCUMENTS_NAME_THE_CUSTOMER',
  'DECISIONS_AS_RECORDED_NOW',
]);

export const accountNoteCode = z.enum([
  'CONTRACT_TERMS_NOT_READ',
  'DEAL_RATE_MISSING',
  'EXPECTED_CLOSE_MISSING',
  'INCOMPLETE_DEAL',
  'NEGATIVE_AMOUNT',
  'PERSON_KEY_MISSING',
  'PERSON_KEY_UNRESOLVED',
  'PROJECT_DATE_MISSING',
  'STAGE_ACTIVITY_MISMATCH',
  'TICKET_UNDATED',
]);

export const accountEventKind = z.enum([
  'CUSTOMER_SINCE',
  'CONTRACT_EFFECTIVE',
  'DOCUMENT_DATED',
  'TICKET_RAISED',
  'TICKET_RESOLVED',
  'PROJECT_START',
  'PROJECT_END',
  'DEAL_EXPECTED_CLOSE',
  'CONTRACT_NOTICE_BY',
  'CONTRACT_RENEWAL',
]);

export const accountRoleName = z.enum([
  'ACCOUNT_OWNER',
  'DEAL_OWNER',
  'TICKET_ASSIGNEE',
  'PROJECT_LEAD',
  'MANAGER',
]);

const text = z.string();
const entity = z.enum([
  'customers',
  'deals',
  'documents',
  'employees',
  'projects',
  'support_tickets',
]);
const recordState = z.enum(['RECORDED', 'NONE_RECORDED']);

const ticket = z.strictObject({
  id: text,
  subject: text.nullable(),
  priority: text.nullable(),
  category: text.nullable(),
  state: z.enum(['OPEN', 'RESOLVED']),
  created: isoDate,
  resolved: isoDate.nullable(),
  assignee: text.nullable(),
});

const dealFields = {
  id: text,
  name: text,
  stage: text.nullable(),
  amount: decimalText.nullable(),
  currency: text.nullable(),
  expected_close_date: isoDate.nullable(),
  owner: text.nullable(),
};

const total = z.strictObject({ currency: text, unweighted: decimalText, weighted: decimalText });

const event = z.strictObject({
  date: isoDate,
  kind: accountEventKind,
  entity: z.enum(['customers', 'deals', 'documents', 'projects', 'support_tickets']),
  id: text,
  basis: z.enum(['RECORDED', 'PLANNED', 'WORKED_OUT']),
});

const accountViewBody = z.strictObject({
  view_version: z.literal(1),
  scope: z.strictObject({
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
  }),
  versions: z.strictObject({
    rules_version: integer,
    linker_version: text,
    rate_set_version: text,
  }),
  customer: z.strictObject({
    id: text,
    name: text,
    segment: text.nullable(),
    industry: text.nullable(),
    status: text.nullable(),
    since: isoDate.nullable(),
  }),
  glance: z.array(
    z.strictObject({
      section: accountSectionName,
      state: z.enum(['RECORDED', 'NONE_RECORDED', 'ASSESSED', 'UNASSESSED']),
      /** Null only for risk that was not assessed. */
      count: count.nullable(),
    }),
  ),
  risk: z.strictObject({
    state: z.enum(['ASSESSED', 'UNASSESSED']),
    band: z.enum(['CRITICAL', 'ELEVATED', 'WATCH', 'NONE', 'UNASSESSED']),
    executive_worthy: z.boolean().nullable(),
    satisfied_rules: z.array(text),
    briefs: z.array(
      z.strictObject({
        payload_hash: sha256Hex,
        policy_version: integer,
        decision_status: z.enum(['PENDING', 'APPROVED', 'REJECTED']),
      }),
    ),
  }),
  support: z.strictObject({
    state: recordState,
    counts: z.strictObject({
      total: count,
      open: count,
      open_high_priority: count,
      high_priority_total: count,
      sla_breaches: count,
      open_high_priority_sla_breaches: count,
    }),
    policy_escalation: z.boolean(),
    busiest_window: z
      .strictObject({
        start: isoDate,
        end: isoDate,
        count,
        first_ticket: isoDate,
        last_ticket: isoDate,
        span_days: count,
      })
      .nullable(),
    tickets: z.array(ticket),
  }),
  deals: z.strictObject({
    state: recordState,
    open: z.array(
      z.strictObject({
        ...dealFields,
        state: z.enum(['OPEN_VALUED', 'OPEN_UNVALUED']),
        probability: decimalText.nullable(),
        native_weighted: decimalText.nullable(),
        base_unweighted: decimalText.nullable(),
        base_weighted: decimalText.nullable(),
      }),
    ),
    closed: z.array(z.strictObject(dealFields)),
    /** One entry per currency; never added together. */
    native_totals: z.array(total),
    base_total: total.nullable(),
    fx: z.strictObject({
      base_currency: text,
      rate_set_version: text,
      rate_as_of_date: isoDate,
      standing: z.literal('STATED_ASSUMPTION'),
      source_note: text,
      missing_currencies: z.array(text),
    }),
  }),
  projects: z.strictObject({
    state: recordState,
    projects: z.array(
      z.strictObject({
        id: text,
        name: text,
        status: text.nullable(),
        is_active: z.boolean(),
        start_date: isoDate.nullable(),
        end_date: isoDate.nullable(),
        end_date_passed: z.boolean().nullable(),
        budget: decimalText.nullable(),
        budget_currency: z.null(),
        lead: text.nullable(),
      }),
    ),
  }),
  contract: z.strictObject({
    state: recordState,
    contracts: z.array(
      z.strictObject({
        document_id: text,
        title: text.nullable(),
        terms_state: z.enum(['READ', 'NOT_READ']),
        effective_date: isoDate.nullable(),
        term_months: count.nullable(),
        notice_days: count.nullable(),
        first_renewal: isoDate.nullable(),
        next_renewal: isoDate.nullable(),
        notice_by: isoDate.nullable(),
        notice_state: z.enum(['OPEN', 'PASSED']).nullable(),
        quotes: z.array(z.strictObject({ text, start: count, end: count })),
      }),
    ),
  }),
  people: z.strictObject({
    state: recordState,
    people: z.array(
      z.strictObject({
        id: text,
        name: text,
        title: text.nullable(),
        department: text.nullable(),
        status: text.nullable(),
        roles: z.array(
          z.strictObject({
            role: accountRoleName,
            of: z.array(text),
            basis: z.literal('SOURCE_KEY_JOIN'),
            carrier_field: z.enum([
              'customers.owner_source_id',
              'deals.owner_source_id',
              'support_tickets.assignee_source_id',
              'projects.owner_source_id',
              'employees.manager_source_id',
            ]),
          }),
        ),
      }),
    ),
  }),
  documents: z.strictObject({
    state: recordState,
    documents: z.array(
      z.strictObject({
        id: text,
        title: text.nullable(),
        type: text.nullable(),
        created: isoDate.nullable(),
        updated: isoDate.nullable(),
        links: z.array(
          z.strictObject({
            basis: z.enum(['EXACT_NAME', 'ID_TOKEN']),
            matched_token: text,
            start: count,
            end: count,
          }),
        ),
      }),
    ),
  }),
  timeline: z.strictObject({
    state: recordState,
    past: z.array(event),
    ahead: z.array(event),
    later_records: count,
  }),
  data_quality: z.array(
    z.strictObject({
      code: accountNoteCode,
      entity,
      id: text,
      fields: z.array(text),
      key: text.nullable(),
    }),
  ),
  limitations: z.array(accountLimitationCode),
});

const citations = z.array(
  z.discriminatedUnion('kind', [
    z.strictObject({ kind: z.literal('record'), entity, id: text, field: text }),
    z.strictObject({ kind: z.literal('document'), document_id: text, start: count, end: count }),
  ]),
);

export const accountViewResponse = z.strictObject({
  account_hash: sha256Hex,
  view: accountViewBody,
  /** The generated ids of the stored assessment and its briefs, to open them by. */
  references: z.strictObject({
    assessment_id: uuid.nullable(),
    briefs: z.array(z.strictObject({ id: uuid, payload_hash: sha256Hex })),
  }),
  limitation_texts: z.array(z.strictObject({ code: accountLimitationCode, text })),
  citations: z.strictObject({
    customer: citations,
    risk: citations,
    support: citations,
    deals: citations,
    projects: citations,
    contract: citations,
    people: citations,
    documents: citations,
    timeline: citations,
  }),
});

export type AccountViewResponse = z.infer<typeof accountViewResponse>;
export type AccountView = AccountViewResponse['view'];
