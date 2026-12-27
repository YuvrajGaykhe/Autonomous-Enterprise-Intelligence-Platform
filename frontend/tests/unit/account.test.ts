/**
 * The account panel's pure logic and words (VS-03 plan §2, §4, A2, A4, A6), over the recorded
 * accounts. A case the demo data does not hold is made by changing a copy of a recorded account;
 * `changed` marks every such test.
 */

import { describe, expect, it } from 'vitest';

import type { AccountView, AccountViewResponse } from '@/api/schemas/accounts';
import { COPY } from '@/copy';
import {
  EVENT_WORDS,
  NONE_RECORDED,
  NOTE_WORDS,
  baseAmount,
  briefIdOf,
  budgetWords,
  busiestWords,
  customerOptions,
  dealNotices,
  documentWords,
  eventTitle,
  glanceWords,
  isRead,
  laterWords,
  linkWords,
  noticeWords,
  partyOf,
  peopleNames,
  projectEnd,
  projectStatus,
  renewalWords,
  roleEntity,
  stated,
  totalRows,
  unvaluedCount,
  type AccountContract,
  type AccountDeal,
  type AccountDocument,
  type AccountProject,
  type ReadContract,
  type SectionName,
} from '@/domain/account';
import { counted } from '@/domain/counted';

import { recordedBody, recordedBriefs, recordedEntities } from '../support/fixtures';

const CUSTOMERS = ['CUST-007', 'CUST-015', 'CUST-050', 'CUST-002'];
const AS_OF = '2026-09-18';

/** A fresh copy of a recorded account. */
function recordedAccount(customer: string, date = AS_OF): AccountViewResponse {
  return recordedBody<AccountViewResponse>(
    'accounts.json',
    'GET',
    `/api/v1/accounts/${customer}?as_of=${date}&source_system=csv_demo`,
  );
}

const viewOf = (customer = 'CUST-007', date = AS_OF) => recordedAccount(customer, date).view;

/** A recorded account changed into a case the demo data does not hold. */
function changed(change: (view: AccountView) => void, customer = 'CUST-007'): AccountView {
  const view = viewOf(customer);
  change(view);
  return view;
}

const firstDeal = () => viewOf().deals.open[0] as AccountDeal;
const firstProject = () => viewOf('CUST-015').projects.projects[0] as AccountProject;
const firstDocument = () => viewOf().documents.documents[0] as AccountDocument;
const firstContract = () => viewOf().contract.contracts[0] as AccountContract;

function readContract(): ReadContract {
  const contract = firstContract();
  if (!isRead(contract)) throw new Error('the recorded contract was read');
  return contract;
}

/** The recorded contract, as the API states one whose terms it did not read. */
const unreadContract = (): AccountContract => ({
  ...firstContract(),
  terms_state: 'NOT_READ',
  effective_date: null,
  term_months: null,
  notice_days: null,
  first_renewal: null,
  next_renewal: null,
  notice_by: null,
  notice_state: null,
});

/** The recorded deal, as the API states an open deal that lacks a field. */
const unvaluedDeal = (): AccountDeal => ({
  ...firstDeal(),
  state: 'OPEN_UNVALUED',
  amount: null,
  native_weighted: null,
  base_unweighted: null,
  base_weighted: null,
});

/** The deals of CUST-050 (INR and USD), as if the rate set held no rate for USD. */
const withoutUsdRate = () =>
  changed(({ deals }) => {
    Object.assign(deals.open[1] ?? {}, { base_unweighted: null, base_weighted: null });
    deals.base_total = null;
    deals.fx.missing_currencies = ['USD'];
  }, 'CUST-050').deals;

describe('counts and stored words', () => {
  it.each([
    [0, '0 tickets'],
    [1, '1 ticket'],
    [5, '5 tickets'],
  ])('%i reads %s', (count, words) => {
    expect(counted(count, 'ticket')).toBe(words);
  });

  it('takes a plural that no rule gives', () => {
    expect(counted(1, 'person', 'people')).toBe('1 person');
    expect(counted(7, 'person', 'people')).toBe('7 people');
  });

  it('writes a stored word plainly, leaves a date alone, and says when there is none', () => {
    expect(stated('waiting_on_customer')).toBe('waiting on customer');
    expect(stated('2026-09-18')).toBe('2026-09-18');
    expect(stated(null)).toBe('None stated');
  });
});

describe('the picker’s customers', () => {
  const customer = (name: string, id: string, system = 'csv_demo') => ({
    source_system: system,
    source_id: id,
    name,
  });
  const labels = (options: readonly { label: string }[]) => options.map(({ label }) => label);

  it('lists every recorded customer once, by name', () => {
    const { items } = recordedEntities<{ items: ReturnType<typeof customer>[] }>('customers');
    const options = customerOptions(items, 'csv_demo', 'CUST-007');

    expect(options.map(({ id }) => id).sort()).toEqual(items.map((item) => item.source_id).sort());
    expect(options[0]).toEqual({ id: 'CUST-013', label: 'Aurora Foods (CUST-013)' });
    expect(options.at(-1)).toEqual({ id: 'CUST-040', label: 'Zenith Health (CUST-040)' });
    const names = labels(options);
    expect(names).toEqual([...names].sort());
    expect(names).toContain('Meridian Textiles (CUST-007)');
  });

  it('orders namesakes by id, and leaves the list it was given alone', () => {
    const list = [customer('Beta', '1'), customer('Acme', '9'), customer('Acme', '2')];
    expect(labels(customerOptions(list, 'csv_demo', null))).toEqual([
      'Acme (2)',
      'Acme (9)',
      'Beta (1)',
    ]);
    expect(list.map((item) => item.source_id)).toEqual(['1', '9', '2']);
  });

  it('leaves out another source system, even under the same id', () => {
    const list = [customer('Theirs', '1', 'other'), customer('Ours', '2')];
    expect(labels(customerOptions(list, 'csv_demo', null))).toEqual(['Ours (2)']);
    // Theirs is not the customer asked for, so its name is not used.
    expect(customerOptions(list, 'csv_demo', '1')).toEqual([
      { id: '1', label: '1' },
      { id: '2', label: 'Ours (2)' },
    ]);
  });

  it('puts an id that the list does not hold first, and adds nothing for one it does', () => {
    const list = [customer('Ours', '2')];
    expect(labels(customerOptions(list, 'csv_demo', 'gone'))).toEqual(['gone', 'Ours (2)']);
    expect(labels(customerOptions(list, 'csv_demo', '2'))).toEqual(['Ours (2)']);
    // The list may not have loaded yet.
    expect(customerOptions([], 'csv_demo', 'gone')).toEqual([{ id: 'gone', label: 'gone' }]);
    expect(customerOptions([], 'csv_demo', null)).toEqual([]);
  });
});

describe('the id that opens a brief', () => {
  it('is the one stated for the same hash', () => {
    const { view, references } = recordedAccount('CUST-007');
    const hash = view.risk.briefs[0]?.payload_hash ?? '';
    // The id the briefs' own route gives, recorded in the same run as the account.
    const own = recordedBriefs()
      .map((exchange) => exchange.body as { id: string; payload_hash: string })
      .find((brief) => brief.payload_hash === hash)?.id;
    expect(own).toBeDefined();
    expect(briefIdOf(references, hash)).toBe(own);

    // Two briefs: the hash decides, not the place in the list.
    references.briefs.unshift({ id: 'another', payload_hash: '0'.repeat(64) });
    expect(briefIdOf(references, hash)).toBe(own);
    expect(briefIdOf(references, '0'.repeat(64))).toBe('another');
  });

  it('is null when no id is stated for the hash', () => {
    expect(briefIdOf(recordedAccount('CUST-007').references, 'f'.repeat(64))).toBeNull();
  });
});

describe('who a record names', () => {
  it.each(CUSTOMERS)('every person that a record of %s names is among its people', (customer) => {
    const view = viewOf(customer);
    const named = [
      ...view.support.tickets.map((ticket) => ticket.assignee),
      ...[...view.deals.open, ...view.deals.closed].map((deal) => deal.owner),
      ...view.projects.projects.map((project) => project.lead),
    ];
    const names = peopleNames(view);
    expect(named.filter((id) => id === null || !names.has(id))).toEqual([]);
    expect(names.size).toBe(view.people.people.length);
  });

  it('is named from the account’s own people', () => {
    expect(partyOf(viewOf(), 'support_tickets', 'TKT-073', 'EMP-020')).toEqual({
      id: 'EMP-020',
      label: 'Aditya Mathur',
    });
    // An id without a name keeps its id, and no name is made up for it.
    expect(partyOf(viewOf(), 'support_tickets', 'TKT-073', 'EMP-404')).toEqual({
      id: 'EMP-404',
      label: 'Name not in Layer 1',
    });
  });

  it('tells no key from a key that names nobody, by the note on that very record', () => {
    const view = changed(({ data_quality: notes }) => {
      const note = { entity: 'deals', id: 'DEAL-001', fields: ['owner_source_id'] } as const;
      notes.push(
        { ...note, fields: [...note.fields], code: 'PERSON_KEY_UNRESOLVED', key: 'EMP-404' },
        { ...note, fields: [], id: 'DEAL-002', code: 'PERSON_KEY_MISSING', key: null },
      );
    });
    const none = { id: null, label: 'None stated' };
    expect(partyOf(view, 'deals', 'DEAL-001', null)).toEqual({
      id: 'EMP-404',
      label: 'Not in Layer 1',
    });
    // Another deal, another entity with the same id, and a note that says something else.
    expect(partyOf(view, 'deals', 'DEAL-003', null)).toEqual(none);
    expect(partyOf(view, 'projects', 'DEAL-001', null)).toEqual(none);
    expect(partyOf(view, 'deals', 'DEAL-002', null)).toEqual(none);
  });
});

describe('the busiest recent period', () => {
  it.each([
    ['CUST-007', 'Busiest recent period: 5 tickets in 9 days, from 2026-08-18 to 2026-08-27.'],
    ['CUST-050', 'Busiest recent period: 1 ticket on one day, 2026-06-22.'],
    ['CUST-015', 'No ticket was raised recently, so no period is the busiest.'],
  ])('of %s', (customer, words) => {
    expect(busiestWords(viewOf(customer).support.busiest_window)).toBe(words);
  });

  it('counts several tickets on one day, and two days one day apart', () => {
    const window = { start: '2026-08-18', end: '2026-08-31', first_ticket: '2026-08-18' };
    expect(busiestWords({ ...window, count: 3, span_days: 0, last_ticket: '2026-08-18' })).toBe(
      'Busiest recent period: 3 tickets on one day, 2026-08-18.',
    );
    expect(busiestWords({ ...window, count: 2, span_days: 1, last_ticket: '2026-08-19' })).toBe(
      'Busiest recent period: 2 tickets in 1 day, from 2026-08-18 to 2026-08-19.',
    );
  });
});

describe('the deals', () => {
  const rates =
    'INR figures use illustrative exchange rates stated for 2026-10-01. They are not market rates.';

  it('shows the API’s own base amount, in the currency of the rate set', () => {
    expect(baseAmount(firstDeal(), 'INR')).toBe('INR 455,722.40');
    expect(baseAmount(firstDeal(), 'CHF')).toBe('CHF 455,722.40');
  });

  it('says why a deal has no base amount', () => {
    const [inr, usd] = withoutUsdRate().open as [AccountDeal, AccountDeal];
    expect(baseAmount(inr, 'INR')).toBe('INR 249,000.00');
    expect(baseAmount(usd, 'INR')).toBe('No rate');
    expect(baseAmount(unvaluedDeal(), 'INR')).toBe('No value');
  });

  it('totals each original currency on its own row, and then shows the API’s base total', () => {
    expect(totalRows(viewOf('CUST-050').deals)).toEqual([
      { label: 'INR', unweighted: 'INR 249,000.00', weighted: 'INR 174,300.00' },
      { label: 'USD', unweighted: 'USD 5,548.19', weighted: 'USD 4,438.55' },
      { label: 'All, in INR', unweighted: 'INR 720,596.15', weighted: 'INR 551,576.75' },
    ]);
    expect(totalRows(viewOf('CUST-002').deals)).toEqual([]);
  });

  it('leaves out the base total when one rate is missing, and keeps the original totals', () => {
    expect(totalRows(withoutUsdRate())).toEqual([
      { label: 'INR', unweighted: 'INR 249,000.00', weighted: 'INR 174,300.00' },
      { label: 'USD', unweighted: 'USD 5,548.19', weighted: 'USD 4,438.55' },
      { label: 'All, in INR', unweighted: 'No rate', weighted: 'No rate' },
    ]);
  });

  it('puts the rate notice beside converted amounts, and the weighted one beside totals', () => {
    expect(dealNotices(viewOf().deals)).toEqual([rates, COPY.pipelineWeighted]);
    expect(dealNotices(viewOf('CUST-002').deals)).toEqual([]);
    // Without a value there is neither.
    const { deals } = viewOf();
    expect(
      dealNotices({ ...deals, open: [unvaluedDeal()], native_totals: [], base_total: null }),
    ).toEqual([]);
  });

  it('names every currency without a rate, and claims no rate where none was used', () => {
    expect(dealNotices(withoutUsdRate())).toEqual([
      rates,
      COPY.pipelineWeighted,
      'Deals in USD have no INR amount, and there is no INR total: rate set 1 holds no rate for USD. The original amounts stay.',
    ]);

    const none = changed(({ deals }) => {
      Object.assign(deals.open[0] ?? {}, { base_unweighted: null, base_weighted: null });
      deals.base_total = null;
      deals.fx.missing_currencies = ['CHF', 'USD'];
    });
    expect(dealNotices(none.deals)).toEqual([
      COPY.pipelineWeighted,
      'Deals in CHF, USD have no INR amount, and there is no INR total: rate set 1 holds no rate for CHF, USD. The original amounts stay.',
    ]);
  });

  it('counts the open deals without a value', () => {
    expect(unvaluedCount(viewOf('CUST-050').deals.open)).toBe(0);
    expect(unvaluedCount([firstDeal(), unvaluedDeal(), unvaluedDeal()])).toBe(2);
  });
});

describe('a project', () => {
  it('states its status, its end and its budget without a currency', () => {
    expect(projectStatus(firstProject())).toBe('in progress, active');
    expect(projectEnd(firstProject())).toBe('2027-02-08');
    expect(budgetWords(firstProject())).toBe('5,364,495.00, currency not recorded');
  });

  it('past its end: states the date and the state, and draws no conclusion', () => {
    const past = { ...firstProject(), end_date: '2026-05-05', end_date_passed: true };
    expect(projectEnd(past)).toBe(
      '2026-05-05. This date has passed, and the project is still active.',
    );
    expect(projectEnd({ ...past, is_active: false })).toBe('2026-05-05. This date has passed.');
  });

  it('says what its source does not state', () => {
    const bare: AccountProject = {
      ...firstProject(),
      status: null,
      is_active: false,
      end_date: null,
      end_date_passed: null,
      budget: null,
    };
    expect(projectStatus(bare)).toBe('no status stated, not active');
    expect(projectEnd(bare)).toBe('None stated');
    expect(budgetWords(bare)).toBe('None stated');
  });
});

describe('a contract', () => {
  it('is read or not read, as the API says', () => {
    expect(isRead(firstContract())).toBe(true);
    expect(isRead(unreadContract())).toBe(false);
  });

  it('states the next renewal, which can be the date of the page itself', () => {
    expect(renewalWords(readContract(), AS_OF)).toBe('2027-03-08');
    expect(renewalWords(readContract(), '2027-03-08')).toBe('2027-03-08, the date of this page');
  });

  it('says whether the last day for notice has passed, by the API’s word and not by the date', () => {
    expect(noticeWords(readContract())).toBe('2026-12-08, not passed yet');
    expect(noticeWords({ ...readContract(), notice_state: 'PASSED' })).toBe(
      '2026-12-08, already passed',
    );
  });
});

describe('roles, documents and notes', () => {
  it('opens a role’s ids as the entity whose column names the person', () => {
    const entities = new Map(
      CUSTOMERS.flatMap((customer) => viewOf(customer).people.people)
        .flatMap((person) => person.roles)
        .map((role) => [role.role, roleEntity(role)]),
    );
    expect(Object.fromEntries(entities)).toEqual({
      ACCOUNT_OWNER: 'customers',
      DEAL_OWNER: 'deals',
      TICKET_ASSIGNEE: 'support_tickets',
      PROJECT_LEAD: 'projects',
      MANAGER: 'employees',
    });
  });

  it('states a document’s type and dates, or which of them it lacks', () => {
    expect(viewOf().documents.documents.map(documentWords).at(-1)).toBe(
      'meeting notes, created 2026-08-30, updated 2026-08-30',
    );
    // The proposal was updated after its creation.
    expect(viewOf('CUST-015').documents.documents.map(documentWords)).toEqual([
      'report, created 2026-09-01, updated 2026-09-01',
      'proposal, created 2026-08-12, updated 2026-08-26',
    ]);
    expect(documentWords({ ...firstDocument(), type: null, created: null, updated: null })).toBe(
      'no type stated, no creation date, no update date',
    );
  });

  it('says whether a document names the customer by full name or by id', () => {
    const words = firstDocument().links.map((link) => [link.matched_token, linkWords(link)]);
    expect(words).toEqual([
      ['Meridian Textiles', 'by full name'],
      ['CUST-007', 'by id'],
    ]);
  });

  it('never words two kinds of event, or two notes, the same way', () => {
    for (const words of [EVENT_WORDS, NOTE_WORDS]) {
      expect(new Set(Object.values(words)).size).toBe(Object.keys(words).length);
    }
  });
});

describe('the timeline', () => {
  it('titles an event from the page’s own records', () => {
    const view = viewOf('CUST-015');
    const titles = [...view.timeline.past, ...view.timeline.ahead].map((event) => [
      event.id,
      eventTitle(view, event),
    ]);
    expect(Object.fromEntries(titles)).toEqual({
      'CUST-015': 'Unity Pharma',
      'PROJ-002': 'Unity Pharma Analytics Onboarding',
      'TKT-015': 'Bulk user import template',
      'TKT-019': 'Duplicate records after import',
      'TKT-031': 'CRM sync missing contacts',
      'TKT-040': 'Revised tax invoice requested',
      'DOC-008': 'Proposal - Unity Pharma - Integration Services',
      'DOC-004': 'Sales Pipeline Report 2026-09-01',
      'DEAL-010': 'Unity Pharma - Integration Services',
    });
  });

  it.each(['support_tickets', 'deals', 'projects', 'documents'] as const)(
    'gives an event of %s no title when the page holds no such record',
    (entity) => {
      const [event] = viewOf('CUST-015').timeline.past;
      if (event === undefined) throw new Error('the recorded timeline has a past');
      expect(eventTitle(viewOf('CUST-015'), { ...event, entity, id: 'gone' })).toBeNull();
    },
  );

  it('states what an earlier date leaves out, and nothing when it leaves out nothing', () => {
    const later = (count: number) =>
      laterWords(
        changed(({ timeline }) => {
          timeline.later_records = count;
        }),
      );
    expect(laterWords(viewOf())).toBeNull();
    expect(later(1)).toBe('1 recorded event dated after 2026-09-18 is left out.');
    expect(later(12)).toBe('12 recorded events dated after 2026-09-18 are left out.');
  });
});

describe('at a glance', () => {
  /** One section's line. */
  function line(view: AccountView, section: SectionName): string {
    const entry = view.glance.find((item) => item.section === section);
    if (entry === undefined) throw new Error(`the glance has no ${section}`);
    return glanceWords(view, entry);
  }
  const lines = (view: AccountView) => view.glance.map((entry) => glanceWords(view, entry));

  it('CUST-007: a critical customer with one brief, one deal and a contract', () => {
    expect(lines(viewOf())).toEqual([
      '1 brief: PENDING',
      '5 tickets, 4 open (3 high priority)',
      '1 open deal, USD 5,361.44',
      NONE_RECORDED,
      'Next renewal 2027-03-08; last day for notice 2026-12-08, not passed yet (worked out)',
      '7 people, account owner: Vikram Pillai',
      '3 documents name this customer',
      'Next date ahead: 2026-12-08, last day for contract notice (worked out)',
    ]);
  });

  it('CUST-050: two currencies stand side by side and are never added', () => {
    expect(lines(viewOf('CUST-050'))).toEqual([
      'No brief',
      '2 tickets, none open',
      '2 open deals, INR 249,000.00 and USD 5,548.19, 1 closed deal',
      '2 projects, 2 active',
      NONE_RECORDED,
      '8 people, account owner: Nikhil Patel',
      NONE_RECORDED,
      'Next date ahead: 2026-09-25, project start (planned)',
    ]);
  });

  it('CUST-002: says of each empty section that nothing is recorded, never a zero', () => {
    expect(lines(viewOf('CUST-002'))).toEqual([
      'No brief',
      NONE_RECORDED,
      NONE_RECORDED,
      NONE_RECORDED,
      NONE_RECORDED,
      '2 people, account owner: Vikram Pillai',
      NONE_RECORDED,
      '1 event up to this date',
    ]);
  });

  it('not assessed is said so, and is never “no brief”', () => {
    expect(line(viewOf('CUST-007', '2026-09-19'), 'risk')).toBe('Not assessed at this date');
  });

  it('several briefs state each decision', () => {
    const view = changed(({ risk }) => {
      const brief = risk.briefs[0];
      if (brief !== undefined) risk.briefs.push({ ...brief, decision_status: 'APPROVED' });
    });
    expect(line(view, 'risk')).toBe('2 briefs: PENDING, APPROVED');
  });

  it('open tickets without a high priority are said so', () => {
    const view = changed(({ support }) => {
      support.counts.open_high_priority = 0;
    });
    expect(line(view, 'support')).toBe('5 tickets, 4 open (none high priority)');
  });

  it('a deal without a value is counted beside the amounts, and no open deal is said so', () => {
    const mixed = changed(({ deals }) => {
      deals.open.push(unvaluedDeal());
    });
    expect(line(mixed, 'deals')).toBe('2 open deals, USD 5,361.44, 1 with no value');

    const closedOnly = changed(({ deals }) => {
      Object.assign(deals, { open: [], native_totals: [], base_total: null });
    }, 'CUST-015');
    expect(line(closedOnly, 'deals')).toBe('No open deal, 1 closed deal');
  });

  it('counts a project past its end only while it is active', () => {
    const past = (isActive: boolean) =>
      changed(({ projects }) => {
        Object.assign(projects.projects[0] ?? {}, { is_active: isActive, end_date_passed: true });
      }, 'CUST-015');
    expect(line(past(true), 'projects')).toBe(
      '1 project, 1 active; 1 still active after the end date',
    );
    expect(line(past(false), 'projects')).toBe('1 project, none active');
  });

  it('gives each contract its own words', () => {
    const view = changed(({ contract }) => {
      contract.contracts.push(
        { ...readContract(), next_renewal: AS_OF, notice_state: 'PASSED' },
        unreadContract(),
      );
    });
    expect(line(view, 'contract')).toBe(
      [
        'Next renewal 2027-03-08; last day for notice 2026-12-08, not passed yet (worked out)',
        'Next renewal 2026-09-18, the date of this page; last day for notice 2026-12-08, already passed (worked out)',
        'On file, but its terms were not read',
      ].join('. '),
    );
  });

  it('finds the account owner by the role, not by the place in the list', () => {
    const reversed = changed(({ people }) => {
      people.people.reverse();
    });
    expect(line(reversed, 'people')).toBe('7 people, account owner: Vikram Pillai');
  });

  it('says when no owner is stated, or when the stated one is not a record', () => {
    const withoutOwner = (key: string | null) =>
      changed(({ people, data_quality: notes }) => {
        people.people = people.people.filter((person) => person.id !== 'EMP-007');
        notes.push({
          code: key === null ? 'PERSON_KEY_MISSING' : 'PERSON_KEY_UNRESOLVED',
          entity: 'customers',
          id: 'CUST-007',
          fields: ['owner_source_id'],
          key,
        });
      });
    expect(line(withoutOwner(null), 'people')).toBe('6 people, account owner: None stated');
    expect(line(withoutOwner('EMP-404'), 'people')).toBe('6 people, account owner: Not in Layer 1');
  });

  it('counts one document, and the events when nothing is ahead', () => {
    const view = changed(({ documents, timeline }) => {
      documents.documents.splice(1);
      timeline.ahead = [];
    });
    expect(line(view, 'documents')).toBe('1 document names this customer');
    expect(line(view, 'timeline')).toBe('11 events up to this date');
  });
});
