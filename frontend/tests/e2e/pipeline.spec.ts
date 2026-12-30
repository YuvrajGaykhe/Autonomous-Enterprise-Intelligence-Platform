/**
 * The pipeline screen's gate (CONTEXT/PIPELINE_SCREEN_PLAN.md §2, §3, §4, §6): PIPELINE_AGENT's
 * panel in both views, and in the office its wall screen, its working state and its "NEW HIRE!"
 * ceremony, against the real API over the isolated
 * `<database>_frontend_e2e`. Every expected figure is read from the API in the test and formatted
 * in the test, never by the frontend's own formatters.
 *
 * This file runs after life (playwright.config.ts). Its final test assesses 2026-09-17, a date no
 * other spec reads. What the earlier specs write does not reach a pipeline view: decisions are no
 * part of one, Classic's Auto run assesses 2026-08-27, and life's ingestion run is a NOOP.
 */

import { expect, type APIRequestContext, type Locator, type Page } from '@playwright/test';

import type { PipelineViewResponse } from '../../src/api/schemas/pipeline';
import { COPY, fill } from '../../src/copy';

import { apiUrl, baseUrl, expectAccessible, meet, test } from './support';

test.describe.configure({ mode: 'serial' });

const AS_OF = '2026-09-18';
/** A date nothing else assesses. The last test here assesses it. */
const UNASSESSED = '2026-09-17';
const RISK_BANDS = ['CRITICAL', 'ELEVATED', 'WATCH', 'NONE'];
/** The panel's message under Auto, before any Auto run in the session: the inbox's own. */
const AUTO_UNRESOLVED =
  'Auto takes its date from the latest support ticket when an assessment runs. Run one from the top bar, or choose a date.';

/** What the API itself answers for one date. */
async function viewAt(request: APIRequestContext, asOf: string): Promise<PipelineViewResponse> {
  const response = await request.get(
    `${apiUrl()}/api/v1/pipeline/view?as_of=${asOf}&source_system=csv_demo`,
  );
  expect(response.status()).toBe(200);
  return (await response.json()) as PipelineViewResponse;
}

/** `73442577.1` in INR is `INR 73,442,577.10`. */
function money(amount: string, currency: string): string {
  const [whole = '', fraction = ''] = amount.split('.');
  const groups: string[] = [];
  for (let end = whole.length; end > 0; end -= 3)
    groups.unshift(whole.slice(Math.max(0, end - 3), end));
  return `${currency} ${groups.join(',')}.${fraction.padEnd(2, '0')}`;
}

/** `0.2556` is `25.56%`: the API states a share to four places. */
function percent(share: string): string {
  const [whole = '', fraction = ''] = share.split('.');
  const places = fraction.padEnd(4, '0');
  expect(places).toHaveLength(4);
  return `${Number(whole + places.slice(0, 2))}.${places.slice(2)}%`;
}

type Panel = Page | Locator;

const section = (panel: Panel, name: string) => panel.getByRole('region', { name, exact: true });

const table = (panel: Panel, caption: string) =>
  section(panel, `${caption}, scrollable table`).getByRole('table');

/** The value beside a term of a description list. */
const valueOf = (within: Locator, term: string) =>
  within
    .locator('dt')
    .filter({ hasText: new RegExp(`^${term}$`) })
    .locator('xpath=following-sibling::dd[1]');

async function openClassic(page: Page, asOf = AS_OF): Promise<Locator> {
  await page.goto(`${baseUrl()}/classic/agents/pipeline?as_of=${asOf}`);
  const main = page.getByRole('main');
  await expect(section(main, 'Technical details')).toBeVisible();
  return main;
}

async function openOffice(page: Page, query = `?as_of=${AS_OF}&agent=pipeline`): Promise<Locator> {
  await page.goto(`${baseUrl()}/${query}`);
  await expect(page.getByTestId('office')).toHaveAttribute('data-world', 'ready', {
    timeout: 15_000,
  });
  return page.getByRole('dialog', { name: 'PIPELINE_AGENT' });
}

/** The panel states the view's totals and hash, each beside its own label. */
async function expectHeadline(panel: Panel, { view, view_hash }: PipelineViewResponse) {
  const headline = section(panel, 'Open pipeline');
  const { unweighted, weighted, currency } = view.open_pipeline.base;
  await expect(valueOf(headline, 'Unweighted')).toHaveText(money(unweighted, currency));
  await expect(valueOf(headline, 'Weighted')).toHaveText(money(weighted, currency));
  await expect(valueOf(headline, 'Open deals')).toHaveText(
    `${view.deal_counts.open} of ${view.deal_counts.total}`,
  );
  await expect(valueOf(headline, 'as_of')).toHaveText(view.scope.as_of);
  await expect(valueOf(section(panel, 'Technical details'), 'View hash')).toHaveText(view_hash);
}

/** Each at-risk customer the API names, in its order, with its band word and its amounts. */
async function expectAtRisk(panel: Panel, { view }: PipelineViewResponse) {
  const rows = table(panel, 'Customers at WATCH or above').locator('tbody tr');
  await expect(rows).toHaveCount(view.risk_coincidence.length);
  for (const [index, customer] of view.risk_coincidence.entries()) {
    const bucket = view.by_customer.find((item) => item.key === customer);
    if (bucket === undefined) throw new Error(`${customer} has no bucket`);
    const row = rows.nth(index);
    await expect(row.getByRole('rowheader')).toContainText(customer);
    await expect(row.locator('[data-band]')).toHaveText(bucket.band ?? '');
    await expect(row).toContainText(money(bucket.base.unweighted, bucket.base.currency));
    await expect(row).toContainText(money(bucket.base.weighted, bucket.base.currency));
  }
}

/** Every band's row, with its counts and its amounts. */
async function expectBands(panel: Panel, { view }: PipelineViewResponse) {
  const bands = table(panel, 'By risk band');
  await expect(bands.locator('tbody [data-band]')).toHaveText(RISK_BANDS);
  for (const band of RISK_BANDS) {
    const bucket = view.by_risk_band.find((item) => item.key === band);
    if (bucket === undefined) throw new Error(`the view has no ${band} bucket`);
    // `has` is resolved inside the row, so it starts from the page and not from the panel.
    const chip = bands.page().locator(`[data-band="${band}"]`);
    const row = bands.locator('tbody tr').filter({ has: chip });
    await expect(row.getByRole('cell')).toHaveText([
      String(bucket.customer_count),
      String(bucket.deal_count),
      money(bucket.base.unweighted, bucket.base.currency),
      money(bucket.base.weighted, bucket.base.currency),
    ]);
  }
}

test.describe('opening the panel (§9 item 1)', () => {
  test('from the staff directory by keyboard, and Escape returns the focus', async ({ page }) => {
    await openOffice(page, '');
    const entry = page
      .getByRole('navigation', { name: 'Staff directory' })
      .getByRole('link', { name: /^PIPELINE_AGENT/ });
    await entry.focus();
    await page.keyboard.press('Enter');

    await expect(page).toHaveURL(/\/\?agent=pipeline$/);
    const drawer = page.getByRole('dialog', { name: 'PIPELINE_AGENT' });
    await expect(section(drawer, 'Open pipeline')).toBeVisible();
    await page.keyboard.press('Escape');
    await expect(drawer).toBeHidden();
    await expect(entry).toBeFocused();
  });

  test('by its deep link, over the office, accessible', async ({ page, request }) => {
    const drawer = await openOffice(page, '?agent=pipeline');
    await expect(drawer.getByRole('heading', { level: 1 })).toHaveText(
      'Pipeline Room PIPELINE_AGENT',
    );
    await expectHeadline(drawer, await viewAt(request, AS_OF));
    await expectAccessible(page);
  });

  test('in Classic view, from its agent list, accessible', async ({ page }) => {
    await page.goto(`${baseUrl()}/classic`);
    await page
      .getByRole('navigation', { name: 'Classic view' })
      .getByRole('link', { name: 'PIPELINE_AGENT' })
      .click();
    await expect(page).toHaveURL(`${baseUrl()}/classic/agents/pipeline`);
    await expect(page.getByRole('heading', { level: 1 })).toHaveText(
      'Pipeline Room PIPELINE_AGENT',
    );
    await expect(section(page, 'Technical details')).toBeVisible();
    await page.getByText('Show the API call').click();
    await expectAccessible(page);
  });
});

test.describe("the panel equals the API's own answer (§6, §9 item 2)", () => {
  test('the headline totals, the largest shares and the view hash', async ({ page, request }) => {
    const answer = await viewAt(request, AS_OF);
    const main = await openClassic(page);
    await expectHeadline(main, answer);

    const concentration = section(main, 'Concentration');
    const customers = concentration.getByRole('list', { name: 'By customer' });
    const { unweighted, weighted } = answer.view.concentration.by_customer;
    for (const [label, block] of [
      ['Unweighted', unweighted],
      ['Weighted', weighted],
    ] as const) {
      await concentration.getByRole('button', { name: label, exact: true }).click();
      const [leader] = block.top;
      if (leader === undefined) throw new Error('the view names no customer');
      const first = customers.getByRole('listitem').first();
      await expect(first).toContainText(leader.key);
      await expect(first).toContainText(money(leader.amount, block.currency));
      await expect(first).toContainText(percent(leader.share));
    }
    // The switch matters: the leader differs.
    expect(unweighted.top[0]?.key).not.toBe(weighted.top[0]?.key);
  });

  test("every open deal, in the API's order, each opening its record", async ({
    page,
    request,
  }) => {
    const { view } = await viewAt(request, AS_OF);
    const main = await openClassic(page);
    const rows = table(main, `${view.deal_counts.open} open deals`).locator('tbody tr');
    await expect(rows.getByRole('rowheader')).toHaveText(view.open_deals.map((deal) => deal.id));

    const [deal] = view.open_deals;
    if (deal === undefined) throw new Error('the view holds no open deal');
    await expect(rows.first()).toContainText(money(deal.amount ?? '', deal.currency ?? ''));
    await expect(rows.first()).toContainText(`${deal.probability ?? ''}%`);
    await rows.first().getByRole('button', { name: deal.id }).click();
    await expect(page.getByRole('dialog', { name: `deals ${deal.id}` })).toBeVisible();
  });

  test('the rate notice stands with the headline, and all nine limitations are verbatim', async ({
    page,
    request,
  }) => {
    const answer = await viewAt(request, AS_OF);
    const { base_currency: currency, rate_as_of_date: date } = answer.view.fx;
    const main = await openClassic(page);
    const headline = section(main, 'Open pipeline');
    await expect(headline.getByText(fill(COPY.pipelineRates, { currency, date }))).toBeVisible();
    await expect(headline.getByText(COPY.pipelineWeighted)).toBeVisible();

    const stated = await section(main, 'What this view cannot say')
      .getByRole('list', { name: 'Limitations' })
      .getByRole('listitem')
      .allTextContents();
    expect(stated).toHaveLength(9);
    expect(stated).toEqual(answer.limitation_texts.map((limitation) => limitation.text));
  });
});

test.describe('risk is a word (§3, §9 item 5)', () => {
  test('at-risk customers show their band words, and no percentage is beside a band', async ({
    page,
    request,
  }) => {
    const answer = await viewAt(request, AS_OF);
    expect(answer.view.risk_coincidence).toEqual(['CUST-007', 'CUST-036']);
    const main = await openClassic(page);
    await expectAtRisk(main, answer);
    await expectBands(main, answer);

    // The whole section around each band, so nothing near one can read as its score.
    const around = await main
      .locator('[data-band]')
      .evaluateAll((bands) => bands.map((band) => band.closest('section')?.textContent ?? null));
    expect(around.length).toBeGreaterThan(RISK_BANDS.length);
    for (const text of around) {
      expect(text).not.toBeNull();
      expect(text).not.toContain('%');
    }
  });
});

test.describe('in the office (§4)', () => {
  const entry = (page: Page) =>
    page
      .getByRole('navigation', { name: 'Staff directory' })
      .getByRole('link', { name: /^PIPELINE_AGENT/ });

  test("the wall screen states the API's own totals, with the rate notice", async ({
    page,
    request,
  }) => {
    const { view } = await viewAt(request, AS_OF);
    await openOffice(page, `?as_of=${AS_OF}&still=1`);
    const mirror = page.getByRole('region', { name: "PIPELINE_AGENT's wall screen" });
    const { currency, unweighted, weighted } = view.open_pipeline.base;
    await expect(mirror.getByRole('listitem')).toHaveText([
      `UNWEIGHTED: ${money(unweighted, currency)}`,
      `WEIGHTED: ${money(weighted, currency)}`,
      `OPEN DEALS: ${view.deal_counts.open} of ${view.deal_counts.total}`,
    ]);
    await expect(mirror).toContainText(
      fill(COPY.pipelineRates, { currency, date: view.fx.rate_as_of_date }),
    );
  });

  test('works only while its request is in flight', async ({ page }) => {
    let release: () => void = () => undefined;
    const gate = new Promise<void>((done) => {
      release = done;
    });
    await page.route('**/api/v1/pipeline/view*', async (route) => {
      await gate;
      await route.continue();
    });
    await openOffice(page, `?as_of=${AS_OF}`);
    await expect(entry(page)).toContainText('Working: READING PIPELINE…');
    await expect(page.locator('[data-label="bubble:pipeline"]')).toHaveText('READING PIPELINE…');
    release();
    await expect(entry(page)).toHaveText(/Idle$/);
  });
});

test.describe('the "NEW HIRE!" ceremony (spec §9.13)', () => {
  test.use({ tourSeen: false, staffMet: false });

  // ACCOUNT_AGENT and FINANCE_AGENT joined later and are welcomed next: see account.spec.ts.
  test.beforeEach(({ page }) => meet(page, ['account', 'finance']));

  const welcome = (page: Page) => page.getByRole('status', { name: 'New hire' });
  const sign = (page: Page) => page.locator('[data-bubble="welcome"]');

  async function arrive(page: Page) {
    await page.goto(`${baseUrl()}/`);
    await expect(page.getByTestId('office')).toHaveAttribute('data-world', 'ready', {
      timeout: 15_000,
    });
  }

  test('follows the tour, once per browser, and gives way to a panel', async ({ page }) => {
    await arrive(page);
    const tour = page.getByTestId('tour');
    await expect(tour).toBeVisible();
    await expect(welcome(page)).toHaveCount(0);

    await tour.getByRole('button', { name: 'Close the tour' }).click();
    await expect(welcome(page)).toContainText(`${COPY.newHire} PIPELINE_AGENT`);
    await expect(sign(page)).toHaveText(COPY.newHire);
    await expect(sign(page)).toBeVisible();
    await expectAccessible(page);

    await page
      .getByRole('navigation', { name: 'Staff directory' })
      .getByRole('link', { name: /^PIPELINE_AGENT/ })
      .click();
    await expect(page.getByRole('dialog', { name: 'PIPELINE_AGENT' })).toBeVisible();
    await expect(page.getByText(COPY.newHire)).toHaveCount(0);

    await arrive(page);
    await expect(page.getByTestId('office')).toHaveAttribute('data-world', 'ready');
    await page.waitForLoadState('networkidle');
    await expect(welcome(page)).toHaveCount(0);
  });

  test('is skipped under reduced motion', async ({ page }) => {
    await page.emulateMedia({ reducedMotion: 'reduce' });
    await arrive(page);
    await page.getByTestId('tour').getByRole('button', { name: 'Close the tour' }).click();
    await page.waitForLoadState('networkidle');
    await expect(page.getByText(COPY.newHire)).toHaveCount(0);
    expect(await page.evaluate(() => localStorage.getItem('aiceohq.hired.pipeline'))).toBeNull();
  });
});

test.describe('on a phone (§14 F6)', () => {
  test.use({ viewport: { width: 375, height: 812 } });

  test('the panel does not scroll the page sideways', async ({ page }) => {
    await openClassic(page);
    await page.locator('details').evaluateAll((all) => {
      for (const details of all) (details as HTMLDetailsElement).open = true;
    });
    const widths = await page.evaluate(() => ({
      scroll: document.documentElement.scrollWidth,
      client: document.documentElement.clientWidth,
    }));
    expect(widths.scroll).toBeLessThanOrEqual(widths.client);
  });
});

test.describe('without a normal answer (§2)', () => {
  test('Auto, before any run: the existing message, and no pipeline request', async ({ page }) => {
    const asked: string[] = [];
    page.on('request', (sent) => {
      if (sent.url().includes('/pipeline/view')) asked.push(sent.url());
    });
    await page.goto(`${baseUrl()}/classic/agents/pipeline?as_of=auto`);
    const main = page.getByRole('main');
    await expect(main.getByText(AUTO_UNRESOLVED)).toBeVisible();
    await page.waitForLoadState('networkidle');
    await expect(section(main, 'Open pipeline')).toHaveCount(0);
    expect(asked).toEqual([]);
  });

  // This test writes: it assesses 2026-09-17. Keep it last in this file.
  test('a date without an assessment says so, and a run from the panel brings the bands', async ({
    page,
    request,
  }) => {
    test.setTimeout(90_000);
    const before = await viewAt(request, UNASSESSED);
    expect(before.view.data_quality.map((note) => note.code)).toContain('NO_ASSESSMENT_FOR_SCOPE');

    const drawer = await openOffice(page, `?as_of=${UNASSESSED}&agent=pipeline`);
    const atRisk = section(drawer, 'At-risk customers with open deals');
    await expect(atRisk.getByText(COPY.pipelineUnassessed)).toBeVisible();
    await expect(drawer.locator('[data-band]')).toHaveCount(0);
    // Every figure is there as usual.
    await expectHeadline(drawer, before);
    await expectAccessible(page);

    const posted = page.waitForResponse(
      (response) =>
        response.request().method() === 'POST' && response.url().endsWith('/risk/assessments'),
    );
    await atRisk.getByRole('button', { name: 'Run assessment' }).click();
    const response = await posted;
    expect(response.status()).toBe(201);
    expect(response.request().postDataJSON()).toEqual({
      as_of: UNASSESSED,
      source_system: 'csv_demo',
    });

    const after = await viewAt(request, UNASSESSED);
    expect(after.view_hash).not.toBe(before.view_hash);
    expect(after.view.open_pipeline).toEqual(before.view.open_pipeline);
    expect(after.view.risk_coincidence).toContain('CUST-007');

    // The open panel reloads by itself, at the same address.
    await expect(valueOf(section(drawer, 'Technical details'), 'View hash')).toHaveText(
      after.view_hash,
      { timeout: 15_000 },
    );
    await expect(page).toHaveURL(`${baseUrl()}/?as_of=${UNASSESSED}&agent=pipeline`);
    await expect(drawer.getByText(COPY.pipelineUnassessed)).toHaveCount(0);
    await expectHeadline(drawer, after);
    await expectAtRisk(drawer, after);
    await expectBands(drawer, after);
  });
});
