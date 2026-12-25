/**
 * ACCOUNT_AGENT's panel (VS-03 plan §2, §4, §8), from the recorded accounts: CUST-007, CUST-015,
 * CUST-050 and CUST-002 at 2026-09-18, and CUST-007 at 2026-09-19, which nothing assessed.
 *
 * Expected figures are read from the recorded answer and written by this test's own formatter; the
 * values that the plan's §2 names for CUST-007 are pinned as well. A row the demo data does not
 * hold is made by changing a copy of a recorded answer: every such test calls `serveChanged`.
 */

import { act, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import type { AccountView, AccountViewResponse } from '@/api/schemas/accounts';
import { COPY, ROLE_LINES } from '@/copy';
import { AUTO_UNRESOLVED } from '@/panels/CeoInbox';
import { useSession } from '@/state/session';

import { briefId, hang, refuse } from '../support/api';
import { recordedBody, recordedEntities } from '../support/fixtures';
import { renderRoute } from '../support/render';
import { server } from '../support/server';

const AS_OF = '2026-09-18';
const UNASSESSED = '2026-09-19';
const ACCOUNT_ROUTE = '*/api/v1/accounts/:customer';
const CUSTOMERS_ROUTE = '*/api/v1/entities/customers';
const RATES_NOTICE =
  'INR figures use illustrative exchange rates stated for 2026-10-01. They are not market rates.';

function recordedAccount(customer = 'CUST-007', date = AS_OF): AccountViewResponse {
  return recordedBody<AccountViewResponse>(
    'accounts.json',
    'GET',
    `/api/v1/accounts/${customer}?as_of=${date}&source_system=csv_demo`,
  );
}

/** Serve a recorded account with a change. */
function serveChanged(
  change: (view: AccountView, response: AccountViewResponse) => void,
  customer?: string,
) {
  const response = recordedAccount(customer);
  change(response.view, response);
  server.use(http.get(ACCOUNT_ROUTE, () => HttpResponse.json(response)));
}

/** Answer `route` with `body`, but only once the test calls the function this returns. */
function serveLater(route: string, body: () => object): () => void {
  let arrive = () => {};
  const waiting = new Promise<void>((resolve) => {
    arrive = resolve;
  });
  server.use(
    http.get(route, async () => {
      await waiting;
      return HttpResponse.json(body());
    }),
  );
  return arrive;
}

/** The first of a list that must hold something. */
function first<T>(items: readonly T[]): T {
  const [item] = items;
  if (item === undefined) throw new Error('the list is empty');
  return item;
}

interface Page {
  items: { source_system: string; source_id: string; name: string }[];
  total: number;
}
const customerPage = () => recordedEntities<Page>('customers');

const open = (query: string) => renderRoute(`/classic/agents/account?${query}`);

async function openLoaded(customer = 'CUST-007', date = AS_OF) {
  const view = open(`customer=${customer}&as_of=${date}`);
  await screen.findByRole('region', { name: 'Technical details' });
  return view;
}

/** How many accounts the page has asked for, with the usual answers. */
function countAccountRequests(): () => number {
  let asked = 0;
  server.use(
    http.get(ACCOUNT_ROUTE, () => {
      asked += 1;
      return HttpResponse.json(recordedAccount());
    }),
  );
  return () => asked;
}

const region = (name: string) => screen.getByRole('region', { name });
/** Everything the panel shows, without the page around it. */
const panel = () => region('At a glance').parentElement as HTMLElement;
const picker = () => screen.getByRole('combobox', { name: 'Customer' });
const options = () =>
  within(picker())
    .getAllByRole('option')
    .map((option) => option.textContent);

/** The terms of a part's description lists, each with its value. */
function factsOf(part: Element): string[][] {
  return [...part.querySelectorAll('dt')].map((term) => [
    term.textContent,
    term.nextElementSibling?.textContent ?? '',
  ]);
}

const itemsOf = (list: HTMLElement) =>
  within(list)
    .getAllByRole('listitem')
    .map((item) => item.textContent);

/** A table's body rows, each as its cells' text. */
function rowsOf(caption: string): string[][] {
  const table = screen.getByRole('table', { name: caption });
  return within(table)
    .getAllByRole('row')
    .slice(1)
    .map((row) => [...row.children].map((cell) => cell.textContent));
}

/** Open an evidence link, hand its dialog to `check`, and close it again. */
async function inDialog(
  part: HTMLElement,
  label: string,
  title: string,
  check: (dialog: HTMLElement) => Promise<unknown>,
) {
  await userEvent.click(first(within(part).getAllByRole('button', { name: label })));
  await check(await screen.findByRole('dialog', { name: title }));
  await userEvent.keyboard('{Escape}');
  await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
}

// --- What the page should say, written without the frontend's own words and formatters ----------

const DIGITS = new Intl.NumberFormat('en-US', {
  minimumFractionDigits: 2,
  maximumFractionDigits: 20,
});
const grouped = (amount: string | null) => DIGITS.format(amount as `${number}`);
/** `455722.4` is `INR 455,722.40`. */
const money = (amount: string | null, currency: string | null) =>
  `${currency ?? 'none'} ${grouped(amount)}`;

/** A name with its id under it, as one cell holds them. */
const withId = (name: string | null, id: string | null) => `${name ?? 'none'}${id ?? 'none'}`;

function person(view: AccountView, id: string | null): string {
  return withId(view.people.people.find((item) => item.id === id)?.name ?? null, id);
}

const ROLES = {
  ACCOUNT_OWNER: 'Account owner',
  DEAL_OWNER: 'Deal owner',
  TICKET_ASSIGNEE: 'Ticket assignee',
  PROJECT_LEAD: 'Project lead',
  MANAGER: 'Manager',
};

describe('the page of CUST-007', () => {
  it('opens with the picker, holds every section in order, and ends with the API call', async () => {
    await openLoaded();

    expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent('ACCOUNT_AGENT');
    expect(screen.getByText(ROLE_LINES.account)).toBeInTheDocument();
    expect(panel().firstElementChild).toContainElement(picker());
    expect(panel().lastElementChild).toHaveTextContent(/^Show the API call/);
    const titles = within(panel()).getAllByRole('heading', { level: 2 });
    expect(titles.map((title) => [title.textContent, title.id])).toEqual([
      ['At a glance', 'account-glance'],
      ['Risk', 'account-risk'],
      ['Support', 'account-support'],
      ['Deals', 'account-deals'],
      ['Projects', 'account-projects'],
      ['Contract', 'account-contract'],
      ['People', 'account-people'],
      ['Documents', 'account-documents'],
      ['Timeline', 'account-timeline'],
      ['What this page cannot say', 'account-limitations'],
      ['Technical details', 'account-technical'],
    ]);
  });

  it('starts with the customer and one line for each section', async () => {
    await openLoaded();

    const glance = region('At a glance');
    expect(within(glance).getByRole('heading', { level: 3 })).toHaveTextContent(
      /^Meridian Textiles$/,
    );
    expect(factsOf(glance)).toEqual([
      ['Segment', 'SMB'],
      ['Industry', 'Manufacturing'],
      ['Status', 'active'],
      ['Customer since', '2023-03-08'],
      ['as_of', AS_OF],
      ['Risk', 'CRITICALEXECUTIVE1 brief: PENDING'],
      ['Support', '5 tickets, 4 open (3 high priority)'],
      ['Deals', '1 open deal, USD 5,361.44'],
      ['Projects', 'None recorded'],
      [
        'Contract',
        'Next renewal 2027-03-08; last day for notice 2026-12-08, not passed yet (worked out)',
      ],
      ['People', '7 people, account owner: Vikram Pillai'],
      ['Documents', '3 documents name this customer'],
      ['Timeline', 'Next date ahead: 2026-12-08, last day for contract notice (worked out)'],
    ]);
  });

  it('says what the record of a customer does not state', async () => {
    serveChanged(({ customer }) => {
      Object.assign(customer, { segment: null, industry: null, status: null, since: null });
    });
    await openLoaded();

    expect(factsOf(region('At a glance')).slice(0, 4)).toEqual([
      ['Segment', 'None stated'],
      ['Industry', 'None stated'],
      ['Status', 'None stated'],
      ['Customer since', 'None stated'],
    ]);
  });
});

describe('the records behind the page', () => {
  // The dialog's title names the record; its `source_id` shows that the record was found.
  it.each([
    [
      'CUST-015',
      [
        ['At a glance', 'customers', 'CUST-015'],
        ['Support', 'support_tickets', 'TKT-019'],
        ['Deals', 'deals', 'DEAL-010'],
        ['Deals', 'deals', 'DEAL-006'],
        ['Projects', 'projects', 'PROJ-002'],
        ['People', 'employees', 'EMP-010'],
        ['People', 'customers', 'CUST-015'],
        ['People', 'deals', 'DEAL-006'],
        ['People', 'support_tickets', 'TKT-040'],
        ['People', 'projects', 'PROJ-002'],
        ['Documents', 'documents', 'DOC-008'],
        ['Timeline', 'customers', 'CUST-015'],
        ['Timeline', 'projects', 'PROJ-002'],
        ['Timeline', 'support_tickets', 'TKT-031'],
        ['Timeline', 'documents', 'DOC-004'],
        ['Timeline', 'deals', 'DEAL-010'],
      ],
    ],
    ['CUST-007', [['Contract', 'documents', 'DOC-006']]],
  ] as const)('%s: each opens from every section that names it', async (customer, links) => {
    await openLoaded(customer);

    for (const [section, entity, id] of links) {
      await inDialog(region(section), id, `${entity} ${id}`, (dialog) =>
        within(dialog).findByText(id),
      );
    }
  });
});

describe('risk', () => {
  it('shows the band as a word, the rules and the brief, and opens the brief', async () => {
    const { view, references } = recordedAccount();
    const { router } = await openLoaded();

    const risk = region('Risk');
    expect(factsOf(risk)).toEqual([
      ['Band', 'CRITICALEXECUTIVE'],
      ['Rules satisfied', view.risk.satisfied_rules.join('')],
      ['Brief', 'PENDINGOpen the briefpolicy 1'],
    ]);
    expect(risk.querySelector('[data-decision-status]')).toHaveTextContent('PENDING');
    expect(within(risk).getByText(COPY.bandLegend)).toBeInTheDocument();

    const { id } = first(references.briefs);
    expect(id).toBe(briefId());
    const link = within(risk).getByRole('link', { name: 'Open the brief' });
    expect(link).toHaveAttribute('href', `/classic/briefs/${id}?as_of=${AS_OF}`);
    await userEvent.click(link);
    expect(router.state.location.pathname).toBe(`/classic/briefs/${id}`);
    expect(useSession.getState().selectedBriefId).toBe(id);
  });

  it('opens each brief by the id stated for its own hash, and says when there is none', async () => {
    serveChanged(({ risk }, { references }) => {
      const other = 'a'.repeat(64);
      risk.briefs.unshift(
        { payload_hash: other, policy_version: 2, decision_status: 'APPROVED' },
        { payload_hash: 'b'.repeat(64), policy_version: 3, decision_status: 'REJECTED' },
      );
      references.briefs.push({
        id: '00000000-0000-4000-8000-000000000001',
        payload_hash: other,
      });
    });
    await openLoaded();

    const risk = region('Risk');
    expect(factsOf(risk)[2]).toEqual([
      'Brief',
      [
        'APPROVEDOpen the briefpolicy 2',
        'REJECTEDThis brief cannot be opened: the API stated no id for it.policy 3',
        'PENDINGOpen the briefpolicy 1',
      ].join(''),
    ]);
    expect(
      within(risk)
        .getAllByRole('link')
        .map((link) => link.getAttribute('href')),
    ).toEqual([
      `/classic/briefs/00000000-0000-4000-8000-000000000001?as_of=${AS_OF}`,
      `/classic/briefs/${briefId()}?as_of=${AS_OF}`,
    ]);
  });

  it('assessed at NONE: the word NONE, and no rule, brief or executive badge', async () => {
    await openLoaded('CUST-015');

    expect(factsOf(region('Risk'))).toEqual([
      ['Band', 'NONE'],
      ['Rules satisfied', 'none'],
      ['Brief', 'none'],
    ]);
    expect(within(region('Risk')).queryByRole('link')).toBeNull();
    expect(screen.queryByText(COPY.accountUnassessed)).toBeNull();
  });

  it('not assessed: says so with the run button, shows no band, and never says no risk', async () => {
    await openLoaded('CUST-007', UNASSESSED);

    const risk = region('Risk');
    expect(within(risk).getByText(COPY.accountUnassessed)).toBeInTheDocument();
    expect(within(risk).getByRole('button', { name: 'Run assessment' })).toBeEnabled();
    expect(document.querySelector('[data-band]')).toBeNull();
    expect(factsOf(region('At a glance'))).toContainEqual(['Risk', 'Not assessed at this date']);
    const rest = panel().textContent.replace(COPY.accountUnassessed, '');
    expect(rest).not.toMatch(/no risk/i);
    expect(rest).not.toMatch(/NONE|EXECUTIVE/);
    expect(factsOf(region('Technical details'))).toContainEqual([
      'Assessment',
      'none stored at this date',
    ]);
    // Everything that needs no assessment is there as usual.
    expect(rowsOf('Tickets')).toHaveLength(5);
    expect(rowsOf('Open deals')).toHaveLength(1);
  });
});

describe('support', () => {
  it('states the counts, the busiest period with its dates, the escalation and each ticket', async () => {
    const { view } = recordedAccount();
    await openLoaded();

    const support = region('Support');
    const { counts, tickets } = view.support;
    expect(factsOf(support)).toEqual([
      ['Tickets', String(counts.total)],
      ['Open', String(counts.open)],
      ['Open, high priority', String(counts.open_high_priority)],
      ['High priority in all', String(counts.high_priority_total)],
      ['SLA breaches', String(counts.sla_breaches)],
      ['SLA breaches, open and high priority', String(counts.open_high_priority_sla_breaches)],
    ]);
    expect(support).toHaveTextContent(
      'Busiest recent period: 5 tickets in 9 days, from 2026-08-18 to 2026-08-27.',
    );
    expect(support).toHaveTextContent('The support escalation policy is active for this customer.');
    expect(rowsOf('Tickets')).toEqual(
      tickets.map((ticket) => [
        withId(ticket.subject, ticket.id),
        ticket.state === 'OPEN' ? 'Open' : 'Resolved',
        ticket.priority,
        ticket.category,
        ticket.created,
        ticket.resolved ?? 'Not yet',
        person(view, ticket.assignee),
      ]),
    );
    expect(rowsOf('Tickets').filter((row) => row[1] === 'Open')).toHaveLength(counts.open);
  });

  it.each([
    ['CUST-015', 'No ticket was raised recently, so no period is the busiest.'],
    ['CUST-050', 'Busiest recent period: 1 ticket on one day, 2026-06-22.'],
  ])('%s: a quiet customer is not escalated', async (customer, words) => {
    await openLoaded(customer);

    expect(region('Support')).toHaveTextContent(words);
    expect(region('Support')).toHaveTextContent(
      'The support escalation policy is not active for this customer.',
    );
  });

  it('says what a ticket does not state, and names an assignee that is not a record', async () => {
    serveChanged(({ support, data_quality: notes }) => {
      const nothing = { subject: null, priority: null, category: null, assignee: null };
      Object.assign(support.tickets[0] ?? {}, nothing);
      Object.assign(support.tickets[1] ?? {}, { assignee: null });
      notes.push({
        code: 'PERSON_KEY_UNRESOLVED',
        entity: 'support_tickets',
        id: 'TKT-075',
        fields: ['assignee_source_id'],
        key: 'EMP-404',
      });
    });
    await openLoaded();

    const [bare, unresolved] = rowsOf('Tickets');
    expect(bare).toEqual([
      'No subject statedTKT-073',
      'Resolved',
      'None stated',
      'None stated',
      '2026-08-18',
      '2026-08-20',
      'None stated',
    ]);
    expect(unresolved?.at(-1)).toBe('Not in Layer 1EMP-404');
  });
});

describe('the deals', () => {
  it('shows the original amount, the INR amount and the stated probability of CUST-007', async () => {
    await openLoaded();

    const deals = region('Deals');
    expect(rowsOf('Open deals')).toEqual([
      [
        'Meridian Textiles - Seat ExpansionDEAL-001',
        'USD 5,361.44',
        'INR 455,722.40',
        '90%',
        'negotiation',
        '2027-03-05',
        'Vikram PillaiEMP-007',
      ],
    ]);
    expect(rowsOf('Totals of the open deals')).toEqual([
      ['USD', 'USD 5,361.44', 'USD 4,825.30'],
      ['All, in INR', 'INR 455,722.40', 'INR 410,150.50'],
    ]);
    // The rate notice stands with the converted amounts, in the same section.
    expect(deals).toHaveTextContent(RATES_NOTICE);
    expect(within(deals).getByText(COPY.pipelineWeighted)).toBeVisible();
    expect(screen.queryByRole('table', { name: 'Closed deals' })).toBeNull();
  });

  it('never adds two currencies: CUST-050 has a total for each, and the API’s own in INR', async () => {
    const { deals } = recordedAccount('CUST-050').view;
    await openLoaded('CUST-050');

    expect(rowsOf('Open deals').map((row) => row.slice(1, 4))).toEqual(
      deals.open.map((deal) => [
        money(deal.amount, deal.currency),
        money(deal.base_unweighted, 'INR'),
        `${deal.probability ?? 'none'}%`,
      ]),
    );
    const base = deals.base_total;
    expect(rowsOf('Totals of the open deals')).toEqual([
      ...deals.native_totals.map((total) => [
        total.currency,
        money(total.unweighted, total.currency),
        money(total.weighted, total.currency),
      ]),
      ['All, in INR', money(base?.unweighted ?? null, 'INR'), money(base?.weighted ?? null, 'INR')],
    ]);
    // 249000 INR and 5548.19 USD, added as if they were one currency.
    expect(panel()).not.toHaveTextContent('254,548.19');
  });

  it('a won deal states when it was expected to close, is in no total, and closed on no date', async () => {
    const { view } = recordedAccount('CUST-015');
    await openLoaded('CUST-015');

    const [won] = view.deals.closed;
    expect(rowsOf('Closed deals')).toEqual([
      [
        'Unity Pharma - Data MigrationDEAL-006',
        money(won?.amount ?? null, 'INR'),
        'won',
        '2026-01-23',
        'Nikhil PatelEMP-010',
      ],
    ]);
    const closed = screen.getByRole('table', { name: 'Closed deals' });
    expect(
      within(closed)
        .getAllByRole('columnheader')
        .map((column) => column.textContent),
    ).toEqual(['Deal', 'Amount', 'Stage', 'Expected close', 'Owner']);
    expect(region('Deals')).toHaveTextContent(
      'Closed deals are in no total. Their source states when each was expected to close, not when it did.',
    );
    // The totals hold the open deal alone, and the timeline has no closing.
    expect(rowsOf('Totals of the open deals').at(-1)).toEqual([
      'All, in INR',
      'INR 12,797,000.00',
      'INR 8,957,900.00',
    ]);
    expect(region('Timeline')).not.toHaveTextContent('DEAL-006');
  });

  it('one missing rate leaves the INR total out, says why, and keeps the original amounts', async () => {
    serveChanged(({ deals }) => {
      Object.assign(deals.open[1] ?? {}, { base_unweighted: null, base_weighted: null });
      deals.base_total = null;
      deals.fx.missing_currencies = ['USD'];
    }, 'CUST-050');
    await openLoaded('CUST-050');

    expect(rowsOf('Open deals').map((row) => row.slice(1, 3))).toEqual([
      ['INR 249,000.00', 'INR 249,000.00'],
      ['USD 5,548.19', 'No rate'],
    ]);
    expect(rowsOf('Totals of the open deals')).toEqual([
      ['INR', 'INR 249,000.00', 'INR 174,300.00'],
      ['USD', 'USD 5,548.19', 'USD 4,438.55'],
      ['All, in INR', 'No rate', 'No rate'],
    ]);
    const deals = region('Deals');
    expect(deals).toHaveTextContent(
      'Deals in USD have no INR amount, and there is no INR total: rate set 1 holds no rate for USD. The original amounts stay.',
    );
    // One deal still has an INR amount, so its notice stays too.
    expect(deals).toHaveTextContent(RATES_NOTICE);
  });

  it('a deal without a value says what it lacks, and that it is in no total', async () => {
    serveChanged(({ deals }) => {
      Object.assign(deals.open[0] ?? {}, {
        state: 'OPEN_UNVALUED',
        stage: null,
        amount: null,
        currency: null,
        probability: null,
        expected_close_date: null,
        owner: null,
        native_weighted: null,
        base_unweighted: null,
        base_weighted: null,
      });
      Object.assign(deals, { native_totals: [], base_total: null });
    });
    await openLoaded();

    expect(rowsOf('Open deals')).toEqual([
      [
        'Meridian Textiles - Seat ExpansionDEAL-001',
        'No amount stated',
        'No value',
        'None stated',
        'None stated',
        'None stated',
        'None stated',
      ],
    ]);
    const deals = region('Deals');
    expect(deals).toHaveTextContent(
      'Open deals with no value: 1. They are listed here and are in no total.',
    );
    // No total, no converted amount, so no notice about either.
    expect(screen.queryByRole('table', { name: 'Totals of the open deals' })).toBeNull();
    expect(deals).not.toHaveTextContent(RATES_NOTICE);
    expect(deals).not.toHaveTextContent(COPY.pipelineWeighted);
  });

  it('only closed deals: no deal is open, and nothing is totalled', async () => {
    serveChanged(({ deals }) => {
      Object.assign(deals, { open: [], native_totals: [], base_total: null });
    }, 'CUST-015');
    await openLoaded('CUST-015');

    expect(within(region('Deals')).getByText('No deal is open.')).toBeInTheDocument();
    expect(rowsOf('Closed deals')).toHaveLength(1);
    expect(screen.queryByRole('table', { name: 'Open deals' })).toBeNull();
    expect(screen.queryByRole('table', { name: 'Totals of the open deals' })).toBeNull();
  });
});

describe('the projects', () => {
  it('state their planned dates, their lead and a budget without a currency', async () => {
    const { view } = recordedAccount('CUST-050');
    await openLoaded('CUST-050');

    const projects = region('Projects');
    const cards = within(projects).getAllByRole('listitem');
    expect(cards).toHaveLength(2);
    for (const [index, project] of view.projects.projects.entries()) {
      const card = cards[index] as HTMLElement;
      expect(card).toHaveTextContent(project.name);
      expect(factsOf(card)).toEqual([
        ['Status', `${project.status?.replace('_', ' ') ?? 'none'}, active`],
        ['Planned start', project.start_date],
        ['Planned end', project.end_date],
        ['Budget', `${grouped(project.budget)}, currency not recorded`],
        [
          'Lead',
          `${view.people.people.find((item) => item.id === project.lead)?.name ?? 'none'} ${project.lead ?? 'none'}`,
        ],
      ]);
    }
    expect(projects).not.toHaveTextContent(/INR|USD/);
  });

  it('past its end and still active: both facts, and no conclusion', async () => {
    serveChanged(({ projects }) => {
      Object.assign(projects.projects[0] ?? {}, {
        end_date: '2026-05-05',
        end_date_passed: true,
      });
    }, 'CUST-015');
    await openLoaded('CUST-015');

    const projects = region('Projects');
    expect(factsOf(projects)).toContainEqual(['Status', 'in progress, active']);
    expect(factsOf(projects)).toContainEqual([
      'Planned end',
      '2026-05-05. This date has passed, and the project is still active.',
    ]);
    expect(factsOf(region('At a glance'))).toContainEqual([
      'Projects',
      '1 project, 1 active; 1 still active after the end date',
    ]);
    expect(projects).not.toHaveTextContent(/\blate\b|delay|overdue|behind/i);
  });

  it('says what a project does not state', async () => {
    serveChanged(({ projects }) => {
      Object.assign(projects.projects[0] ?? {}, {
        status: null,
        is_active: false,
        start_date: null,
        end_date: null,
        end_date_passed: null,
        budget: null,
        lead: null,
      });
    }, 'CUST-015');
    await openLoaded('CUST-015');

    expect(factsOf(region('Projects'))).toEqual([
      ['Status', 'no status stated, not active'],
      ['Planned start', 'None stated'],
      ['Planned end', 'None stated'],
      ['Budget', 'None stated'],
      ['Lead', 'None stated '],
    ]);
  });
});

describe('the contract', () => {
  it('quotes the contract word for word, and labels the dates worked out from it', async () => {
    const { quotes } = first(recordedAccount().view.contract.contracts);
    await openLoaded();

    const contract = region('Contract');
    expect([...contract.querySelectorAll('blockquote')].map((quote) => quote.textContent)).toEqual(
      quotes.map((quote) => `“${quote.text}”`),
    );
    const terms = [
      ['Effective date', '2023-03-08'],
      ['Term', '36 months'],
      ['Notice period', '90 days'],
    ];
    const workedOut = [
      ['First renewal', '2026-03-08'],
      ['Next renewal', '2027-03-08'],
      ['Last day for notice', '2026-12-08, not passed yet'],
    ];
    expect(factsOf(contract)).toEqual([...terms, ...workedOut]);
    const heading = within(contract).getByRole('heading', {
      name: 'Dates worked out from these words',
    });
    expect(heading.nextElementSibling?.querySelectorAll('dt')).toHaveLength(workedOut.length);
    expect(within(contract).getByText(COPY.accountWorkedOut)).toBeVisible();
  });

  it('opens the document at each quote, with exactly those words marked', async () => {
    const { quotes } = first(recordedAccount().view.contract.contracts);
    await openLoaded();

    for (const { text, start, end } of quotes) {
      const label = `DOC-006 [${start}, ${end})`;
      await inDialog(region('Contract'), label, label, (dialog) =>
        waitFor(() => expect(dialog.querySelector('mark')?.textContent).toBe(text)),
      );
    }
  });

  it('that was not read: says so, works out no date, and still shows its words', async () => {
    serveChanged(({ contract }) => {
      Object.assign(contract.contracts[0] ?? {}, {
        title: null,
        terms_state: 'NOT_READ',
        effective_date: null,
        term_months: null,
        notice_days: null,
        first_renewal: null,
        next_renewal: null,
        notice_by: null,
        notice_state: null,
      });
      contract.contracts[0]?.quotes.splice(1);
    });
    await openLoaded();

    const contract = region('Contract');
    expect(contract).toHaveTextContent('No title stated');
    expect(contract).toHaveTextContent(
      'The terms of this contract were not read, so no date is worked out.',
    );
    expect(contract.querySelectorAll('blockquote')).toHaveLength(1);
    expect(factsOf(contract)).toEqual([]);
    expect(within(contract).queryByText(COPY.accountWorkedOut)).toBeNull();
    expect(factsOf(region('At a glance'))).toContainEqual([
      'Contract',
      'On file, but its terms were not read',
    ]);
  });

  it('a renewal on the date of the page, after its last day for notice', async () => {
    serveChanged(({ contract }) => {
      Object.assign(contract.contracts[0] ?? {}, {
        next_renewal: AS_OF,
        notice_by: '2026-06-20',
        notice_state: 'PASSED',
      });
    });
    await openLoaded();

    expect(factsOf(region('Contract')).slice(-2)).toEqual([
      ['Next renewal', `${AS_OF}, the date of this page`],
      ['Last day for notice', '2026-06-20, already passed'],
    ]);
  });
});

describe('people and documents', () => {
  it('lists each person once, with every role and what it is about', async () => {
    const { view } = recordedAccount();
    await openLoaded();

    const name = new Map(view.people.people.map((item) => [item.id, item.name]));
    expect(rowsOf('People on this account')).toEqual(
      view.people.people.map((item) => [
        withId(item.name, item.id),
        item.roles
          .map(({ role, of }) => {
            const about = role === 'MANAGER' ? of.map((id) => name.get(id)) : of;
            return `${ROLES[role]} of${about.join('')}`;
          })
          .join(''),
        item.title,
        item.department,
        item.status,
      ]),
    );
    expect(rowsOf('People on this account')[0]?.[1]).toBe(
      'Account owner ofCUST-007Deal owner ofDEAL-001',
    );

    // A manager's role opens the person managed, under that person's name.
    await inDialog(region('People'), 'Vikram Pillai', 'employees EMP-007', (dialog) =>
      within(dialog).findByText('EMP-007'),
    );
  });

  it('lists each document with the exact words that name the customer, and opens it there', async () => {
    const { documents } = recordedAccount().view.documents;
    await openLoaded();

    const section = region('Documents');
    for (const document of documents) {
      expect(section).toHaveTextContent(document.title ?? 'none');
      const dates = `created ${document.created ?? 'none'}, updated ${document.updated ?? 'none'}`;
      expect(section).toHaveTextContent(`${document.type?.replace('_', ' ') ?? 'none'}, ${dates}`);
    }
    expect(section.textContent.match(/by full name: “Meridian Textiles”/g)).toHaveLength(3);
    expect(section.textContent.match(/by id: “CUST-007”/g)).toHaveLength(3);
    for (const { matched_token: words, start, end } of first(documents).links) {
      const label = `DOC-005 [${start}, ${end})`;
      await inDialog(section, label, label, (dialog) =>
        waitFor(() => expect(dialog.querySelector('mark')?.textContent).toBe(words)),
      );
    }
  });

  it('says what a document does not state', async () => {
    serveChanged(({ documents }) => {
      const nothing = { title: null, type: null, created: null, updated: null };
      Object.assign(documents.documents[0] ?? {}, nothing);
    });
    await openLoaded();

    expect(region('Documents')).toHaveTextContent(
      'No title statedDOC-005no type stated, no creation date, no update date',
    );
  });
});

describe('the timeline', () => {
  it('runs up to the date and then after it, and says on what each date rests', async () => {
    const { past } = recordedAccount().view.timeline;
    await openLoaded();

    const timeline = within(region('Timeline'));
    const before = itemsOf(timeline.getByRole('list', { name: `Up to ${AS_OF}` }));
    expect(before).toHaveLength(past.length);
    for (const [index, event] of past.entries()) {
      expect(before[index]).toMatch(new RegExp(`^${event.date}.+: .+${event.id}recorded$`));
    }
    expect(before[5]).toBe(
      '2026-08-20Ticket resolved: Dashboards take over 30 seconds to loadTKT-073recorded',
    );
    expect(itemsOf(timeline.getByRole('list', { name: `After ${AS_OF}` }))).toEqual([
      '2026-12-08Last day for contract notice: Master Services Agreement - Meridian TextilesDOC-006worked out',
      '2027-03-05Expected close of a deal: Meridian Textiles - Seat ExpansionDEAL-001planned',
      '2027-03-08Contract renewal: Master Services Agreement - Meridian TextilesDOC-006worked out',
    ]);
    expect(region('Timeline')).not.toHaveTextContent('left out');
  });

  it('a project that was due to start by the date is planned, not recorded', async () => {
    await openLoaded('CUST-015');

    const past = within(region('Timeline')).getByRole('list', { name: `Up to ${AS_OF}` });
    expect(itemsOf(past)[1]).toBe(
      '2026-02-16Project start: Unity Pharma Analytics OnboardingPROJ-002planned',
    );
  });

  it('says when one side of the date is empty, and what a past date leaves out', async () => {
    serveChanged(({ timeline }) => {
      Object.assign(timeline, { ahead: [], later_records: 2 });
    });
    const { unmount } = await openLoaded();
    expect(region('Timeline')).toHaveTextContent(
      'No date is planned or worked out after this date.',
    );
    expect(region('Timeline')).toHaveTextContent(
      '2 recorded events dated after 2026-09-18 are left out.',
    );
    unmount();

    serveChanged(({ timeline }) => {
      timeline.past = [];
    });
    await openLoaded();
    expect(region('Timeline')).toHaveTextContent('No event is recorded up to this date.');
  });

  it('with nothing on it still says what the date leaves out', async () => {
    serveChanged(({ timeline }) => {
      Object.assign(timeline, { state: 'NONE_RECORDED', past: [], ahead: [], later_records: 1 });
    }, 'CUST-002');
    await openLoaded('CUST-002');

    expect(region('Timeline').textContent).toBe(
      'TimelineNone recorded: no event up to this date, and no date ahead of it.' +
        '1 recorded event dated after 2026-09-18 is left out.',
    );
  });
});

describe('a customer with next to nothing on record (CUST-002)', () => {
  it('says so in each empty section, never as a zero or a dash', async () => {
    await openLoaded('CUST-002');

    const words = {
      Support: 'no support ticket for this customer up to this date.',
      Deals: 'no deal for this customer.',
      Projects: 'no project for this customer.',
      Contract: 'no contract is on file.',
      Documents: 'no document names this customer.',
    };
    for (const [title, absence] of Object.entries(words)) {
      expect(region(title).textContent).toBe(`${title}None recorded: ${absence}`);
      expect(region(title).textContent).not.toMatch(/\d|[-–—]/);
      expect(factsOf(region('At a glance'))).toContainEqual([title, 'None recorded']);
    }
    // What another source might hold is not known, so the page does not deny it.
    expect(panel()).not.toHaveTextContent(/has no contract/i);
    expect(rowsOf('People on this account')).toHaveLength(2);
    expect(
      itemsOf(within(region('Timeline')).getByRole('list', { name: `Up to ${AS_OF}` })),
    ).toEqual(['2026-02-02Customer since: Northstar TextilesCUST-002recorded']);
  });

  it('has a sentence for a customer that names no person', async () => {
    serveChanged(({ people }) => {
      Object.assign(people, { state: 'NONE_RECORDED', people: [] });
    }, 'CUST-002');
    await openLoaded('CUST-002');

    expect(region('People').textContent).toBe('PeopleNone recorded: no person for this customer.');
  });
});

describe('what the page cannot say, and the technical details', () => {
  it('shows the nine limitations word for word', async () => {
    await openLoaded();

    const section = within(region('What this page cannot say'));
    const texts = itemsOf(section.getByRole('list', { name: 'Limitations' }));
    expect(texts).toHaveLength(9);
    expect(texts).toEqual(recordedAccount().limitation_texts.map((item) => item.text));
    expect(section.getByText('The API states none for this customer.')).toBeInTheDocument();
  });

  it('words each data-quality note, with its code, its fields and the key it names', async () => {
    serveChanged(({ data_quality: notes }) => {
      notes.push(
        {
          code: 'PERSON_KEY_UNRESOLVED',
          entity: 'deals',
          id: 'DEAL-001',
          fields: ['owner_source_id'],
          key: 'EMP-404',
        },
        {
          code: 'TICKET_UNDATED',
          entity: 'support_tickets',
          id: 'TKT-073',
          fields: ['created_at'],
          key: null,
        },
      );
    });
    await openLoaded();

    const section = region('What this page cannot say');
    const notes = within(section).getByRole('list', { name: 'Data-quality notes' });
    expect(itemsOf(notes)).toEqual([
      'DEAL-001This record names a person that the source system does not hold.PERSON_KEY_UNRESOLVED, owner_source_idkey EMP-404',
      'TKT-073This ticket has no creation date, so it is not on this page.TICKET_UNDATED, created_at',
    ]);
    expect(within(section).queryByText('The API states none for this customer.')).toBeNull();
    await inDialog(notes, 'TKT-073', 'support_tickets TKT-073', (dialog) =>
      within(dialog).findByText('TKT-073'),
    );
  });

  it('shows the hash, the fingerprint, the versions and the rate set', async () => {
    const { account_hash: accountHash, references, view } = recordedAccount();
    await openLoaded();

    expect(factsOf(region('Technical details'))).toEqual([
      ['Account hash', accountHash],
      ['Layer 1 fingerprint', view.scope.layer1_fingerprint],
      ['Source system', 'csv_demo'],
      ['Assessment', references.assessment_id],
      ['Versions', 'view 1, rules 1, linker 1'],
      ['Rate set', '1, stated for 2026-10-01'],
      ['Rate source', view.deals.fx.source_note],
    ]);
  });

  it('shows the API call of both requests', async () => {
    await openLoaded();
    await screen.findByText('(2 requests)');

    expect(rowsOf('Requests behind this panel').map((row) => row[0])).toEqual([
      'GET /api/v1/accounts/CUST-007?as_of=2026-09-18&source_system=csv_demo',
      'GET /api/v1/entities/customers?limit=500&offset=0',
    ]);
  });
});

describe('the honesty rules (plan §4)', () => {
  /** Every piece of text on the page, one to a line, so that no two figures touch. */
  function linesOf(part: Node): string {
    const walker = document.createTreeWalker(part, NodeFilter.SHOW_TEXT);
    const lines: string[] = [];
    while (walker.nextNode()) lines.push(walker.currentNode.textContent ?? '');
    return lines.join('\n');
  }
  const found = (text: string, pattern: RegExp) => [...new Set(text.match(pattern) ?? [])];

  /** Every amount the answer states beside a currency, as the page writes it. */
  function statedAmounts({ deals }: AccountView): Set<string> {
    const base = deals.fx.base_currency;
    return new Set([
      ...[...deals.open, ...deals.closed].map((deal) => money(deal.amount, deal.currency)),
      ...deals.open.map((deal) => money(deal.base_unweighted, base)),
      ...[...deals.native_totals, ...(deals.base_total === null ? [] : [deals.base_total])].flatMap(
        (total) => [money(total.unweighted, total.currency), money(total.weighted, total.currency)],
      ),
    ]);
  }

  it.each(['CUST-007', 'CUST-015', 'CUST-050', 'CUST-002'])(
    '%s: every amount, date and percentage on the page is one that the API stated',
    async (customer) => {
      const response = recordedAccount(customer);
      await openLoaded(customer);

      const text = linesOf(panel());
      const { open, closed } = response.view.deals;
      const amounts = found(text, /\b[A-Z]{3} [\d,]+\.\d+/g);
      expect(amounts.length > 0).toBe(open.length + closed.length > 0);
      const allowed = statedAmounts(response.view);
      expect(amounts.filter((amount) => !allowed.has(amount))).toEqual([]);

      const answer = JSON.stringify(response);
      const dates = found(text, /\d{4}-\d{2}-\d{2}/g);
      expect(dates).toContain(AS_OF);
      expect(dates.filter((date) => !answer.includes(date))).toEqual([]);

      expect(text.match(/[\d.,]+%/g) ?? []).toEqual(
        open.map((deal) => `${deal.probability ?? 'none'}%`),
      );
    },
  );

  it.each(['CUST-007', 'CUST-050'])(
    '%s: no percentage stands in a section that shows a band',
    async (customer) => {
      await openLoaded(customer);

      const banded = screen
        .getAllByRole('region')
        .filter((section) => section.querySelector('[data-band]') !== null);
      expect(banded).toEqual([region('At a glance'), region('Risk')]);
      for (const section of banded) expect(section.textContent).not.toContain('%');
      // The one section with percentages is about deals alone.
      expect(region('Deals').textContent).toContain('%');
    },
  );

  it('converts nothing at a glance, where no rate notice stands', async () => {
    await openLoaded();

    expect(region('At a glance')).not.toHaveTextContent('INR');
    expect(region('Deals')).toHaveTextContent('INR 455,722.40');
  });

  it.each(['CUST-007', 'CUST-015', 'CUST-050', 'CUST-002'])(
    '%s: gives no advice, score or ranking',
    async (customer) => {
      await openLoaded(customer);

      // The API's own limitation says that it gives no legal advice.
      const limitations = region('What this page cannot say').textContent;
      const said = panel().textContent.replace(limitations, '');
      expect(said.replaceAll(COPY.accountWorkedOut, '')).not.toMatch(
        /advice|advise|recommend|should|score|rank|\btop\b|likely|healthy|churn/i,
      );
    },
  );
});

describe('the picker', () => {
  it('lists the source system’s customers by name, after a placeholder nobody can choose', async () => {
    const page = customerPage();
    server.use(
      http.get(CUSTOMERS_ROUTE, () =>
        HttpResponse.json({
          ...page,
          total: page.total + 1,
          items: [...page.items, { ...page.items[0], source_system: 'other', name: 'Theirs' }],
        }),
      ),
    );
    open(`as_of=${AS_OF}`);

    await screen.findByRole('option', { name: 'Meridian Textiles (CUST-007)' });
    expect(options()).toEqual([
      'Choose a customer',
      ...page.items.map(({ name, source_id: id }) => `${name} (${id})`).sort(),
    ]);
    expect(picker()).toHaveValue('');
    expect(screen.getByRole('option', { name: 'Choose a customer' })).toBeDisabled();
  });

  it('opens the chosen account at the same date, and Back returns to the one before', async () => {
    const user = userEvent.setup();
    const { router } = open(`as_of=${AS_OF}`);
    const name = (text: string) => screen.findByRole('heading', { level: 3, name: text });
    await screen.findByRole('option', { name: 'Meridian Textiles (CUST-007)' });

    await user.selectOptions(picker(), 'CUST-007');
    await name('Meridian Textiles');
    expect(router.state.location.search).toBe(`?as_of=${AS_OF}&customer=CUST-007`);
    await user.selectOptions(picker(), 'CUST-015');
    await name('Unity Pharma');
    expect(picker()).toHaveValue('CUST-015');

    await act(() => router.navigate(-1));
    await name('Meridian Textiles');
    expect(picker()).toHaveValue('CUST-007');
    await act(() => router.navigate(-1));
    expect(await screen.findByText(COPY.accountChoose)).toBeInTheDocument();
    expect(picker()).toHaveValue('');
  });

  it('shows an id that the list does not hold, says that nobody has it, and still works', async () => {
    const user = userEvent.setup();
    open(`customer=CUST-999&as_of=${AS_OF}`);

    expect(
      await screen.findByText('This source system holds no customer CUST-999.'),
    ).toBeInTheDocument();
    await screen.findByRole('option', { name: 'Meridian Textiles (CUST-007)' });
    expect(picker()).toHaveValue('CUST-999');
    expect(options().slice(0, 2)).toEqual(['Choose a customer', 'CUST-999']);
    expect(screen.queryByRole('alert')).toBeNull();
    expect(screen.queryByRole('region', { name: 'At a glance' })).toBeNull();
    expect(rowsOf('Requests behind this panel')[0]?.[1]).toBe('404');

    await user.selectOptions(picker(), 'CUST-050');
    expect(await screen.findByRole('heading', { name: 'Evergrid Motors' })).toBeInTheDocument();
    // The unknown id is gone with the choice.
    expect(options()).not.toContain('CUST-999');
  });

  it('does not hold up the account while the list loads, and then learns the name', async () => {
    const arrive = serveLater(CUSTOMERS_ROUTE, customerPage);
    await openLoaded();

    expect(screen.getByText('Loading the list of customers…')).toBeInTheDocument();
    expect(options()).toEqual(['Choose a customer', 'CUST-007']);
    expect(picker()).toHaveValue('CUST-007');

    arrive();
    await screen.findByRole('option', { name: 'Meridian Textiles (CUST-007)' });
    expect(picker()).toHaveValue('CUST-007');
    expect(options()).not.toContain('CUST-007');
    expect(screen.queryByText('Loading the list of customers…')).toBeNull();
  });

  it('a list that fails is said so, hides no account, and loads on Retry', async () => {
    server.use(
      http.get(CUSTOMERS_ROUTE, () => refuse(422, 'INVALID_REQUEST', [], 'rid-customers'), {
        once: true,
      }),
    );
    await openLoaded();

    expect(
      await screen.findByText('The list of customers could not be loaded.'),
    ).toBeInTheDocument();
    expect(screen.getByRole('alert')).toHaveTextContent('rid-customers');
    expect(options()).toEqual(['Choose a customer', 'CUST-007']);
    expect(rowsOf('Tickets')).toHaveLength(5);
    expect(rowsOf('Requests behind this panel')[1]?.[1]).toBe('422');

    await userEvent.click(screen.getByRole('button', { name: 'Retry' }));
    await screen.findByRole('option', { name: 'Meridian Textiles (CUST-007)' });
    expect(screen.queryByRole('alert')).toBeNull();
    expect(screen.queryByText('The list of customers could not be loaded.')).toBeNull();
  });

  it('before the first ingestion there is nobody to choose, and it says what to do', async () => {
    server.use(
      http.get(CUSTOMERS_ROUTE, () =>
        HttpResponse.json({ ...customerPage(), items: [], total: 0 }),
      ),
    );
    open(`as_of=${AS_OF}`);

    expect(await screen.findByText(COPY.memoryNoRecords)).toBeInTheDocument();
    expect(screen.queryByText(COPY.accountChoose)).toBeNull();
    expect(options()).toEqual(['Choose a customer']);
  });
});

describe('when there is no account to show', () => {
  it.each([`as_of=${AS_OF}`, 'as_of=auto', `customer=&as_of=${AS_OF}`])(
    'no customer chosen (%s): asks for one, and requests no account',
    async (query) => {
      const asked = countAccountRequests();
      open(query);

      expect(await screen.findByText(COPY.accountChoose)).toBeInTheDocument();
      expect(await screen.findByText('(1 request)')).toBeInTheDocument();
      expect(asked()).toBe(0);
    },
  );

  it('no customer chosen while the list loads: does not call the list empty', async () => {
    server.use(http.get(CUSTOMERS_ROUTE, hang));
    open(`as_of=${AS_OF}`);

    expect(await screen.findByText(COPY.accountChoose)).toBeInTheDocument();
    expect(screen.getByText('Loading the list of customers…')).toBeInTheDocument();
    expect(screen.queryByText(COPY.memoryNoRecords)).toBeNull();
  });

  it('Auto before a run asks for a date, and requests no account', async () => {
    const asked = countAccountRequests();
    open('customer=CUST-007&as_of=auto');

    expect(await screen.findByText(AUTO_UNRESOLVED)).toBeInTheDocument();
    expect(await screen.findByText('(1 request)')).toBeInTheDocument();
    expect(picker()).toHaveValue('CUST-007');
    expect(asked()).toBe(0);
  });

  it('Auto after a run in this session shows the date it resolved to', async () => {
    useSession.setState({
      lastRun: {
        requested: { kind: 'auto' },
        asOf: UNASSESSED,
        status: 201,
        assessmentIds: [],
        briefCount: 0,
        createdCount: 0,
      },
    });
    open('customer=CUST-007&as_of=auto');

    await screen.findByRole('region', { name: 'Technical details' });
    expect(factsOf(region('At a glance'))).toContainEqual(['as_of', UNASSESSED]);
  });

  it('shows no figure while the account loads', async () => {
    server.use(http.get(ACCOUNT_ROUTE, hang));
    open(`customer=CUST-007&as_of=${AS_OF}`);

    expect(await screen.findByText('Loading the account…')).toBeInTheDocument();
    await screen.findByRole('option', { name: 'Meridian Textiles (CUST-007)' });
    expect(screen.queryByRole('region')).toBeNull();
    expect(screen.queryByText(/INR|USD/)).toBeNull();
  });

  it('never leaves one customer’s account under another’s name', async () => {
    await openLoaded('CUST-007');
    await screen.findByRole('option', { name: 'Unity Pharma (CUST-015)' });
    const arrive = serveLater(ACCOUNT_ROUTE, () => recordedAccount('CUST-015'));
    await userEvent.selectOptions(picker(), 'CUST-015');

    expect(picker()).toHaveValue('CUST-015');
    expect(screen.getByText('Loading the account…')).toBeInTheDocument();
    expect(screen.queryByRole('region')).toBeNull();
    expect(screen.queryByRole('heading', { name: 'Meridian Textiles' })).toBeNull();

    arrive();
    expect(await screen.findByRole('heading', { name: 'Unity Pharma' })).toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: 'Meridian Textiles' })).toBeNull();
  });

  it('never leaves one date’s account under another date', async () => {
    const { router } = await openLoaded('CUST-007');
    server.use(http.get(ACCOUNT_ROUTE, hang));
    await act(() =>
      router.navigate(`/classic/agents/account?customer=CUST-007&as_of=${UNASSESSED}`),
    );

    expect(await screen.findByText('Loading the account…')).toBeInTheDocument();
    expect(screen.queryByRole('region')).toBeNull();
  });

  it('an error shows its request id and no figure, and Retry loads the account', async () => {
    server.use(
      http.get(ACCOUNT_ROUTE, () => refuse(422, 'INVALID_REQUEST', [], 'rid-account'), {
        once: true,
      }),
    );
    open(`customer=CUST-007&as_of=${AS_OF}`);

    expect(await screen.findByRole('alert')).toHaveTextContent('rid-account');
    expect(screen.queryByRole('region')).toBeNull();
    // The refused request is listed too.
    await waitFor(() => expect(rowsOf('Requests behind this panel')).toHaveLength(2));
    expect(rowsOf('Requests behind this panel')[0]?.[1]).toBe('422');

    await userEvent.click(screen.getByRole('button', { name: 'Retry' }));
    expect(await screen.findByRole('region', { name: 'At a glance' })).toBeInTheDocument();
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('only the API’s own word means an unknown customer: another 404 is an error', async () => {
    server.use(http.get(ACCOUNT_ROUTE, () => refuse(404, 'NOT_FOUND', null, 'rid-route')));
    open(`customer=CUST-007&as_of=${AS_OF}`);

    expect(await screen.findByRole('alert')).toHaveTextContent('rid-route');
    expect(screen.queryByText(/holds no customer/)).toBeNull();
  });

  it('an answer that is not complete is an error, never half an account', async () => {
    serveChanged((view) => {
      // JSON leaves out a key without a value.
      Object.assign(view, { timeline: undefined });
    });
    open(`customer=CUST-007&as_of=${AS_OF}`);

    expect(await screen.findByRole('alert')).toBeInTheDocument();
    expect(screen.queryByRole('region')).toBeNull();
    expect(screen.queryByRole('heading', { name: 'Meridian Textiles' })).toBeNull();
  });
});
