/**
 * The War Room's gate (CONTEXT/VS04_IMPLEMENTATION_PLAN.md §2, §3, §8, §9): the ways into
 * FINANCE_AGENT's panel, its situations in both views and on a phone, deciding on them, and in the
 * office its room, its working state and its welcome, against the real API over the isolated
 * `<database>_frontend_e2e`. Every expected word and figure is read from the API in the test and
 * put into words in the test, never by the frontend's own functions. The cases of the plan's §2
 * are pinned as well.
 *
 * This file runs in the last project (playwright.config.ts). It assesses nothing. A churn brief's
 * decision status is on the page, and Classic and life record decisions on 2026-09-18, so it is
 * compared with what the API states now. A decision on a situation belongs to its date, and each
 * test that writes one uses a date of its own.
 */

import { expect, type APIRequestContext, type Locator, type Page } from '@playwright/test';

import type { SituationsResponse } from '../../src/api/schemas/situations';
import { COPY, fill } from '../../src/copy';
import { FURNITURE, ROOM_LABEL_POINTS } from '../../src/domain/floorPlan';

import { apiUrl, baseUrl, expectAccessible, meet, test } from './support';

test.describe.configure({ mode: 'serial' });

/** Assessed by the global setup: one situation, all three functions. */
const AS_OF = '2026-09-18';
/** Nobody assesses the next three. May has an undecided situation beside a settled one. */
const UNDECIDED_AS_OF = '2026-05-06';
const FINANCE_SILENT_AS_OF = '2026-12-09';
const NOBODY_DISAGREES_AS_OF = '2026-01-15';
/** One date for each test that writes. No other test opens it. */
const WRITES = {
  settled: '2026-09-20',
  otherReader: '2026-09-21',
  staleHash: '2026-09-22',
  lostAfter: '2026-09-23',
  lostBefore: '2026-09-24',
  history: '2026-09-25',
  undecidedClassic: '2026-05-05',
  undecidedOffice: '2026-05-07',
};

const ACTOR = 'E2E Owner';
const PAUSE = 'PAUSE_DEAL_PUSH_UNTIL_TICKETS_RESOLVED';
const ACTIONS: Record<string, string> = {
  PAUSE_DEAL_PUSH_UNTIL_TICKETS_RESOLVED: 'Pause the deal until the tickets are resolved',
  ACCELERATE_DEAL_CLOSE: 'Close the deal faster',
  RENEW_CONTRACT_BEFORE_DEAL: 'Renew the contract before pursuing the deal',
};
const FUNCTIONS: Record<string, string> = {
  SUPPORT: 'Support',
  SALES: 'Sales',
  FINANCE: 'Finance',
};
const CONDITIONS: Record<string, string> = {
  support_band_at_least: 'Risk band at least',
  open_sla_breach_high_count_at_least: 'High-priority tickets open past their target, at least',
};

type Situation = SituationsResponse['situations'][number];
type Outcome = Situation['payload']['outcome'];
type Evidence = Outcome['evidence'][number];
type Panel = Page | Locator;

/** What the API itself answers at one date. */
async function situationsAt(request: APIRequestContext, asOf: string): Promise<SituationsResponse> {
  const response = await request.get(
    `${apiUrl()}/api/v1/situations?as_of=${asOf}&source_system=csv_demo`,
  );
  expect(response.status()).toBe(200);
  return (await response.json()) as SituationsResponse;
}

/** The one situation on a deal at a date, as the API states it now. */
async function situationOf(request: APIRequestContext, asOf: string, deal = 'DEAL-001') {
  const answer = await situationsAt(request, asOf);
  const found = answer.situations.find((item) => item.payload.object_ref === deal);
  if (found === undefined) throw new Error(`no situation on ${deal} at ${asOf}`);
  return found;
}

/** Somebody else records a decision after the latest one, through the API. */
async function decideElsewhere(
  request: APIRequestContext,
  asOf: string,
  decision: 'APPROVED' | 'REJECTED',
  note: string,
) {
  const { payload_hash: hash, decisions } = await situationOf(request, asOf);
  const response = await request.post(`${apiUrl()}/api/v1/situations/decisions`, {
    data: {
      as_of: asOf,
      source_system: 'csv_demo',
      object_ref: 'DEAL-001',
      payload_hash: hash,
      actor: 'Other Reviewer',
      decision,
      action: null,
      note,
      supersedes_id: decisions.at(-1)?.id ?? null,
    },
  });
  expect(response.status()).toBe(201);
  return (await response.json()) as { id: string };
}

/** The page's next read gets this answer. Every later one is the API's own. */
const answerOnce = (page: Page, body: SituationsResponse) =>
  page.route('**/api/v1/situations?*', (route) => route.fulfill({ json: body }), { times: 1 });

/** The API's answer at a date, but under hashes that the situations no longer have. */
const STALE_HASH = '0'.repeat(64);
async function staleAnswer(request: APIRequestContext, asOf: string) {
  const answer = await situationsAt(request, asOf);
  for (const situation of answer.situations) situation.payload_hash = STALE_HASH;
  return answer;
}

const classicUrl = (asOf: string) => `${baseUrl()}/classic/agents/finance?as_of=${asOf}`;
const officeUrl = (asOf: string) => `${baseUrl()}/?as_of=${asOf}&agent=finance`;

async function openClassic(page: Page, asOf: string): Promise<Locator> {
  await page.goto(classicUrl(asOf));
  const main = page.getByRole('main');
  await expect(section(main, 'What was looked at')).toBeVisible();
  return main;
}

/** Open the office at an address and wait for its world; the drawer is FINANCE_AGENT's panel. */
async function openOffice(page: Page, url = `${baseUrl()}/?as_of=${AS_OF}`): Promise<Locator> {
  await page.goto(url);
  await expect(page.getByTestId('office')).toHaveAttribute('data-world', 'ready', {
    timeout: 15_000,
  });
  return page.getByRole('dialog', { name: 'FINANCE_AGENT' });
}

/** Where a point of the floor plan stands on the page, from where three room signs stand. */
async function onScreen(page: Page, [x, z]: readonly [number, number]) {
  const ids = ['pipeline-room', 'war-room', 'data-dock'] as const;
  const [a, b, c] = await Promise.all(
    ids.map(async (id) => {
      const anchor = await page.locator(`[data-label="room:${id}"]`).evaluate((element) => {
        const box = element.getBoundingClientRect();
        return { x: box.x, y: box.y };
      });
      return { floor: ROOM_LABEL_POINTS[id], anchor };
    }),
  );
  // The camera is orthographic, so the floor maps to the page by one affine map.
  const [ux, uz] = [b!.floor[0] - a!.floor[0], b!.floor[1] - a!.floor[1]];
  const [vx, vz] = [c!.floor[0] - a!.floor[0], c!.floor[1] - a!.floor[1]];
  const [dx, dz] = [x - a!.floor[0], z - a!.floor[1]];
  const det = ux * vz - vx * uz;
  const u = (dx * vz - vx * dz) / det;
  const v = (ux * dz - dx * uz) / det;
  return {
    x: a!.anchor.x + u * (b!.anchor.x - a!.anchor.x) + v * (c!.anchor.x - a!.anchor.x),
    y: a!.anchor.y + u * (b!.anchor.y - a!.anchor.y) + v * (c!.anchor.y - a!.anchor.y),
  };
}

/** The long table's place on the floor plan. */
const WAR_ROOM_TABLE = (() => {
  const table = FURNITURE.find((item) => item.kind === 'longTable' && item.room === 'war-room');
  if (table === undefined) throw new Error('the War Room has no table');
  return [table.x, table.z] as const;
})();

const section = (panel: Panel, name: string) => panel.getByRole('region', { name, exact: true });

const directoryLink = (page: Page) =>
  page
    .getByRole('navigation', { name: 'Staff directory' })
    .getByRole('link', { name: /^FINANCE_AGENT/ });

const articles = (panel: Panel) => panel.getByRole('article');

const formOf = (panel: Panel, situation: Situation) =>
  panel.getByRole('form', {
    name: `Record a decision on ${situation.payload.object_name}`,
    exact: true,
  });

/** Every request for situations or a decision on one, from now on. */
function situationRequests(page: Page): { reads: number; writes: number } {
  const count = { reads: 0, writes: 0 };
  page.on('request', (sent) => {
    if (!sent.url().includes('/api/v1/situations')) return;
    if (sent.method() === 'POST') count.writes += 1;
    else count.reads += 1;
  });
  return count;
}

// --- The page against the API's answer ---------------------------------------------------------

/** A citation as one line of the page: its kind, what it opens, and its rule. */
function citationLine(evidence: Evidence): string {
  const { citation } = evidence;
  const target =
    citation.kind === 'document'
      ? `${citation.document_id} [${citation.start}, ${citation.end})`
      : `${citation.entity} ${citation.id} ${citation.field}`;
  const rule = 'rule_id' in evidence ? `rule ${evidence.rule_id}` : '';
  return `${evidence.kind}${target}${rule}`;
}

async function expectPositions(article: Locator, situation: Situation) {
  const { positions, outcome } = situation.payload;
  const items = article.getByRole('list', { name: 'Positions' }).locator(':scope > li');
  await expect(items).toHaveCount(positions.length);
  for (const [index, position] of positions.entries()) {
    const item = items.nth(index);
    const standing =
      outcome.recommended_action === null
        ? 'Undecided'
        : position.proposed_action === outcome.recommended_action
          ? 'Prevailed'
          : 'Overruled';
    await expect(item.locator(':scope > p').nth(0)).toHaveText(
      `${FUNCTIONS[position.function] ?? ''}${standing}`,
    );
    await expect(item.locator(':scope > p').nth(1)).toHaveText(
      ACTIONS[position.proposed_action] ?? 'no words',
    );
    await expect(item.locator(':scope > p').nth(2)).toHaveText(position.rationale);
    // Every citation is there, folded away or not.
    await expect(item.locator('li')).toHaveText(position.evidence.map(citationLine));
  }
}

async function expectOutcome(article: Locator, situation: Situation) {
  const { outcome } = situation.payload;
  if (outcome.recommended_action === null) {
    await expect(article).toContainText(COPY.situationUndecided);
    for (const why of outcome.why) await expect(article).toContainText(why);
    // Undecided never looks like a recommendation.
    await expect(article).not.toContainText('recommends');
    await expect(article).not.toContainText('Prevailed');
  } else {
    await expect(article).toContainText(
      `Rule ${outcome.rule ?? ''} recommends: ${ACTIONS[outcome.recommended_action] ?? ''}.`,
    );
    await expect(article).not.toContainText(COPY.situationUndecided);
    await expect(article).toContainText(outcome.rationale ?? 'no rationale');
    await expect(article.locator('div:has(> p:text-is("Documents the rule cites")) li')).toHaveText(
      outcome.evidence.map(citationLine),
    );
  }
  if (outcome.rule === null) {
    await expect(article).toContainText('No rule names these positions together.');
  } else if (outcome.conditions.length === 0) {
    await expect(article).toContainText('The rule states no condition.');
  } else {
    await expect(article.getByRole('list', { name: 'Conditions' }).locator('li')).toHaveText(
      outcome.conditions.map(
        ({ name, required, found, holds }) =>
          `${CONDITIONS[name] ?? name} ${required}. Found: ${found}. ${holds ? 'Holds.' : 'Does not hold.'}`,
      ),
    );
  }
}

async function expectChurn(article: Locator, { churn }: Situation) {
  const list = article.getByRole('list', { name: 'Churn briefs' });
  const links = article.getByRole('link', { name: 'Open the churn brief' });
  await expect(links).toHaveCount(churn.briefs.length);
  if (churn.assessment_id === null) {
    await expect(article).toContainText(COPY.situationUnassessed);
  } else if (churn.briefs.length === 0) {
    await expect(article).toContainText(COPY.situationNoBrief);
  } else {
    await expect(list.locator('li')).toHaveText(
      churn.briefs.map(
        (brief) =>
          `${brief.decision_status}Open the churn briefpolicy ${brief.policy_version}, hash ${brief.payload_hash.slice(0, 12)}`,
      ),
    );
    for (const [index, { id }] of churn.briefs.entries()) {
      await expect(links.nth(index)).toHaveAttribute('href', new RegExp(`/briefs?/${id}\\?`));
    }
  }
}

async function expectHistory(article: Locator, { decisions }: Situation) {
  const entries = article
    .getByRole('list', { name: 'Decision chain, first to head' })
    .locator(':scope > li');
  await expect(entries).toHaveCount(decisions.length);
  if (decisions.length === 0) {
    await expect(article).toContainText('No decisions recorded for this situation yet.');
  }
  for (const [index, decision] of decisions.entries()) {
    const entry = entries.nth(index);
    const approved =
      decision.approved_action === null
        ? 'Approved: nothing.'
        : `Approved: ${ACTIONS[decision.approved_action] ?? ''}.`;
    await expect(entry.locator(':scope > p').nth(0)).toContainText(
      `${decision.decision}by ${decision.actor}`,
    );
    await expect(entry.locator(':scope > p').nth(1)).toHaveText(approved);
    await expect(entry.locator(':scope > p').nth(2)).toHaveText(decision.note ?? 'No note.');
    await expect(entry.locator('time')).toHaveAttribute('datetime', decision.decided_at);
    await expect(entry).toContainText(`hash ${decision.payload_hash.slice(0, 12)}`);
  }
}

async function expectSituation(article: Locator, situation: Situation) {
  const { payload } = situation;
  const { customer, outcome } = payload;
  await expect(article.getByRole('heading', { level: 2 })).toHaveText(payload.object_name);
  await expect(article.getByRole('button', { name: payload.object_ref }).first()).toBeVisible();
  await expect(
    article.getByRole('link', { name: `Open the account of ${customer.name}` }),
  ).toBeVisible();
  await expect(article.getByRole('button', { name: customer.id }).first()).toBeVisible();
  await expect(article.locator('[data-band]')).toHaveText(payload.risk_band);
  await expect(article.locator('[data-decision-status]').first()).toHaveText(
    situation.decision_status,
  );
  await expectOutcome(article, situation);
  await expectPositions(article, situation);
  await expectChurn(article, situation);
  await expectHistory(article, situation);

  const form = formOf(article, situation);
  if (outcome.recommended_action === null) {
    // One choice for each proposed action, in the API's order.
    await expect(
      form.getByRole('group', { name: 'The position to approve' }).locator('label'),
    ).toHaveText(
      payload.positions.map(
        (position) =>
          `${FUNCTIONS[position.function] ?? ''}: ${ACTIONS[position.proposed_action] ?? ''}`,
      ),
    );
  } else {
    await expect(form).toContainText(
      `To approve is to approve the recommendation: ${ACTIONS[outcome.recommended_action] ?? ''}.`,
    );
    await expect(form.getByRole('group', { name: 'The position to approve' })).toHaveCount(0);
  }
  await expect(form).toContainText(COPY.decisionDisclaimer);
  await expect(article).toContainText(situation.payload_hash);
  await expect(article).toContainText(payload.scope.layer1_fingerprint);
}

/** The whole page states the API's answer: each situation, in its order, then what it covers. */
async function expectWarRoom(panel: Panel, answer: SituationsResponse) {
  const { situations, looked_at: looked, scope } = answer;
  await expect(section(panel, 'What was looked at')).toBeVisible();
  await expect(articles(panel).getByRole('heading', { level: 2 })).toHaveText(
    situations.map((situation) => situation.payload.object_name),
  );
  for (const [index, situation] of situations.entries()) {
    await expectSituation(articles(panel).nth(index), situation);
  }
  await expect(panel.getByText(fill(COPY.situationNone, { date: scope.as_of }))).toHaveCount(
    situations.length === 0 ? 1 : 0,
  );
  const functions = looked.positions.map(
    (item) => `${FUNCTIONS[item.function] ?? ''} has a position on ${item.open_deals}.`,
  );
  await expect(section(panel, 'What was looked at').locator('p')).toHaveText(
    [`Looked at ${looked.open_deals} open deals.`, ...functions].join(' '),
  );
  await expect(
    section(panel, 'What this view cannot say')
      .getByRole('list', { name: 'Limitations' })
      .getByRole('listitem'),
  ).toHaveText(answer.limitation_texts.map((limitation) => limitation.text));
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

// --- Deciding ----------------------------------------------------------------------------------

async function fillForm(form: Locator, choice: 'Approve' | 'Reject', note: string) {
  await form.locator('label', { hasText: new RegExp(`^${choice}$`) }).click();
  await form.getByLabel(/^Note/).fill(note);
  await form.getByLabel('Your name').fill(ACTOR);
}

const record = (form: Locator) => form.getByRole('button', { name: 'Record decision' }).click();

const posted = (page: Page) =>
  page.waitForResponse(
    (response) =>
      response.request().method() === 'POST' && response.url().endsWith('/situations/decisions'),
  );

// -----------------------------------------------------------------------------------------------

test.describe('the ways into the page (§8, §9 item 9)', () => {
  test('by keyboard: the staff directory, and Escape back', async ({ page }) => {
    const drawer = await openOffice(page);
    const entry = directoryLink(page);
    await entry.focus();
    await page.keyboard.press('Enter');
    await expect(page).toHaveURL(officeUrl(AS_OF));
    await expect(drawer.getByRole('article')).toHaveCount(1);
    await page.keyboard.press('Escape');
    await expect(drawer).toBeHidden();
    await expect(entry).toBeFocused();
    await expect(page).toHaveURL(`${baseUrl()}/?as_of=${AS_OF}`);
  });

  test('from the agent in the office: its name tag, and a click on its body', async ({ page }) => {
    const drawer = await openOffice(page, `${baseUrl()}/?as_of=${AS_OF}&still=1`);
    const tag = page.locator('[data-agent-tag="finance"]');
    const box = await tag.boundingBox();
    if (box === null) throw new Error("FINANCE_AGENT's tag is not on screen");
    // Just below the tag: further down, another idle agent's tag covers the Break Area.
    await page.mouse.click(box.x + box.width / 2, box.y + box.height / 2 + 20);
    await expect(drawer.getByRole('article')).toHaveCount(1);
    await page.keyboard.press('Escape');
    await expect(drawer).toBeHidden();

    await tag.click();
    await expect(drawer.getByRole('article')).toHaveCount(1);
  });

  test('by its name: a click on the sign over the room, or on its table', async ({ page }) => {
    const drawer = await openOffice(page, `${baseUrl()}/?as_of=${AS_OF}&still=1`);

    await page.locator('button[data-room="war-room"]').click();
    await expect(page).toHaveURL(`${baseUrl()}/?as_of=${AS_OF}&still=1&agent=finance`);
    await expect(drawer.getByRole('article')).toHaveCount(1);
    await page.keyboard.press('Escape');
    await expect(drawer).toBeHidden();

    const table = await onScreen(page, WAR_ROOM_TABLE);
    await page.mouse.click(table.x, table.y);
    await expect(drawer.getByRole('article')).toHaveCount(1);
  });

  test('not by a drag of the view that starts on the sign', async ({ page }) => {
    const drawer = await openOffice(page, `${baseUrl()}/?as_of=${AS_OF}&still=1`);
    const sign = page.locator('button[data-room="war-room"]');
    const from = await sign.boundingBox();
    if (from === null) throw new Error("the War Room's sign is not on screen");
    const [x, y] = [from.x + from.width / 2, from.y + from.height / 2];

    await page.mouse.move(x, y);
    await page.mouse.down();
    await page.mouse.move(x - 120, y - 60, { steps: 8 });
    await page.mouse.up();
    // The view moved with the pointer, and the sign with the view.
    await expect.poll(async () => (await sign.boundingBox())?.x).toBeLessThan(from.x - 60);
    await expect(page).toHaveURL(`${baseUrl()}/?as_of=${AS_OF}&still=1`);
    await expect(drawer).toBeHidden();

    // A click still opens the room, and closing it leaves the focus outside the hidden labels.
    await sign.click();
    await expect(drawer.getByRole('article')).toHaveCount(1);
    await page.keyboard.press('Escape');
    await expect(drawer).toBeHidden();
    await expect(page.locator('[aria-hidden="true"] :focus')).toHaveCount(0);
  });

  test("from Classic view's agent list", async ({ page, request }) => {
    await page.goto(`${baseUrl()}/classic?as_of=${AS_OF}`);
    await page
      .getByRole('navigation', { name: 'Classic view' })
      .getByRole('link', { name: 'FINANCE_AGENT' })
      .click();
    await expect(page).toHaveURL(classicUrl(AS_OF));
    const main = page.getByRole('main');
    await expect(main.getByRole('heading', { level: 1 })).toHaveText('War Room FINANCE_AGENT');
    await expectWarRoom(main, await situationsAt(request, AS_OF));
  });

  test('a link opens either view at its date, and a change of view keeps it', async ({ page }) => {
    const drawer = await openOffice(page, officeUrl(UNDECIDED_AS_OF));
    await expect(drawer.getByRole('article')).toHaveCount(2);
    // The open panel is modal; with it closed, the top bar's switch keeps the date.
    await page.keyboard.press('Escape');
    const views = page.getByRole('navigation', { name: 'View' });
    await views.getByRole('link', { name: 'Classic' }).click();
    await expect(page).toHaveURL(`${baseUrl()}/classic?as_of=${UNDECIDED_AS_OF}`);
    await page
      .getByRole('navigation', { name: 'Classic view' })
      .getByRole('link', { name: 'FINANCE_AGENT' })
      .click();
    const main = page.getByRole('main');
    await expect(articles(main)).toHaveCount(2);

    await views.getByRole('link', { name: 'Office' }).click();
    await expect(page).toHaveURL(officeUrl(UNDECIDED_AS_OF));
    await expect(drawer.getByRole('article')).toHaveCount(2);

    await page.goto(classicUrl(FINANCE_SILENT_AS_OF));
    await expect(articles(main)).toHaveCount(1);
    await views.getByRole('link', { name: 'Office' }).click();
    await expect(page).toHaveURL(officeUrl(FINANCE_SILENT_AS_OF));
    await expect(drawer.getByRole('article')).toHaveCount(1);
  });
});

test.describe("the page equals the API's own answer (§2, §3, §9 items 1 to 3)", () => {
  /** What the plan's §2 table says of each date. */
  const CASES = [
    {
      asOf: AS_OF,
      name: 'all three functions, settled',
      states: [['DEAL-001', 'DECIDED', 'SIT-002', 3]],
    },
    {
      asOf: UNDECIDED_AS_OF,
      name: 'an undecided one, shown first',
      states: [
        ['DEAL-002', 'UNDECIDED', 'CONF-001', 2],
        ['DEAL-001', 'DECIDED', 'SIT-001', 2],
      ],
    },
    {
      asOf: FINANCE_SILENT_AS_OF,
      name: 'Finance silent',
      states: [['DEAL-001', 'DECIDED', 'CONF-001', 2]],
    },
    { asOf: NOBODY_DISAGREES_AS_OF, name: 'nobody disagrees', states: [] },
  ] as const;

  for (const { asOf, name, states } of CASES) {
    test(`${asOf}: ${name}`, async ({ page, request }) => {
      test.setTimeout(60_000);
      const answer = await situationsAt(request, asOf);
      expect(
        answer.situations.map(({ payload }) => [
          payload.object_ref,
          payload.outcome.state,
          payload.outcome.rule,
          payload.positions.length,
        ]),
      ).toEqual(states);
      await expectWarRoom(await openClassic(page, asOf), answer);
      await expectWarRoom(await openOffice(page, officeUrl(asOf)), answer);
    });
  }

  test('the churn brief is beside the situation, with its status, and its link leads there', async ({
    page,
    request,
  }) => {
    const { churn } = await situationOf(request, AS_OF);
    const [brief] = churn.briefs;
    if (brief === undefined) throw new Error('CUST-007 has a churn brief at this date');
    const main = await openClassic(page, AS_OF);
    const listed = main.getByRole('list', { name: 'Churn briefs' });
    await expect(listed.locator('[data-decision-status]')).toHaveText(brief.decision_status);
    await listed.getByRole('link', { name: 'Open the churn brief' }).click();
    await expect(page).toHaveURL(`${baseUrl()}/classic/briefs/${brief.id}?as_of=${AS_OF}`);
    // The brief's own heading first: the page that was left may still be on the screen.
    const opened = page.getByRole('main');
    await expect(opened.getByRole('heading', { level: 1 })).toContainText('Meridian Textiles');
    await expect(opened.locator('[data-decision-status]')).toHaveText(brief.decision_status);

    const drawer = await openOffice(page, officeUrl(AS_OF));
    await drawer.getByRole('link', { name: 'Open the churn brief' }).click();
    await expect(page).toHaveURL(`${baseUrl()}/brief/${brief.id}?as_of=${AS_OF}`);
  });

  test('at a date nobody has assessed, the page says so and states no brief', async ({
    page,
    request,
  }) => {
    const answer = await situationsAt(request, FINANCE_SILENT_AS_OF);
    expect(answer.situations.map((item) => item.churn)).toEqual([
      { assessment_id: null, briefs: [] },
    ]);
    const main = await openClassic(page, FINANCE_SILENT_AS_OF);
    await expect(main.getByText(COPY.situationUnassessed)).toBeVisible();
    await expect(main.getByRole('link', { name: 'Open the churn brief' })).toHaveCount(0);
  });
});

test.describe('deciding (§8, §9 items 7 and 9)', () => {
  test('approve the recommendation, then a rejection supersedes it, in both views', async ({
    page,
    request,
  }) => {
    test.setTimeout(60_000);
    const asOf = WRITES.settled;
    const shown = await situationOf(request, asOf);
    expect(shown.decisions).toEqual([]);
    const main = await openClassic(page, asOf);
    const form = formOf(main, shown);

    await fillForm(form, 'Approve', 'The tickets come first.');
    let answered = posted(page);
    await record(form);
    let response = await answered;
    expect(response.status()).toBe(201);
    expect(response.request().postDataJSON()).toMatchObject({
      as_of: asOf,
      object_ref: 'DEAL-001',
      payload_hash: shown.payload_hash,
      actor: ACTOR,
      decision: 'APPROVED',
      note: 'The tickets come first.',
      supersedes_id: null,
    });
    await expect(form).toContainText(
      `Recorded: APPROVED by ${ACTOR}. Approved: ${ACTIONS[PAUSE]}.`,
    );
    const approved = await situationOf(request, asOf);
    expect(approved.decision_status).toBe('APPROVED');
    expect(approved.decisions.map((item) => item.approved_action)).toEqual([PAUSE]);
    await expectSituation(articles(main).first(), approved);

    await fillForm(form, 'Reject', 'Superseded after a call with the customer.');
    answered = posted(page);
    await record(form);
    response = await answered;
    expect(response.status()).toBe(201);
    expect(response.request().postDataJSON()).toMatchObject({
      decision: 'REJECTED',
      action: null,
      supersedes_id: approved.decisions[0]?.id,
    });
    const rejected = await situationOf(request, asOf);
    expect(rejected.decision_status).toBe('REJECTED');
    expect(rejected.decisions.map((item) => [item.decision, item.approved_action])).toEqual([
      ['APPROVED', PAUSE],
      ['REJECTED', null],
    ]);
    await expectSituation(articles(main).first(), rejected);
    await expect(main.getByRole('link', { name: 'supersedes ①' })).toBeVisible();

    const answer = await situationsAt(request, asOf);
    await expectWarRoom(await openOffice(page, officeUrl(asOf)), answer);
  });

  for (const view of ['Classic', 'office'] as const) {
    const asOf = view === 'Classic' ? WRITES.undecidedClassic : WRITES.undecidedOffice;
    test(`undecided, in the ${view} view: no approval without a position, then one with it`, async ({
      page,
      request,
    }) => {
      test.setTimeout(60_000);
      const shown = await situationOf(request, asOf, 'DEAL-002');
      expect(shown.payload.outcome.state).toBe('UNDECIDED');
      const sent = situationRequests(page);
      const panel =
        view === 'Classic'
          ? await openClassic(page, asOf)
          : await openOffice(page, officeUrl(asOf));
      const form = formOf(panel, shown);
      const submit = form.getByRole('button', { name: 'Record decision' });

      await fillForm(form, 'Approve', 'Support has it.');
      await expect(form).toContainText('Choose the position to approve.');
      await expect(submit).toHaveAttribute('aria-disabled', 'true');
      // Pressing it all the same, or Enter in the name field, sends nothing.
      await submit.click({ force: true });
      await form.getByLabel('Your name').press('Enter');
      await page.waitForLoadState('networkidle');
      expect(sent.writes).toBe(0);
      expect((await situationOf(request, asOf, 'DEAL-002')).decisions).toEqual([]);

      await form.getByRole('radio', { name: `Support: ${ACTIONS[PAUSE]}` }).check();
      await expect(submit).toHaveAttribute('aria-disabled', 'false');
      const answered = posted(page);
      await record(form);
      expect((await answered).status()).toBe(201);
      expect(sent.writes).toBe(1);
      await expect(form).toContainText(`Approved: ${ACTIONS[PAUSE]}.`);

      const decided = await situationOf(request, asOf, 'DEAL-002');
      expect(decided.decisions.map((item) => item.approved_action)).toEqual([PAUSE]);
      // The decision does not turn the disagreement into a recommendation.
      const answer = await situationsAt(request, asOf);
      await expectWarRoom(panel, answer);
      await expectWarRoom(
        view === 'Classic'
          ? await openOffice(page, officeUrl(asOf))
          : await openClassic(page, asOf),
        answer,
      );
    });
  }
});

test.describe('two readers, a stale page and a lost connection (R-F-7)', () => {
  test('somebody else decides first: their decision is shown, and the note is kept', async ({
    page,
    request,
  }) => {
    test.setTimeout(60_000);
    const asOf = WRITES.otherReader;
    const shown = await situationOf(request, asOf);
    const main = await openClassic(page, asOf);
    const form = formOf(main, shown);
    await fillForm(form, 'Approve', 'Written before the other reviewer.');
    await decideElsewhere(request, asOf, 'APPROVED', 'I was first.');
    const theirs = await decideElsewhere(request, asOf, 'REJECTED', 'On second thoughts, no.');

    const answered = posted(page);
    await record(form);
    const refusal = await answered;
    expect(refusal.status()).toBe(409);
    expect(await refusal.json()).toMatchObject({
      error: { code: 'DECISION_CONFLICT', details: { reason: 'SUPERSEDES_REQUIRED' } },
    });
    await expect(form.getByRole('alert')).toContainText(
      'Someone recorded a decision on this situation meanwhile.',
    );
    await expect(form.getByLabel(/^Note/)).toHaveValue('Written before the other reviewer.');
    await expectSituation(articles(main).first(), await situationOf(request, asOf));

    // Sent again, it supersedes their latest.
    const again = posted(page);
    await record(form);
    const response = await again;
    expect(response.status()).toBe(201);
    expect(response.request().postDataJSON()).toMatchObject({ supersedes_id: theirs.id });
    const after = await situationOf(request, asOf);
    expect(after.decisions.map((item) => item.actor)).toEqual([
      'Other Reviewer',
      'Other Reviewer',
      ACTOR,
    ]);
    await expectSituation(articles(main).first(), after);
  });

  test('a stale hash: nothing is recorded, the situation is shown as it is, the note is kept', async ({
    page,
    request,
  }) => {
    test.setTimeout(60_000);
    const asOf = WRITES.staleHash;
    const real = await situationOf(request, asOf);
    await answerOnce(page, await staleAnswer(request, asOf));
    const main = await openClassic(page, asOf);
    await expect(articles(main).first()).toContainText(STALE_HASH);
    const form = formOf(main, real);
    await fillForm(form, 'Approve', 'Written on the old page.');

    const answered = posted(page);
    await record(form);
    const refusal = await answered;
    expect(refusal.status()).toBe(409);
    expect(await refusal.json()).toMatchObject({
      error: { code: 'PAYLOAD_HASH_CONFLICT', details: { reason: 'REQUEST_HASH_MISMATCH' } },
    });
    await expect(form.getByRole('alert')).toContainText(
      'This situation changed since it was shown. Nothing was recorded.',
    );
    await expect(articles(main).first()).toContainText(real.payload_hash);
    await expect(main).not.toContainText(STALE_HASH);
    await expect(form.getByLabel(/^Note/)).toHaveValue('Written on the old page.');
    // The choice is gone, so nothing can be sent on facts nobody has read.
    await expect(form.getByRole('radio', { name: 'Approve' })).not.toBeChecked();
    await expect(form.getByRole('button', { name: 'Record decision' })).toHaveAttribute(
      'aria-disabled',
      'true',
    );
    expect((await situationOf(request, asOf)).decisions).toEqual([]);
  });

  test('a reload that changes the situation clears the choice, says so, and keeps the note', async ({
    page,
    request,
  }) => {
    const real = await situationOf(request, AS_OF);
    const sent = situationRequests(page);
    await page.clock.install();
    await answerOnce(page, await staleAnswer(request, AS_OF));
    const main = await openClassic(page, AS_OF);
    const form = formOf(main, real);
    const submit = form.getByRole('button', { name: 'Record decision' });
    await fillForm(form, 'Approve', 'Written on the old page.');
    await expect(submit).toHaveAttribute('aria-disabled', 'false');

    // Another date's form has nothing of it.
    const date = page.getByLabel('as_of date');
    await date.fill(FINANCE_SILENT_AS_OF);
    await expect(form).toBeVisible();
    await expect(articles(main).getByRole('list', { name: 'Positions' })).not.toContainText(
      'Finance',
    );
    await expect(form.getByLabel(/^Note/)).toHaveValue('');
    await expect(form.getByRole('radio', { name: 'Approve' })).not.toBeChecked();

    // Back after the page's answer went stale, which takes ten seconds, the page reads it again.
    await page.clock.fastForward(11_000);
    await date.fill(AS_OF);
    await expect(articles(main).first()).toContainText(real.payload_hash);
    await expect(form.getByRole('alert')).toHaveText(
      'The situation changed, so your choice was cleared. Your note is kept.',
    );
    await expect(form.getByRole('radio', { name: 'Approve' })).not.toBeChecked();
    await expect(form.getByLabel(/^Note/)).toHaveValue('Written on the old page.');
    await expect(submit).toHaveAttribute('aria-disabled', 'true');

    // A choice on what the page now says counts again. It is not sent here.
    await form.locator('label', { hasText: /^Approve$/ }).click();
    await expect(form.getByRole('alert')).toHaveCount(0);
    await expect(submit).toHaveAttribute('aria-disabled', 'false');
    expect(sent.writes).toBe(0);
  });

  test('nobody disagrees any more: nothing is recorded, and the message and the note stay', async ({
    page,
    request,
  }) => {
    // The page first reads the situation of another date as if it were this one's.
    const answer = await situationsAt(request, AS_OF);
    for (const { scope } of [answer, ...answer.situations.map((item) => item.payload)]) {
      scope.as_of = NOBODY_DISAGREES_AS_OF;
    }
    await answerOnce(page, answer);
    const main = await openClassic(page, NOBODY_DISAGREES_AS_OF);
    const [gone] = answer.situations;
    if (gone === undefined) throw new Error('no situation at 2026-09-18');
    const form = formOf(main, gone);
    await fillForm(form, 'Approve', 'Written before it was settled.');

    const answered = posted(page);
    await record(form);
    const refusal = await answered;
    expect(refusal.status()).toBe(404);
    expect(await refusal.json()).toMatchObject({ error: { code: 'SITUATION_NOT_FOUND' } });
    await expect(articles(main)).toHaveCount(0);
    await expectWarRoom(main, await situationsAt(request, NOBODY_DISAGREES_AS_OF));
    const notice = main.getByRole('region', { name: gone.payload.object_name });
    await expect(notice.getByRole('alert')).toContainText(
      'No two functions disagree on this deal at this date any more. Nothing was written.',
    );
    await expect(notice).toContainText('Your note: Written before it was settled.');
  });

  test('a connection lost after the API recorded it: the page finds it, and sends once', async ({
    page,
    request,
  }) => {
    const asOf = WRITES.lostAfter;
    const shown = await situationOf(request, asOf);
    const sent = situationRequests(page);
    const main = await openClassic(page, asOf);
    const form = formOf(main, shown);
    await page.route('**/api/v1/situations/decisions', async (route) => {
      await route.fetch();
      await route.abort('connectionreset');
    });
    await fillForm(form, 'Approve', 'Its answer is lost on the way back.');
    await record(form);

    await expect(form).toContainText('It was recorded. The history includes it.');
    await expect(form).toContainText(`Recorded: APPROVED by ${ACTOR}.`);
    await expect(form.getByRole('button', { name: 'Retry' })).toHaveCount(0);
    await expect(form.getByLabel(/^Note/)).toHaveValue('');
    await page.waitForLoadState('networkidle');
    expect(sent.writes).toBe(1);
    const after = await situationOf(request, asOf);
    expect(after.decisions).toHaveLength(1);
    await expectSituation(articles(main).first(), after);
  });

  test('a connection lost before the API: Retry is offered and records it once', async ({
    page,
    request,
  }) => {
    const asOf = WRITES.lostBefore;
    const shown = await situationOf(request, asOf);
    const sent = situationRequests(page);
    const main = await openClassic(page, asOf);
    const form = formOf(main, shown);
    await page.route('**/api/v1/situations/decisions', (route) => route.abort('connectionreset'));
    await fillForm(form, 'Reject', 'The first attempt never arrives.');
    await record(form);

    await expect(form).toContainText('It was not recorded, so you can send it again.');
    await expect(form.getByLabel(/^Note/)).toHaveValue('The first attempt never arrives.');
    expect(sent.writes).toBe(1);
    expect((await situationOf(request, asOf)).decisions).toEqual([]);
    await page.unroute('**/api/v1/situations/decisions');

    await form.getByRole('button', { name: 'Retry' }).click();
    await expect(form).toContainText(`Recorded: REJECTED by ${ACTOR}. Approved: nothing.`);
    expect(sent.writes).toBe(2);
    const after = await situationOf(request, asOf);
    expect(after.decisions.map((item) => item.note)).toEqual(['The first attempt never arrives.']);
    await expectSituation(articles(main).first(), after);
  });
});

test.describe('in the office (§8)', () => {
  test('the War Room is open, and only the Copilot Desk stays locked', async ({ page }) => {
    await openOffice(page);
    await expect(page.locator('[data-room="war-room"]')).toHaveText('War Room');
    const locked = page.locator('[data-room]').filter({ hasText: /Opens with/ });
    await expect(locked).toHaveCount(1);
    await expect(locked).toHaveAttribute('data-room', 'copilot-desk');
  });

  // CSS, not roles: the open panel is modal, which hides the page behind it from the role tree.
  const entry = (page: Page) =>
    page.locator('nav[aria-label="Staff directory"] [data-agent="finance"]');

  test('the office asks for no situations; the agent works only while its panel does', async ({
    page,
    request,
  }) => {
    const sent = situationRequests(page);
    let release: () => void = () => undefined;
    const gate = new Promise<void>((done) => {
      release = done;
    });
    await page.route('**/api/v1/situations?*', async (route) => {
      await gate;
      await route.continue();
    });
    const drawer = await openOffice(page);
    await page.waitForLoadState('networkidle');
    await expect(entry(page)).toHaveText(/Idle$/);
    expect(sent.reads).toBe(0);

    await directoryLink(page).click();
    await expect(entry(page)).toContainText('Working: READING SITUATIONS…');
    await expect(page.locator('[data-label="bubble:finance"]')).toHaveText('READING SITUATIONS…');
    await expect(drawer.getByRole('status')).toHaveText('Loading the situations…');
    await expect(drawer.getByRole('article')).toHaveCount(0);
    release();
    await expect(entry(page)).toHaveText(/Idle$/);
    await expectWarRoom(drawer, await situationsAt(request, AS_OF));
    expect(sent.reads).toBe(1);
  });

  test('a request that fails shows on the agent and in its panel, and Retry recovers', async ({
    page,
  }) => {
    await page.route('**/api/v1/situations?*', (route) => route.abort('connectionrefused'));
    const drawer = await openOffice(page, officeUrl(AS_OF));
    const alert = drawer.getByRole('alert');
    await expect(alert).toContainText('NETWORK_ERROR', { timeout: 10_000 });
    await expect(entry(page)).toContainText('NETWORK_ERROR');
    await expect(drawer.getByRole('article')).toHaveCount(0);

    await page.unroute('**/api/v1/situations?*');
    await alert.getByRole('button', { name: 'Retry' }).click();
    await expect(drawer.getByRole('article')).toHaveCount(1);
    await expect(entry(page)).toHaveText(/Idle$/);
  });

  for (const [name, asOf] of [
    ['settled', AS_OF],
    ['undecided', UNDECIDED_AS_OF],
    ['empty', NOBODY_DISAGREES_AS_OF],
  ] as const) {
    test(`the panel over the office is accessible, ${name}, light and dark`, async ({ page }) => {
      const drawer = await openOffice(page, officeUrl(asOf));
      await expect(section(drawer, 'What was looked at')).toBeVisible();
      await drawer.getByText('Show the API call').click();
      await expectAccessibleInBothSchemes(page);
    });
  }
});

test.describe('the welcome (spec §9.13)', () => {
  test.use({ staffMet: false });

  const welcome = (page: Page) => page.getByRole('status', { name: 'New hire' });
  const close = (page: Page) =>
    welcome(page).getByRole('button', { name: 'Close the welcome' }).click();

  test('three new hires are welcomed in turn, FINANCE_AGENT last, and each once', async ({
    page,
  }) => {
    await openOffice(page);
    for (const tag of ['PIPELINE_AGENT', 'ACCOUNT_AGENT', 'FINANCE_AGENT']) {
      await expect(welcome(page)).toContainText(`${COPY.newHire} ${tag}`);
      await expect(page.locator('[data-bubble="welcome"]')).toHaveText(COPY.newHire);
      if (tag === 'FINANCE_AGENT') await expectAccessible(page);
      await close(page);
    }
    await expect(page.getByText(COPY.newHire)).toHaveCount(0);

    await openOffice(page);
    await page.waitForLoadState('networkidle');
    await expect(page.getByText(COPY.newHire)).toHaveCount(0);
  });

  test('a browser that has met the others meets FINANCE_AGENT alone', async ({ page }) => {
    await meet(page, ['pipeline', 'account']);
    await openOffice(page);
    await expect(welcome(page)).toContainText(`${COPY.newHire} FINANCE_AGENT`);
    await close(page);
    await expect(page.getByText(COPY.newHire)).toHaveCount(0);
  });
});

test.describe('in Classic view, and on a phone (spec §10, §14 F6)', () => {
  for (const [name, asOf] of [
    ['settled', AS_OF],
    ['undecided', UNDECIDED_AS_OF],
    ['empty', NOBODY_DISAGREES_AS_OF],
  ] as const) {
    test(`the page is accessible, ${name}, light and dark`, async ({ page }) => {
      await openClassic(page, asOf);
      await page.getByText('Show the API call').click();
      await expectAccessibleInBothSchemes(page);
    });
  }

  test('the positions are side by side on a wide page, and one below the other on a phone', async ({
    page,
    request,
  }) => {
    const { payload } = await situationOf(request, AS_OF);
    const main = await openClassic(page, AS_OF);
    const cards = main.getByRole('list', { name: 'Positions' }).locator(':scope > li');
    await expect(cards).toHaveCount(payload.positions.length);
    const corners = () =>
      cards.evaluateAll((all) =>
        all.map((card) => {
          const { left, top } = card.getBoundingClientRect();
          return [Math.round(left), Math.round(top)] as const;
        }),
      );
    const different = (all: readonly number[]) => new Set(all).size;

    const wide = await corners();
    expect(different(wide.map(([, top]) => top))).toBe(1);
    expect(different(wide.map(([left]) => left))).toBe(payload.positions.length);
    await page.setViewportSize({ width: 375, height: 812 });
    const narrow = await corners();
    expect(different(narrow.map(([left]) => left))).toBe(1);
    expect(different(narrow.map(([, top]) => top))).toBe(payload.positions.length);
  });

  test.describe('at 375 pixels', () => {
    test.use({ viewport: { width: 375, height: 812 } });

    for (const [name, asOf, decisions] of [
      ['a churn brief', AS_OF, 0],
      ['a history', WRITES.history, 2],
      ['an undecided situation', UNDECIDED_AS_OF, 0],
      ['nobody disagreeing', NOBODY_DISAGREES_AS_OF, 0],
    ] as const) {
      test(`${name}: an office address opens the page here, with no sideways scroll`, async ({
        page,
        request,
      }) => {
        for (let nth = 0; nth < decisions; nth += 1) {
          await decideElsewhere(request, asOf, 'REJECTED', 'Let us talk to the customer first.');
        }
        await page.goto(officeUrl(asOf));
        await expect(page).toHaveURL(classicUrl(asOf));
        await expect(section(page, 'What was looked at')).toBeVisible();
        await expect(
          page.getByRole('list', { name: 'Decision chain, first to head' }).locator(':scope > li'),
        ).toHaveCount(decisions);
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
