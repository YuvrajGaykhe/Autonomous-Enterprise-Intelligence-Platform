/**
 * The account screen's gate (CONTEXT/VS03_IMPLEMENTATION_PLAN.md §2, §4, §8, §9): the ways into
 * ACCOUNT_AGENT's panel, its page in both views and on a phone, and in the office its room, its
 * working state and its welcome, against the real API over the isolated
 * `<database>_frontend_e2e`. Every expected figure is read from the API in the test and formatted
 * in the test, never by the frontend's own formatters. The values that the plan's §2 states for
 * the flagship customer are pinned as well.
 *
 * This file runs after pipeline (playwright.config.ts). A brief's decision status is on the page,
 * and Classic and life record decisions, so it is compared with what the API states now. The final
 * test assesses 2026-09-19, a date no other spec reads.
 */

import { expect, type APIRequestContext, type Locator, type Page } from '@playwright/test';

import type { AccountViewResponse } from '../../src/api/schemas/accounts';
import { COPY, fill } from '../../src/copy';

import { apiUrl, baseUrl, expectAccessible, meet, test } from './support';

test.describe.configure({ mode: 'serial' });

const AS_OF = '2026-09-18';
/** A date nothing else assesses. The last test here assesses it. */
const UNASSESSED = '2026-09-19';
/** The panel's message under Auto, before any Auto run in the session: the inbox's own. */
const AUTO_UNRESOLVED =
  'Auto takes its date from the latest support ticket when an assessment runs. Run one from the top bar, or choose a date.';
/** The page's sections, in the plan's order. */
const SECTIONS = [
  'At a glance',
  'Risk',
  'Support',
  'Deals',
  'Projects',
  'Contract',
  'People',
  'Documents',
  'Timeline',
  'What this page cannot say',
  'Technical details',
];

type View = AccountViewResponse['view'];
type Panel = Page | Locator;

/** What the API itself answers for one customer at one date. */
async function accountOf(
  request: APIRequestContext,
  customer: string,
  asOf = AS_OF,
): Promise<AccountViewResponse> {
  const response = await request.get(
    `${apiUrl()}/api/v1/accounts/${customer}?as_of=${asOf}&source_system=csv_demo`,
  );
  expect(response.status()).toBe(200);
  return (await response.json()) as AccountViewResponse;
}

/** `455722.4` is `455,722.40`. */
function grouped(amount: string): string {
  const [whole = '', fraction = ''] = amount.split('.');
  const groups: string[] = [];
  for (let end = whole.length; end > 0; end -= 3)
    groups.unshift(whole.slice(Math.max(0, end - 3), end));
  return `${groups.join(',')}.${fraction.padEnd(2, '0')}`;
}

const money = (amount: string | null, currency: string | null) =>
  `${currency ?? ''} ${grouped(amount ?? '')}`;

/** A stored word as the page writes it: `in_progress` is `in progress`. */
const words = (value: string | null) => value?.replaceAll('_', ' ') ?? 'None stated';

const section = (panel: Panel, name: string) => panel.getByRole('region', { name, exact: true });

const table = (panel: Panel, caption: string) =>
  section(panel, `${caption}, scrollable table`).getByRole('table');

/** A table's rows, each cell under its column's heading; none when there is no such table. */
async function rowsOf(panel: Panel, caption: string): Promise<Record<string, string>[]> {
  const headings = await table(panel, caption).locator('thead th').allTextContents();
  const rows = await table(panel, caption)
    .locator('tbody tr')
    .evaluateAll((all) => all.map((row) => [...row.children].map((cell) => cell.textContent)));
  return rows.map((cells) =>
    Object.fromEntries(headings.map((heading, index) => [heading, cells[index] ?? 'no cell'])),
  );
}

/** The value beside a term of a description list. */
const valueOf = (within: Locator, term: string) =>
  within
    .locator('dt')
    .filter({ hasText: new RegExp(`^${term}$`) })
    .locator('xpath=following-sibling::dd[1]');

const picker = (panel: Panel) => panel.getByRole('combobox', { name: 'Customer' });

/** The page is this customer's: its heading, its id and the picker all say so. */
async function expectCustomer(panel: Panel, customer: { id: string; name: string }) {
  const glance = section(panel, 'At a glance');
  await expect(glance.getByRole('heading', { level: 3 })).toHaveText(customer.name);
  await expect(glance.getByRole('button', { name: customer.id })).toBeVisible();
  await expect(picker(panel)).toHaveValue(customer.id);
}

const MERIDIAN = { id: 'CUST-007', name: 'Meridian Textiles' };
const UNITY = { id: 'CUST-015', name: 'Unity Pharma' };

const classicUrl = (customer: string, asOf = AS_OF) =>
  `${baseUrl()}/classic/agents/account?as_of=${asOf}&customer=${customer}`;
const officeUrl = (customer: string, asOf = AS_OF) =>
  `${baseUrl()}/?as_of=${asOf}&agent=account&customer=${customer}`;

async function openClassic(page: Page, customer: string): Promise<Locator> {
  await page.goto(classicUrl(customer));
  const main = page.getByRole('main');
  await expect(section(main, 'Technical details')).toBeVisible();
  return main;
}

/** Open the office at an address and wait for its world; the drawer is ACCOUNT_AGENT's panel. */
async function openOffice(page: Page, url = `${baseUrl()}/?as_of=${AS_OF}`): Promise<Locator> {
  await page.goto(url);
  await expect(page.getByTestId('office')).toHaveAttribute('data-world', 'ready', {
    timeout: 15_000,
  });
  return page.getByRole('dialog', { name: 'ACCOUNT_AGENT' });
}

const directoryLink = (page: Page, name: RegExp) =>
  page.getByRole('navigation', { name: 'Staff directory' }).getByRole('link', { name });

/** How far down the reader is, in the page or in a box of it such as the drawer. */
const scrolled = (page: Page) =>
  page.evaluate(() => Math.max(...[...document.querySelectorAll('*')].map((box) => box.scrollTop)));

/** Every account that the page asks the API for, from now on. */
function accountRequests(page: Page): string[] {
  const asked: string[] = [];
  page.on('request', (sent) => {
    if (sent.url().includes('/api/v1/accounts/')) asked.push(sent.url());
  });
  return asked;
}

/** No serious or critical finding, in the light scheme and in the dark one. */
async function expectAccessibleInBothSchemes(page: Page) {
  for (const colorScheme of ['dark', 'light'] as const) {
    await page.emulateMedia({ colorScheme });
    // The buttons fade to the new colours, and axe must not read them half way.
    await page.evaluate(async () => {
      const fades = document.getAnimations().filter((item) => item instanceof CSSTransition);
      await Promise.allSettled(fades.map((fade) => fade.finished));
    });
    await expectAccessible(page);
  }
}

// --- The page against the API's answer ---------------------------------------------------------

/** A name with the id under it, as one cell holds them. */
const labelled = (name: string | null, id: string | null) => `${name ?? ''}${id ?? ''}`;

const nameOf = (view: View, id: string | null) =>
  view.people.people.find((person) => person.id === id)?.name ?? 'nobody on the page';

const person = (view: View, id: string | null) => labelled(nameOf(view, id), id);

async function expectGlance(panel: Panel, view: View) {
  const glance = section(panel, 'At a glance');
  await expectCustomer(panel, view.customer);
  await expect(valueOf(glance, 'Segment')).toHaveText(words(view.customer.segment));
  await expect(valueOf(glance, 'Industry')).toHaveText(words(view.customer.industry));
  await expect(valueOf(glance, 'Status')).toHaveText(words(view.customer.status));
  await expect(valueOf(glance, 'Customer since')).toHaveText(words(view.customer.since));
  await expect(valueOf(glance, 'as_of')).toHaveText(view.scope.as_of);
  // One line for each section, in the page's order. An empty one says so here too.
  const lines = glance.locator('dl').last();
  await expect(lines.locator('dt')).toHaveText(SECTIONS.slice(1, 9));
  for (const [index, { state }] of view.glance.entries()) {
    const line = lines.locator('dd').nth(index);
    if (state === 'NONE_RECORDED') await expect(line).toHaveText('None recorded');
    else await expect(line).not.toContainText('None recorded');
  }
}

async function expectRisk(panel: Panel, { view, references }: AccountViewResponse) {
  const risk = section(panel, 'Risk');
  const { band, briefs, executive_worthy: executive, satisfied_rules: rules } = view.risk;
  await expect(valueOf(risk, 'Band')).toHaveText(`${band}${executive === true ? 'EXECUTIVE' : ''}`);
  const satisfied = valueOf(risk, 'Rules satisfied');
  if (rules.length === 0) await expect(satisfied).toHaveText('none');
  else await expect(satisfied.getByRole('listitem')).toHaveText(rules);

  // The status recorded now, and the way to the brief itself.
  await expect(risk.locator('[data-decision-status]')).toHaveText(
    briefs.map((brief) => brief.decision_status),
  );
  const links = risk.getByRole('link', { name: 'Open the brief' });
  await expect(links).toHaveCount(references.briefs.length);
  for (const [index, { id }] of references.briefs.entries()) {
    await expect(links.nth(index)).toHaveAttribute('href', new RegExp(`/briefs?/${id}\\?`));
  }
  if (briefs.length === 0) await expect(valueOf(risk, 'Brief')).toHaveText('none');
}

async function expectSupport(support: Locator, view: View) {
  const { counts, busiest_window: busiest, policy_escalation: escalated, tickets } = view.support;
  for (const [term, count] of [
    ['Tickets', counts.total],
    ['Open', counts.open],
    ['Open, high priority', counts.open_high_priority],
    ['High priority in all', counts.high_priority_total],
    ['SLA breaches', counts.sla_breaches],
    ['SLA breaches, open and high priority', counts.open_high_priority_sla_breaches],
  ] as const) {
    await expect(valueOf(support, term)).toHaveText(String(count));
  }
  if (busiest === null) await expect(support).toContainText('No ticket was raised recently');
  else {
    const period = support.getByText(/^Busiest recent period: /);
    await expect(period).toContainText(new RegExp(`: ${busiest.count} tickets? `));
    await expect(period).toContainText(busiest.first_ticket);
    await expect(period).toContainText(busiest.last_ticket);
  }
  await expect(support).toContainText(
    `The support escalation policy is ${escalated ? '' : 'not '}active for this customer.`,
  );
  expect(await rowsOf(support, 'Tickets')).toEqual(
    tickets.map((ticket) => ({
      Ticket: labelled(ticket.subject, ticket.id),
      State: ticket.state === 'OPEN' ? 'Open' : 'Resolved',
      Priority: words(ticket.priority),
      Category: words(ticket.category),
      Raised: ticket.created,
      Resolved: ticket.resolved ?? 'Not yet',
      Assignee: person(view, ticket.assignee),
    })),
  );
}

async function expectDeals(deals: Locator, view: View) {
  const { open, closed, native_totals: native, base_total: base, fx } = view.deals;
  expect(await rowsOf(deals, 'Open deals')).toEqual(
    open.map((deal) => ({
      Deal: labelled(deal.name, deal.id),
      Amount: money(deal.amount, deal.currency),
      [`Amount in ${fx.base_currency}`]: money(deal.base_unweighted, fx.base_currency),
      'Stated probability': `${deal.probability ?? 'no '}%`,
      Stage: words(deal.stage),
      'Expected close': words(deal.expected_close_date),
      Owner: person(view, deal.owner),
    })),
  );
  // One total for each original currency, never two together; then the API's own, converted.
  const totals = native.map((total) => [total.currency, total] as const);
  if (base !== null) totals.push([`All, in ${base.currency}`, base]);
  expect(await rowsOf(deals, 'Totals of the open deals')).toEqual(
    totals.map(([label, total]) => ({
      Currency: label,
      Unweighted: money(total.unweighted, total.currency),
      Weighted: money(total.weighted, total.currency),
    })),
  );
  // The notice on the rates stands with the converted amounts, and only with them.
  const rates = fill(COPY.pipelineRates, { currency: fx.base_currency, date: fx.rate_as_of_date });
  if (open.length === 0) {
    await expect(deals).toContainText('No deal is open.');
    await expect(deals).not.toContainText(rates);
  } else {
    await expect(deals).toContainText(rates);
    await expect(deals).toContainText(COPY.pipelineWeighted);
  }
  // A closed deal states when it was expected to close, never when it did.
  expect(await rowsOf(deals, 'Closed deals')).toEqual(
    closed.map((deal) => ({
      Deal: labelled(deal.name, deal.id),
      Amount: money(deal.amount, deal.currency),
      Stage: words(deal.stage),
      'Expected close': words(deal.expected_close_date),
      Owner: person(view, deal.owner),
    })),
  );
}

async function expectProjects(projects: Locator, view: View) {
  const items = projects.getByRole('listitem');
  await expect(items).toHaveCount(view.projects.projects.length);
  for (const [index, project] of view.projects.projects.entries()) {
    const item = items.nth(index);
    await expect(item.getByRole('paragraph')).toHaveText(labelled(project.name, project.id));
    await expect(valueOf(item, 'Status')).toHaveText(
      `${words(project.status)}, ${project.is_active ? 'active' : 'not active'}`,
    );
    await expect(valueOf(item, 'Planned start')).toHaveText(words(project.start_date));
    // Past its end date, a project states both facts, and no conclusion.
    const still = project.is_active ? ', and the project is still active' : '';
    await expect(valueOf(item, 'Planned end')).toHaveText(
      `${words(project.end_date)}${project.end_date_passed === true ? `. This date has passed${still}.` : ''}`,
    );
    await expect(valueOf(item, 'Budget')).toHaveText(
      `${grouped(project.budget ?? '')}, currency not recorded`,
    );
    await expect(valueOf(item, 'Lead')).toHaveText(
      `${nameOf(view, project.lead)} ${project.lead ?? ''}`,
    );
  }
}

async function expectContract(contracts: Locator, view: View) {
  const [contract, ...others] = view.contract.contracts;
  if (contract === undefined || others.length > 0) throw new Error('one contract is on file');
  await expect(contracts.getByRole('paragraph').first()).toHaveText(
    labelled(contract.title, contract.document_id),
  );
  // The words themselves, each with the way to its place in the document.
  await expect(contracts.locator('blockquote')).toHaveText(
    contract.quotes.map((quote) => `“${quote.text}”`),
  );
  for (const { start, end } of contract.quotes) {
    const name = `${contract.document_id} [${start}, ${end})`;
    await expect(contracts.getByRole('button', { name })).toBeVisible();
  }
  for (const [term, value] of [
    ['Effective date', contract.effective_date],
    ['Term', `${contract.term_months ?? 'no'} months`],
    ['Notice period', `${contract.notice_days ?? 'no'} days`],
    ['First renewal', contract.first_renewal],
    ['Next renewal', contract.next_renewal],
  ] as const) {
    await expect(valueOf(contracts, term)).toHaveText(value ?? 'no value');
  }
  await expect(valueOf(contracts, 'Last day for notice')).toHaveText(
    `${contract.notice_by ?? ''}, ${contract.notice_state === 'OPEN' ? 'not passed yet' : 'already passed'}`,
  );
  await expect(contracts).toContainText('Dates worked out from these words');
  await expect(contracts).toContainText(COPY.accountWorkedOut);
}

const ROLES = {
  ACCOUNT_OWNER: 'Account owner',
  DEAL_OWNER: 'Deal owner',
  TICKET_ASSIGNEE: 'Ticket assignee',
  PROJECT_LEAD: 'Project lead',
  MANAGER: 'Manager',
};

async function expectPeople(people: Locator, view: View) {
  expect(await rowsOf(people, 'People on this account')).toEqual(
    view.people.people.map((member) => ({
      Person: labelled(member.name, member.id),
      // Every role, with the records it is about; a manager's are people, by name.
      Roles: member.roles
        .map(({ role, of }) => {
          const about = of.map((id) => (role === 'MANAGER' ? nameOf(view, id) : id));
          return `${ROLES[role]} of${about.join('')}`;
        })
        .join(''),
      Title: words(member.title),
      Department: words(member.department),
      Status: words(member.status),
    })),
  );
}

async function expectDocuments(documents: Locator, view: View) {
  const items = documents.locator('li:has(> p)');
  await expect(items).toHaveCount(view.documents.documents.length);
  for (const [index, document] of view.documents.documents.entries()) {
    const item = items.nth(index);
    await expect(item.getByRole('paragraph')).toHaveText([
      labelled(document.title, document.id),
      `${words(document.type)}, created ${words(document.created)}, updated ${words(document.updated)}`,
    ]);
    // The exact words that link the document to the customer, and their place in it.
    await expect(item.getByRole('listitem')).toHaveText(
      document.links.map(
        ({ basis, matched_token: match, start, end }) =>
          `Names the customer ${basis === 'ID_TOKEN' ? 'by id' : 'by full name'}: “${match}”${document.id} [${start}, ${end})`,
      ),
    );
  }
}

const BASES = { RECORDED: 'recorded', PLANNED: 'planned', WORKED_OUT: 'worked out' };

async function expectTimeline(timeline: Locator, view: View) {
  const { past, ahead } = view.timeline;
  for (const [name, events] of [
    [`Up to ${view.scope.as_of}`, past],
    [`After ${view.scope.as_of}`, ahead],
  ] as const) {
    // The API's order. Each date says whether it is recorded, planned or worked out.
    await expect(timeline.getByRole('list', { name }).getByRole('listitem')).toHaveText(
      events.map(({ date, id, basis }) => new RegExp(`^${date}.*${id}${BASES[basis]}$`)),
    );
  }
  if (ahead.length === 0) {
    await expect(timeline).toContainText('No date is planned or worked out after this date.');
  }
}

/** The whole page states the API's answer, section by section, in the plan's order. */
async function expectAccount(panel: Panel, answer: AccountViewResponse) {
  const { view } = answer;
  await expect(panel.locator('section > h2')).toHaveText(SECTIONS);
  await expectGlance(panel, view);
  if (view.risk.state === 'ASSESSED') await expectRisk(panel, answer);
  for (const [title, name, expectContent] of [
    ['Support', 'support', expectSupport],
    ['Deals', 'deals', expectDeals],
    ['Projects', 'projects', expectProjects],
    ['Contract', 'contract', expectContract],
    ['People', 'people', expectPeople],
    ['Documents', 'documents', expectDocuments],
    ['Timeline', 'timeline', expectTimeline],
  ] as const) {
    const part = section(panel, title);
    if (view[name].state === 'RECORDED') await expectContent(part, view);
    // An absence is words alone: no zero, no dash, and nothing beside them.
    else await expect(part).toHaveText(new RegExp(`^${title}None recorded: [a-z ,]+\\.$`));
  }
  await expect(
    section(panel, 'What this page cannot say')
      .getByRole('list', { name: 'Limitations' })
      .getByRole('listitem'),
  ).toHaveText(answer.limitation_texts.map((limitation) => limitation.text));
  const technical = section(panel, 'Technical details');
  await expect(valueOf(technical, 'Account hash')).toHaveText(answer.account_hash);
  await expect(valueOf(technical, 'Layer 1 fingerprint')).toHaveText(view.scope.layer1_fingerprint);

  // Risk is a word. The one percentage on the page is a deal's stated probability.
  for (const title of SECTIONS.filter((name) => name !== 'Deals')) {
    await expect(section(panel, title)).not.toContainText('%');
  }
}

// -----------------------------------------------------------------------------------------------

test.describe('the ways into the page (§8)', () => {
  test('by keyboard: the staff directory, the picker, and Escape back', async ({ page }) => {
    const drawer = await openOffice(page);
    const entry = directoryLink(page, /^ACCOUNT_AGENT/);
    await entry.focus();
    await page.keyboard.press('Enter');
    await expect(page).toHaveURL(`${baseUrl()}/?as_of=${AS_OF}&agent=account`);
    await expect(drawer.getByText(COPY.accountChoose)).toBeVisible();
    await expect(picker(drawer).getByRole('option')).toHaveCount(51);

    // From the drawer's Close button, the picker is the next stop. Typing chooses in it.
    await page.keyboard.press('Tab');
    await expect(picker(drawer)).toBeFocused();
    await page.keyboard.type('Unity');
    await expectCustomer(drawer, UNITY);
    await expect(page).toHaveURL(officeUrl(UNITY.id));

    await page.keyboard.press('Escape');
    await expect(drawer).toBeHidden();
    await expect(entry).toBeFocused();
    await expect(page).toHaveURL(`${baseUrl()}/?as_of=${AS_OF}`);
  });

  test('from the agent in the office: its name tag, and a click on its body', async ({ page }) => {
    const drawer = await openOffice(page, `${baseUrl()}/?as_of=${AS_OF}&still=1`);
    const tag = page.locator('[data-agent-tag="account"]');
    await tag.click();
    await expect(drawer.getByText(COPY.accountChoose)).toBeVisible();
    await page.keyboard.press('Escape');
    await expect(drawer).toBeHidden();

    const box = await tag.boundingBox();
    if (box === null) throw new Error("ACCOUNT_AGENT's tag is not on screen");
    await page.mouse.click(box.x + box.width / 2, box.y + box.height / 2 + 30);
    await expect(drawer.getByText(COPY.accountChoose)).toBeVisible();
  });

  test("from Classic view's agent list; each choice is one step back", async ({ page }) => {
    await page.goto(`${baseUrl()}/classic?as_of=${AS_OF}`);
    await page
      .getByRole('navigation', { name: 'Classic view' })
      .getByRole('link', { name: 'ACCOUNT_AGENT' })
      .click();
    const main = page.getByRole('main');
    await expect(main.getByRole('heading', { level: 1 })).toHaveText('Account 360 ACCOUNT_AGENT');
    await expect(main.getByText(COPY.accountChoose)).toBeVisible();

    await picker(main).selectOption(`${MERIDIAN.name} (${MERIDIAN.id})`);
    await expectCustomer(main, MERIDIAN);
    await expect(page).toHaveURL(classicUrl(MERIDIAN.id));
    await picker(main).selectOption(UNITY.id);
    await expectCustomer(main, UNITY);

    await page.goBack();
    await expectCustomer(main, MERIDIAN);
    await page.goBack();
    await expect(main.getByText(COPY.accountChoose)).toBeVisible();
    await expect(section(main, 'At a glance')).toHaveCount(0);
  });

  test("the picker holds the source system's customers, by name", async ({ page, request }) => {
    const response = await request.get(`${apiUrl()}/api/v1/entities/customers?limit=500&offset=0`);
    const { items } = (await response.json()) as {
      items: { source_system: string; source_id: string; name: string }[];
    };
    const names = items
      .filter((customer) => customer.source_system === 'csv_demo')
      .map((customer) => `${customer.name} (${customer.source_id})`)
      .sort();
    expect(names).toHaveLength(50);
    await page.goto(`${baseUrl()}/classic/agents/account`);
    await expect(picker(page).getByRole('option')).toHaveText(['Choose a customer', ...names]);
  });

  for (const view of ['office', 'Classic'] as const) {
    const inOffice = view === 'office';
    const accountUrl = inOffice ? officeUrl : classicUrl;
    /** The panel that shows the agent, once the view has loaded. */
    const open = async (page: Page, query: string, path: string, dialog: string) => {
      if (!inOffice) {
        await page.goto(`${baseUrl()}/classic/${path}?as_of=${AS_OF}`);
        return page.getByRole('main');
      }
      await openOffice(page, `${baseUrl()}/?as_of=${AS_OF}&${query}`);
      return page.getByRole('dialog', { name: dialog });
    };
    const account = (page: Page) =>
      inOffice ? page.getByRole('dialog', { name: 'ACCOUNT_AGENT' }) : page.getByRole('main');

    test(`from a name in the inbox, in the ${view} view; the rest of the row opens the brief`, async ({
      page,
    }) => {
      const inbox = await open(page, 'inbox=1', 'inbox', 'CEO inbox');
      const row = inbox.getByTestId('inbox-row').first();
      const brief = row.getByRole('link', {
        name: 'Open the brief on Meridian Textiles, CUST-007',
      });
      const name = row.getByRole('link', { name: 'Open the account of Meridian Textiles' });
      await expect(row.getByRole('link')).toHaveCount(2);

      // The keyboard reaches one after the other, and each opens its own page.
      await brief.focus();
      await page.keyboard.press('Tab');
      await expect(name).toBeFocused();
      await page.keyboard.press('Enter');
      await expect(page).toHaveURL(accountUrl(MERIDIAN.id));
      await expectCustomer(account(page), MERIDIAN);

      await page.goBack();
      await name.click();
      await expect(page).toHaveURL(accountUrl(MERIDIAN.id));

      await page.goBack();
      await row.click();
      await expect(page).toHaveURL(/\/briefs?\/[0-9a-f-]{36}\?as_of=2026-09-18$/);
    });

    test(`from a name in the pipeline panel, in the ${view} view, in each of its places`, async ({
      page,
    }) => {
      const panel = await open(page, 'agent=pipeline', 'agents/pipeline', 'PIPELINE_AGENT');
      for (const row of [
        table(panel, 'Customers at WATCH or above').locator('tbody tr').first(),
        section(panel, 'Concentration')
          .getByRole('list', { name: 'By customer' })
          .getByRole('listitem')
          .first(),
        panel
          .getByRole('table', { name: /^\d+ open deals$/ })
          .locator('tbody tr')
          .first(),
      ]) {
        const link = row.getByRole('link', { name: /^Open the account of / });
        const id = /CUST-\d{3}/.exec(await row.innerText())?.[0] ?? 'no customer id';
        const name = await link.innerText();
        await link.click();
        await expect(page).toHaveURL(accountUrl(id));
        await expectCustomer(account(page), { id, name });
        await page.goBack();
      }
      // An owner has no page of this kind, so an owner's name is no link.
      const owners = section(panel, 'Concentration').getByRole('list', { name: 'By owner' });
      await expect(owners.getByRole('listitem').first()).toBeVisible();
      await expect(owners.getByRole('link')).toHaveCount(0);
    });

    test(`a name far down the pipeline panel opens the account at its top, in the ${view} view`, async ({
      page,
    }) => {
      const panel = await open(page, 'agent=pipeline', 'agents/pipeline', 'PIPELINE_AGENT');
      const link = panel
        .getByRole('table', { name: /^\d+ open deals$/ })
        .getByRole('link', { name: /^Open the account of / })
        .last();
      // The second time the account needs no loading, so no short page brings the reader up.
      for (const time of ['first', 'second']) {
        await link.scrollIntoViewIfNeeded();
        expect(await scrolled(page), `${time} time, at the link`).toBeGreaterThan(0);
        await link.click();
        const name = section(account(page), 'At a glance').getByRole('heading', { level: 3 });
        await expect(name).toBeInViewport();
        expect(await scrolled(page), `${time} time, at the account`).toBe(0);
        await page.goBack();
        // The browser keeps the page's place; the office opens the pipeline panel at its top.
        if (!inOffice) await expect(link).toBeInViewport();
      }
    });

    test(`the brief opens from the page in the ${view} view, and Back returns to it`, async ({
      page,
      request,
    }) => {
      const { references } = await accountOf(request, MERIDIAN.id);
      if (inOffice) await openOffice(page, officeUrl(MERIDIAN.id));
      else await openClassic(page, MERIDIAN.id);
      await section(account(page), 'Risk').getByRole('link', { name: 'Open the brief' }).click();
      const path = inOffice ? 'brief' : 'classic/briefs';
      await expect(page).toHaveURL(
        `${baseUrl()}/${path}/${references.briefs[0]?.id ?? 'no brief'}?as_of=${AS_OF}`,
      );
      await expect(page.getByRole('region', { name: 'Decision chain' })).toBeVisible();
      await page.goBack();
      await expect(page).toHaveURL(accountUrl(MERIDIAN.id));
      await expectCustomer(account(page), MERIDIAN);
    });
  }

  test('a change of view keeps the customer, and so does the remembered view', async ({ page }) => {
    await openClassic(page, UNITY.id);
    const views = page.getByRole('navigation', { name: 'View' });
    await views.getByRole('link', { name: 'Office' }).click();
    await expect(page).toHaveURL(officeUrl(UNITY.id));
    const drawer = page.getByRole('dialog', { name: 'ACCOUNT_AGENT' });
    await expectCustomer(drawer, UNITY);
    await page.keyboard.press('Escape');
    await views.getByRole('link', { name: 'Classic' }).click();
    await expect(page).toHaveURL(`${baseUrl()}/classic?as_of=${AS_OF}`);

    // A pasted office address then opens its Classic twin, on the same customer.
    await page.goto(officeUrl(MERIDIAN.id));
    await expect(page).toHaveURL(classicUrl(MERIDIAN.id));
    await expectCustomer(page.getByRole('main'), MERIDIAN);
  });
});

test.describe("the page equals the API's own answer (§2, §9 items 2 and 3)", () => {
  test("CUST-007: every section, and the plan's own values", async ({ page, request }) => {
    const answer = await accountOf(request, MERIDIAN.id);
    const main = await openClassic(page, MERIDIAN.id);
    await expectAccount(main, answer);

    // §2's right-hand column, as the plan states it.
    const lines = section(main, 'At a glance').locator('dl').last().locator('dd');
    const status = answer.view.risk.briefs[0]?.decision_status ?? 'no brief';
    await expect(lines).toHaveText([
      `CRITICALEXECUTIVE1 brief: ${status}`,
      '5 tickets, 4 open (3 high priority)',
      '1 open deal, USD 5,361.44',
      'None recorded',
      'Next renewal 2027-03-08; last day for notice 2026-12-08, not passed yet (worked out)',
      '7 people, account owner: Vikram Pillai',
      '3 documents name this customer',
      'Next date ahead: 2026-12-08, last day for contract notice (worked out)',
    ]);
    await expect(section(main, 'Support')).toContainText(
      'Busiest recent period: 5 tickets in 9 days, from 2026-08-18 to 2026-08-27.',
    );
    expect(await rowsOf(main, 'Open deals')).toEqual([
      {
        Deal: 'Meridian Textiles - Seat ExpansionDEAL-001',
        Amount: 'USD 5,361.44',
        'Amount in INR': 'INR 455,722.40',
        'Stated probability': '90%',
        Stage: 'negotiation',
        'Expected close': '2027-03-05',
        Owner: 'Vikram PillaiEMP-007',
      },
    ]);
    const contract = section(main, 'Contract');
    await expect(valueOf(contract, 'Effective date')).toHaveText('2023-03-08');
    await expect(valueOf(contract, 'Term')).toHaveText('36 months');
    await expect(valueOf(contract, 'Next renewal')).toHaveText('2027-03-08');
    await expect(valueOf(contract, 'Last day for notice')).toHaveText('2026-12-08, not passed yet');
    for (const id of ['DOC-005', 'DOC-006', 'DOC-009']) {
      const document = section(main, 'Documents').getByRole('button', { name: id, exact: true });
      await expect(document).toBeVisible();
    }
    // The renewal comes three days after the deal's expected close.
    const ahead = section(main, 'Timeline').getByRole('list', { name: `After ${AS_OF}` });
    await expect(ahead.getByRole('listitem')).toHaveText([
      /^2026-12-08/,
      /^2027-03-05/,
      /^2027-03-08/,
    ]);
    // Another customer's contract, by the same author, is on no other page (§9 item 7).
    await expect(main).not.toContainText('DOC-007');
  });

  test('CUST-015: a project, and deals open and closed', async ({ page, request }) => {
    await expectAccount(await openClassic(page, UNITY.id), await accountOf(request, UNITY.id));
  });

  test('CUST-050: two currencies, each with a total of its own', async ({ page, request }) => {
    const answer = await accountOf(request, 'CUST-050');
    expect(answer.view.deals.native_totals.map((total) => total.currency)).toEqual(['INR', 'USD']);
    await expectAccount(await openClassic(page, 'CUST-050'), answer);
  });

  test('CUST-002: a whole page of stated absences', async ({ page, request }) => {
    const answer = await accountOf(request, 'CUST-002');
    const absent = answer.view.glance.filter((entry) => entry.state === 'NONE_RECORDED');
    expect(absent.map((entry) => entry.section)).toEqual([
      'support',
      'deals',
      'projects',
      'contract',
      'documents',
    ]);
    const main = await openClassic(page, 'CUST-002');
    await expectAccount(main, answer);
    await expect(section(main, 'Projects')).toHaveText(
      'ProjectsNone recorded: no project for this customer.',
    );
  });

  test('CUST-006: projects past their end date and still active', async ({ page, request }) => {
    const answer = await accountOf(request, 'CUST-006');
    const late = answer.view.projects.projects.filter((project) => project.end_date_passed);
    expect(late.map((project) => project.id)).toEqual(['PROJ-005', 'PROJ-009']);
    const main = await openClassic(page, 'CUST-006');
    await expectAccount(main, answer);
    await expect(section(main, 'Projects')).toContainText(
      '2024-12-13. This date has passed, and the project is still active.',
    );
  });

  test('what the page cites opens: a record, and a quote in its document', async ({ page }) => {
    const main = await openClassic(page, MERIDIAN.id);
    await section(main, 'Deals').getByRole('button', { name: 'DEAL-001' }).click();
    const record = page.getByRole('dialog', { name: 'deals DEAL-001' });
    await expect(record).toContainText('5361.44');
    await page.keyboard.press('Escape');

    const contract = section(main, 'Contract');
    const quote = await contract.locator('blockquote').last().innerText();
    await contract
      .getByRole('button', { name: /^DOC-006 \[/ })
      .last()
      .click();
    const document = page.getByRole('dialog', { name: /^DOC-006 \[/ });
    await expect(document.locator('mark')).toHaveText(quote.replace(/^“|”$/g, ''));
  });
});

test.describe('in the office (§8)', () => {
  test('Account 360 and the War Room are open, and the Copilot Desk stays locked', async ({
    page,
  }) => {
    await openOffice(page);
    const room = (id: string) => page.locator(`[data-room="${id}"]`);
    await expect(room('account-360')).toHaveText('Account 360');
    await expect(room('war-room')).toHaveText('War Room');
    await expect(room('copilot-desk')).toContainText(fill(COPY.lockedRoom, { n: 5 }));
  });

  test('the office asks for no account; the agent works only while its panel does', async ({
    page,
    request,
  }) => {
    const asked = accountRequests(page);
    let release: () => void = () => undefined;
    const gate = new Promise<void>((done) => {
      release = done;
    });
    await page.route('**/api/v1/accounts/*', async (route) => {
      await gate;
      await route.continue();
    });
    // CSS, not roles: the open panel is modal, which hides the page behind it from the role tree.
    const entry = page.locator('nav[aria-label="Staff directory"] [data-agent="account"]');
    const drawer = await openOffice(page, `${baseUrl()}/?as_of=${AS_OF}&customer=CUST-007`);
    await page.waitForLoadState('networkidle');
    await expect(entry).toHaveText(/Idle$/);
    expect(asked).toEqual([]);

    await directoryLink(page, /^ACCOUNT_AGENT/).click();
    await expect(entry).toContainText('Working: READING ACCOUNT…');
    await expect(page.locator('[data-label="bubble:account"]')).toHaveText('READING ACCOUNT…');
    await expect(drawer.getByRole('status')).toHaveText('Loading the account…');
    await expect(section(drawer, 'At a glance')).toHaveCount(0);
    release();
    await expect(entry).toHaveText(/Idle$/);
    await expectAccount(drawer, await accountOf(request, MERIDIAN.id));
    expect(asked).toHaveLength(1);
  });

  test('the panel over the office is accessible, light and dark', async ({ page }) => {
    const drawer = await openOffice(page, officeUrl(MERIDIAN.id));
    await expectCustomer(drawer, MERIDIAN);
    await drawer.getByText('Show the API call').click();
    await expectAccessibleInBothSchemes(page);
  });
});

test.describe('the welcome (spec §9.13)', () => {
  test.use({ staffMet: false });

  const welcome = (page: Page) => page.getByRole('status', { name: 'New hire' });
  const close = (page: Page) =>
    welcome(page).getByRole('button', { name: 'Close the welcome' }).click();

  test('a new browser meets every new agent in turn, and each once', async ({ page }) => {
    await openOffice(page);
    await expect(welcome(page)).toContainText(`${COPY.newHire} PIPELINE_AGENT`);
    await close(page);
    await expect(welcome(page)).toContainText(`${COPY.newHire} ACCOUNT_AGENT`);
    await expect(page.locator('[data-bubble="welcome"]')).toHaveText(COPY.newHire);
    await expectAccessible(page);
    await close(page);
    await expect(welcome(page)).toContainText(`${COPY.newHire} FINANCE_AGENT`);
    await close(page);
    await expect(page.getByText(COPY.newHire)).toHaveCount(0);

    await openOffice(page);
    await page.waitForLoadState('networkidle');
    await expect(page.getByText(COPY.newHire)).toHaveCount(0);
  });

  test('a browser that has met every new agent but ACCOUNT_AGENT meets it alone', async ({
    page,
  }) => {
    await meet(page, ['pipeline', 'finance']);
    await openOffice(page);
    await expect(welcome(page)).toContainText(`${COPY.newHire} ACCOUNT_AGENT`);
    await close(page);
    await expect(page.getByText(COPY.newHire)).toHaveCount(0);
  });
});

test.describe('in Classic view, and on a phone (spec §10, §14 F6)', () => {
  test('the page is accessible, light and dark', async ({ page }) => {
    await openClassic(page, MERIDIAN.id);
    await page.getByText('Show the API call').click();
    await expectAccessibleInBothSchemes(page);
  });

  test.describe('at 375 pixels', () => {
    test.use({ viewport: { width: 375, height: 812 } });

    // The widest pages the demo data has, and the emptiest.
    for (const customer of [MERIDIAN.id, 'CUST-050', 'CUST-002']) {
      test(`${customer}: an office address opens the page here, with no sideways scroll`, async ({
        page,
      }) => {
        await page.goto(officeUrl(customer));
        await expect(page).toHaveURL(classicUrl(customer));
        await expect(section(page, 'Technical details')).toBeVisible();
        await page.locator('details').evaluateAll((all) => {
          for (const details of all) (details as HTMLDetailsElement).open = true;
        });
        const widths = await page.evaluate(() => ({
          scroll: document.documentElement.scrollWidth,
          client: document.documentElement.clientWidth,
        }));
        expect(widths.scroll).toBeLessThanOrEqual(widths.client);
        await expectAccessibleInBothSchemes(page);
      });
    }
  });
});

test.describe('without a normal answer (§8)', () => {
  test('no customer, or Auto without a date: words, and no account request', async ({ page }) => {
    const asked = accountRequests(page);
    const main = page.getByRole('main');
    for (const [query, message] of [
      [`as_of=${AS_OF}`, COPY.accountChoose],
      ['as_of=auto', COPY.accountChoose],
      ['as_of=auto&customer=CUST-007', AUTO_UNRESOLVED],
    ] as const) {
      await page.goto(`${baseUrl()}/classic/agents/account?${query}`);
      await expect(main.getByText(message)).toBeVisible();
      await page.waitForLoadState('networkidle');
      await expect(section(main, 'At a glance')).toHaveCount(0);
    }
    expect(asked).toEqual([]);
  });

  test('an unknown customer: the page says so, and the picker leads on', async ({ page }) => {
    await page.goto(classicUrl('CUST-999'));
    const main = page.getByRole('main');
    await expect(main.getByText(fill(COPY.accountUnknown, { id: 'CUST-999' }))).toBeVisible();
    await expect(main.getByRole('alert')).toHaveCount(0);
    await expect(picker(main)).toHaveValue('CUST-999');
    await expectAccessible(page);

    await picker(main).selectOption(UNITY.id);
    await expectCustomer(main, UNITY);
    await expect(picker(main).getByRole('option')).toHaveCount(51);
  });

  test('an account that cannot be read: the usual error, and Retry recovers', async ({ page }) => {
    await page.route('**/api/v1/accounts/*', (route) => route.abort('connectionrefused'));
    await page.goto(classicUrl(MERIDIAN.id));
    const alert = page.getByRole('main').getByRole('alert');
    await expect(alert).toContainText('NETWORK_ERROR', { timeout: 10_000 });
    await expect(section(page, 'At a glance')).toHaveCount(0);
    await page.unroute('**/api/v1/accounts/*');
    await alert.getByRole('button', { name: 'Retry' }).click();
    await expectCustomer(page.getByRole('main'), MERIDIAN);
  });

  // This test writes: it assesses 2026-09-19. Keep it last in this file.
  test('a date without an assessment says so, and a run from the panel brings the band', async ({
    page,
    request,
  }) => {
    test.setTimeout(90_000);
    const before = await accountOf(request, MERIDIAN.id, UNASSESSED);
    expect(before.view.risk.state).toBe('UNASSESSED');

    const drawer = await openOffice(page, officeUrl(MERIDIAN.id, UNASSESSED));
    const risk = section(drawer, 'Risk');
    await expect(risk.getByText(COPY.accountUnassessed)).toBeVisible();
    await expect(drawer.locator('[data-band]')).toHaveCount(0);
    await expect(risk.getByRole('link')).toHaveCount(0);
    await expect(valueOf(section(drawer, 'At a glance'), 'Risk')).toHaveText(
      'Not assessed at this date',
    );
    // Every other section is there as usual.
    await expectAccount(drawer, before);
    await expectAccessible(page);

    const posted = page.waitForResponse(
      (response) =>
        response.request().method() === 'POST' && response.url().endsWith('/risk/assessments'),
    );
    await risk.getByRole('button', { name: 'Run assessment' }).click();
    const response = await posted;
    expect(response.status()).toBe(201);
    expect(response.request().postDataJSON()).toEqual({
      as_of: UNASSESSED,
      source_system: 'csv_demo',
    });

    const after = await accountOf(request, MERIDIAN.id, UNASSESSED);
    expect(after.view.risk).toMatchObject({ state: 'ASSESSED', band: 'CRITICAL' });
    expect(after.view.risk.briefs.map((brief) => brief.decision_status)).toEqual(['PENDING']);

    // The open panel reloads by itself, at the same address.
    await expect(risk.locator('[data-band]')).toHaveText('CRITICAL', { timeout: 15_000 });
    await expect(page).toHaveURL(officeUrl(MERIDIAN.id, UNASSESSED));
    await expect(drawer.getByText(COPY.accountUnassessed)).toHaveCount(0);
    await expectAccount(drawer, after);
  });
});
