/**
 * What the account panel says about one customer (VS-03 plan §2, §4 and Appendix A).
 *
 * The API computed every figure and every date. This module orders the picker, joins names from
 * the account's own records and picks the words. It adds, converts and ranks nothing, and every
 * other order is the API's.
 */

import type { AccountView, AccountViewResponse } from '@/api/schemas/accounts';
import { COPY, fill } from '@/copy';

import { formatMoneyPadded, groupPadded } from './money';
import { labelFor, type Names, type Party } from './pipeline';

export type SectionName = AccountView['glance'][number]['section'];
export type AccountDeal = AccountView['deals']['open'][number];
export type AccountProject = AccountView['projects']['projects'][number];
export type AccountContract = AccountView['contract']['contracts'][number];
export type AccountDocument = AccountView['documents']['documents'][number];
export type AccountEvent = AccountView['timeline']['past'][number];
type Role = AccountView['people']['people'][number]['roles'][number];
type Note = AccountView['data_quality'][number];

export const SECTION_TITLES: Record<SectionName, string> = {
  risk: 'Risk',
  support: 'Support',
  deals: 'Deals',
  projects: 'Projects',
  contract: 'Contract',
  people: 'People',
  documents: 'Documents',
  timeline: 'Timeline',
};

/** The words the API's own limitation text explains, so every absence uses exactly these. */
export const NONE_RECORDED = 'None recorded';

/** What an empty section adds to them. Whether a contract exists elsewhere is not known. */
export const ABSENCE: Record<Exclude<SectionName, 'risk'>, string> = {
  support: 'no support ticket for this customer up to this date.',
  deals: 'no deal for this customer.',
  projects: 'no project for this customer.',
  contract: 'no contract is on file.',
  people: 'no person for this customer.',
  documents: 'no document names this customer.',
  timeline: 'no event up to this date, and no date ahead of it.',
};

/** `1 ticket`, `5 tickets`. */
export function counted(count: number, noun: string, plural = `${noun}s`): string {
  return `${count} ${count === 1 ? noun : plural}`;
}

/** A stored word in plain form (`in_progress` reads `in progress`), or that there is none. */
export function stated(value: string | null): string {
  return value === null ? 'None stated' : value.replaceAll('_', ' ');
}

export interface CustomerOption {
  id: string;
  label: string;
}

/**
 * The picker's customers, by name and then id. The address can name one that the list does not
 * hold, or not yet; it is listed by its id alone, so the picker always shows what was asked for.
 */
export function customerOptions(
  customers: readonly { source_system: string; source_id: string; name: string }[],
  sourceSystem: string,
  chosen: string | null,
): CustomerOption[] {
  const options = customers
    .filter((customer) => customer.source_system === sourceSystem)
    .sort(
      (a, b) => a.name.localeCompare(b.name, 'en') || a.source_id.localeCompare(b.source_id, 'en'),
    )
    .map(({ source_id: id, name }) => ({ id, label: `${name} (${id})` }));
  if (chosen === null || options.some((option) => option.id === chosen)) return options;
  return [{ id: chosen, label: chosen }, ...options];
}

/** The id that opens a brief. The view names a brief by its hash; `references` holds the ids. */
export function briefIdOf(
  references: AccountViewResponse['references'],
  payloadHash: string,
): string | null {
  return references.briefs.find((brief) => brief.payload_hash === payloadHash)?.id ?? null;
}

/** Names by employee id. The account's own people include everyone that its records name. */
export function peopleNames(view: AccountView): Names {
  return new Map(view.people.people.map((person) => [person.id, person.name]));
}

/**
 * Who a record names. The API states null both for no key and for a key that names nobody, and
 * its data-quality note tells the two apart.
 */
export function partyOf(
  view: AccountView,
  entity: Note['entity'],
  id: string,
  employeeId: string | null,
): Party {
  if (employeeId !== null) {
    return { id: employeeId, label: labelFor(employeeId, peopleNames(view)) };
  }
  const unresolved = view.data_quality.find(
    (note) => note.code === 'PERSON_KEY_UNRESOLVED' && note.entity === entity && note.id === id,
  );
  return unresolved === undefined
    ? { id: null, label: 'None stated' }
    : { id: unresolved.key, label: 'Not in Layer 1' };
}

// --- Support ---------------------------------------------------------------------------------

/** The busiest recent window: how many tickets, over how many days, and between which dates. */
export function busiestWords(window: AccountView['support']['busiest_window']): string {
  if (window === null) return 'No ticket was raised recently, so no period is the busiest.';
  const { count, span_days: days, first_ticket: first, last_ticket: last } = window;
  const when =
    days === 0 ? `on one day, ${first}` : `in ${counted(days, 'day')}, from ${first} to ${last}`;
  return `Busiest recent period: ${counted(count, 'ticket')} ${when}.`;
}

// --- Deals -----------------------------------------------------------------------------------

/** An open deal in the base currency, or why it has no such amount. */
export function baseAmount(deal: AccountDeal, currency: string): string {
  if (deal.base_unweighted !== null) {
    return formatMoneyPadded({ amount: deal.base_unweighted, currency });
  }
  return deal.state === 'OPEN_UNVALUED' ? 'No value' : 'No rate';
}

export interface TotalRow {
  label: string;
  unweighted: string;
  weighted: string;
}

/**
 * The open deals' totals: one row per original currency, never added together, then the API's
 * total in the base currency. One missing rate leaves that total out.
 */
export function totalRows(deals: AccountView['deals']): TotalRow[] {
  const { native_totals: native, base_total: base, fx } = deals;
  if (native.length === 0) return [];
  const row = (label: string, total: (typeof native)[number]): TotalRow => ({
    label,
    unweighted: formatMoneyPadded({ amount: total.unweighted, currency: total.currency }),
    weighted: formatMoneyPadded({ amount: total.weighted, currency: total.currency }),
  });
  const whole = `All, in ${fx.base_currency}`;
  return [
    ...native.map((total) => row(total.currency, total)),
    base === null ? { label: whole, unweighted: 'No rate', weighted: 'No rate' } : row(whole, base),
  ];
}

/** What must stand beside the deals' amounts: each notice only when the amount it is about is. */
export function dealNotices({ open, native_totals: native, fx }: AccountView['deals']): string[] {
  const notices: string[] = [];
  if (open.some((deal) => deal.base_unweighted !== null)) {
    notices.push(
      fill(COPY.pipelineRates, { currency: fx.base_currency, date: fx.rate_as_of_date }),
    );
  }
  if (native.length > 0) notices.push(COPY.pipelineWeighted);
  if (fx.missing_currencies.length > 0) {
    notices.push(
      fill(COPY.accountRateMissing, {
        currency: fx.base_currency,
        version: fx.rate_set_version,
        currencies: fx.missing_currencies.join(', '),
      }),
    );
  }
  return notices;
}

export function unvaluedCount(open: readonly AccountDeal[]): number {
  return open.filter((deal) => deal.state === 'OPEN_UNVALUED').length;
}

// --- Projects --------------------------------------------------------------------------------

export function projectStatus({ status, is_active: active }: AccountProject): string {
  return `${status === null ? 'no status stated' : stated(status)}, ${active ? 'active' : 'not active'}`;
}

/** The end date. One that has passed is said so beside the project's state, and no more. */
export function projectEnd(project: AccountProject): string {
  const { end_date: end, end_date_passed: passed, is_active: active } = project;
  if (passed !== true) return stated(end);
  return active
    ? `${stated(end)}. This date has passed, and the project is still active.`
    : `${stated(end)}. This date has passed.`;
}

/** The source states no currency for a budget, so none is ever shown with it. */
export function budgetWords({ budget }: AccountProject): string {
  return budget === null ? 'None stated' : `${groupPadded(budget)}, currency not recorded`;
}

// --- Contract --------------------------------------------------------------------------------

/** What a contract states and what follows from it. */
type Terms =
  | 'effective_date'
  | 'term_months'
  | 'notice_days'
  | 'first_renewal'
  | 'next_renewal'
  | 'notice_by'
  | 'notice_state';
export type ReadContract = AccountContract & {
  [Key in Terms]: NonNullable<AccountContract[Key]>;
};

/** Whether the terms were read. The API then states every one of them (plan A2, A4). */
export function isRead(contract: AccountContract): contract is ReadContract {
  return contract.terms_state === 'READ';
}

/** The next renewal. On the day it falls due, that day is both past and next (plan A4). */
export function renewalWords({ next_renewal: next }: ReadContract, asOf: string): string {
  return next === asOf ? `${next}, the date of this page` : next;
}

/** The last day for notice. It is still open on that day itself. */
export function noticeWords({ notice_by: by, notice_state: state }: ReadContract): string {
  return `${by}, ${state === 'PASSED' ? 'already passed' : 'not passed yet'}`;
}

// --- People, documents and timeline ----------------------------------------------------------

export const ROLE_WORDS: Record<Role['role'], string> = {
  ACCOUNT_OWNER: 'Account owner',
  DEAL_OWNER: 'Deal owner',
  TICKET_ASSIGNEE: 'Ticket assignee',
  PROJECT_LEAD: 'Project lead',
  MANAGER: 'Manager',
};

/** The entity a role's ids belong to: the one whose column names the person. */
export function roleEntity({ carrier_field: field }: Role): string {
  return field.slice(0, field.indexOf('.'));
}

/** `report, created 2026-09-01, updated 2026-09-01`, or what the record does not state. */
export function documentWords(document: AccountDocument): string {
  const { type, created, updated } = document;
  return [
    type === null ? 'no type stated' : stated(type),
    created === null ? 'no creation date' : `created ${created}`,
    updated === null ? 'no update date' : `updated ${updated}`,
  ].join(', ');
}

/** How a document names the customer. */
export function linkWords({ basis }: AccountDocument['links'][number]): string {
  switch (basis) {
    case 'EXACT_NAME':
      return 'by full name';
    case 'ID_TOKEN':
      return 'by id';
  }
}

/** Said of a date on either side of `as_of`, so none claims that a plan was carried out. */
export const EVENT_WORDS: Record<AccountEvent['kind'], string> = {
  CUSTOMER_SINCE: 'Customer since',
  CONTRACT_EFFECTIVE: 'Contract effective date',
  DOCUMENT_DATED: 'Document created',
  TICKET_RAISED: 'Ticket raised',
  TICKET_RESOLVED: 'Ticket resolved',
  PROJECT_START: 'Project start',
  PROJECT_END: 'Project end',
  DEAL_EXPECTED_CLOSE: 'Expected close of a deal',
  CONTRACT_NOTICE_BY: 'Last day for contract notice',
  CONTRACT_RENEWAL: 'Contract renewal',
};

export const BASIS_WORDS: Record<AccountEvent['basis'], string> = {
  RECORDED: 'recorded',
  PLANNED: 'planned',
  WORKED_OUT: 'worked out',
};

/** The title of the record behind an event, from the page's own sections. */
export function eventTitle(view: AccountView, { entity, id }: AccountEvent): string | null {
  const isIt = (row: { id: string }) => row.id === id;
  switch (entity) {
    case 'customers':
      return view.customer.name;
    case 'support_tickets':
      return view.support.tickets.find(isIt)?.subject ?? null;
    case 'deals':
      return view.deals.open.find(isIt)?.name ?? null;
    case 'projects':
      return view.projects.projects.find(isIt)?.name ?? null;
    case 'documents':
      return view.documents.documents.find(isIt)?.title ?? null;
  }
}

/** What an earlier date leaves out, or null when it leaves out nothing (plan A4). */
export function laterWords({ timeline, scope }: AccountView): string | null {
  const { later_records: later } = timeline;
  if (later === 0) return null;
  const events = counted(later, 'recorded event');
  return `${events} dated after ${scope.as_of} ${later === 1 ? 'is' : 'are'} left out.`;
}

/** Each data-quality note in words (plan A6, and VS-02's deal notes). */
export const NOTE_WORDS: Record<Note['code'], string> = {
  CONTRACT_TERMS_NOT_READ: 'The terms of this contract were not read.',
  DEAL_RATE_MISSING: 'No exchange rate is held for the currency of this deal.',
  EXPECTED_CLOSE_MISSING: 'This deal states no expected close date.',
  INCOMPLETE_DEAL: 'This open deal lacks a field, so it is in no total.',
  NEGATIVE_AMOUNT: 'This open deal states an amount below zero, so it is in no total.',
  PERSON_KEY_MISSING: 'This record names no person.',
  PERSON_KEY_UNRESOLVED: 'This record names a person that the source system does not hold.',
  PROJECT_DATE_MISSING: 'This project lacks a start or an end date.',
  STAGE_ACTIVITY_MISMATCH: 'The stage of this deal does not agree with whether it is open.',
  TICKET_UNDATED: 'This ticket has no creation date, so it is not on this page.',
};

// --- At a glance -----------------------------------------------------------------------------

/** `none open`, `4 open`. */
const some = (count: number, words: string) => `${count === 0 ? 'none' : count} ${words}`;

const GLANCE: Record<SectionName, (view: AccountView) => string> = {
  risk: ({ risk: { state, briefs } }) => {
    if (state === 'UNASSESSED') return 'Not assessed at this date';
    if (briefs.length === 0) return 'No brief';
    const statuses = briefs.map((brief) => brief.decision_status).join(', ');
    return `${counted(briefs.length, 'brief')}: ${statuses}`;
  },
  support: ({ support: { counts } }) => {
    const urgent =
      counts.open === 0 ? '' : ` (${some(counts.open_high_priority, 'high priority')})`;
    return `${counted(counts.total, 'ticket')}, ${some(counts.open, 'open')}${urgent}`;
  },
  // Original amounts only: a converted one would need its rate notice here too.
  deals: ({ deals: { open, closed, native_totals: native } }) => {
    const amounts = native.map(({ currency, unweighted }) =>
      formatMoneyPadded({ amount: unweighted, currency }),
    );
    const unvalued = unvaluedCount(open);
    const parts = [open.length === 0 ? 'No open deal' : counted(open.length, 'open deal')];
    if (amounts.length > 0) parts.push(amounts.join(' and '));
    if (unvalued > 0) parts.push(`${unvalued} with no value`);
    if (closed.length > 0) parts.push(counted(closed.length, 'closed deal'));
    return parts.join(', ');
  },
  projects: ({ projects: { projects } }) => {
    const active = projects.filter((project) => project.is_active);
    const late = active.filter((project) => project.end_date_passed === true).length;
    const lateWords = late === 0 ? '' : `; ${late} still active after the end date`;
    return `${counted(projects.length, 'project')}, ${some(active.length, 'active')}${lateWords}`;
  },
  contract: ({ contract: { contracts }, scope }) =>
    contracts
      .map((contract) =>
        isRead(contract)
          ? `Next renewal ${renewalWords(contract, scope.as_of)}; last day for notice ${noticeWords(contract)} (worked out)`
          : 'On file, but its terms were not read',
      )
      .join('. '),
  people: (view) => {
    const { people } = view.people;
    const owner = people.find((person) =>
      person.roles.some(({ role }) => role === 'ACCOUNT_OWNER'),
    );
    const { label } = partyOf(view, 'customers', view.customer.id, owner?.id ?? null);
    return `${counted(people.length, 'person', 'people')}, account owner: ${label}`;
  },
  documents: ({ documents: { documents } }) =>
    `${counted(documents.length, 'document names', 'documents name')} this customer`,
  timeline: ({ timeline: { past, ahead } }) => {
    const [next] = ahead;
    if (next === undefined) return `${counted(past.length, 'event')} up to this date`;
    return `Next date ahead: ${next.date}, ${EVENT_WORDS[next.kind].toLowerCase()} (${BASIS_WORDS[next.basis]})`;
  },
};

/** One section's line at the top of the page. */
export function glanceWords(
  view: AccountView,
  { section, state }: AccountView['glance'][number],
): string {
  return state === 'NONE_RECORDED' ? NONE_RECORDED : GLANCE[section](view);
}
