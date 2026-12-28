/**
 * F1's gate (spec §14): the HUD shows `/health` from the isolated API.
 */

import AxeBuilder from '@axe-core/playwright';
import { expect } from '@playwright/test';

import { test } from './support';

function environment(name: string): string {
  const value = process.env[name];
  if (value === undefined) throw new Error(`${name} is not set: run through playwright test`);
  return value;
}

const baseUrl = () => environment('AICEOHQ_E2E_BASE_URL');
const apiUrl = () => environment('AICEOHQ_E2E_API_URL');

test('the HUD shows GET /api/v1/health from the isolated API', async ({ page, request }) => {
  const direct = await request.get(`${apiUrl()}/api/v1/health`);
  expect(direct.status()).toBe(200);
  const expected = (await direct.json()) as { status: string; version: string };

  const healthResponse = page.waitForResponse((response) =>
    response.url().endsWith('/api/v1/health'),
  );
  await page.goto(`${baseUrl()}/classic`);
  const response = await healthResponse;
  expect(response.status()).toBe(200);
  expect(await response.json()).toEqual(expected);

  await expect(page.getByRole('link', { name: 'AI CEO HQ' })).toBeVisible();
  const light = page.getByTestId('health-light');
  await expect(light).toContainText(`API ${expected.status}`);
  await expect(light).toContainText(`database ok · v${expected.version}`);

  const requestId = response.headers()['x-request-id'];
  expect(requestId).toMatch(/^[0-9a-f]{32}$/);
  await expect(
    page.getByRole('region', { name: 'System status' }).getByText(requestId ?? ''),
  ).toBeVisible();
});

test('/ opens the office with the default as_of', async ({ page }) => {
  await page.goto(`${baseUrl()}/`);

  await expect(page).toHaveURL(`${baseUrl()}/`);
  await expect(page.getByTestId('office')).toHaveAttribute('data-world', 'ready');
  await expect(page.getByLabel('as_of date')).toHaveValue('2026-09-18');
});

for (const [view, path] of [
  ['Classic view', '/classic'],
  ['the office', '/'],
] as const) {
  test(`a date typed key by key is applied whole, and only when left (${view})`, async ({
    page,
  }) => {
    test.setTimeout(60_000);
    const asked: string[] = [];
    page.on('request', (request) => {
      const date = new URL(request.url()).searchParams.get('as_of');
      if (date !== null) asked.push(date);
    });
    await page.goto(`${baseUrl()}${path}`);
    const input = page.getByLabel('as_of date');
    await expect(input).toHaveValue('2026-09-18');
    // Month and day are equal, so the typed keys mean the same date in every locale. The first
    // position in the box is the first of its three parts.
    const type = async (keys: string) => {
      await input.click({ position: { x: 14, y: 16 } });
      await input.pressSequentially(keys, { delay: 100 });
    };

    await type('05052025');
    await expect(input).toHaveValue('2025-05-05');
    await expect(page).toHaveURL(`${baseUrl()}${path}`);
    await input.press('Enter');
    await expect(page).toHaveURL(`${baseUrl()}${path}?as_of=2025-05-05`);
    await expect(input).toHaveValue('2025-05-05');

    await input.blur();
    await type('12122027');
    // Leave as a keyboard does: past the last part and the calendar button, out of the field.
    // (`input.press` would focus the first part again each time.)
    await page.keyboard.press('Tab');
    await page.keyboard.press('Tab');
    await expect(input).not.toBeFocused();
    await expect(page).toHaveURL(`${baseUrl()}${path}?as_of=2027-12-12`);
    await expect(input).toHaveValue('2027-12-12');

    // No date passed on the way was ever asked for.
    expect(
      asked.filter((date) => !['2026-09-18', '2025-05-05', '2027-12-12'].includes(date)),
    ).toEqual([]);
  });
}

test('the click that leaves the date field already uses the typed date', async ({ page }) => {
  const sent: unknown[] = [];
  await page.route('**/api/v1/risk/assessments', async (route) => {
    if (route.request().method() !== 'POST') return route.continue();
    sent.push(route.request().postDataJSON());
    // Nothing is assessed: only the date that was asked for matters here.
    return route.abort();
  });
  await page.goto(`${baseUrl()}/classic`);
  const input = page.getByLabel('as_of date');
  const type = async (keys: string) => {
    await input.click({ position: { x: 14, y: 16 } });
    await input.pressSequentially(keys, { delay: 100 });
  };

  await type('05052025');
  await page.getByRole('link', { name: 'CEO inbox' }).first().click();
  await expect(page).toHaveURL(`${baseUrl()}/classic/inbox?as_of=2025-05-05`);
  await expect(input).toHaveValue('2025-05-05');

  await type('12122027');
  await page.getByRole('banner').getByRole('button', { name: 'Run assessment' }).click();
  await expect.poll(() => sent).toEqual([{ as_of: '2027-12-12', source_system: 'csv_demo' }]);
  await expect(page).toHaveURL(/as_of=2027-12-12/);
});

test('the Classic overview has no serious or critical accessibility violations', async ({
  page,
}) => {
  await page.goto(`${baseUrl()}/classic`);
  await expect(page.getByTestId('health-light')).toBeVisible();

  const results = await new AxeBuilder({ page }).analyze();
  const blocking = results.violations.filter(
    (violation) => violation.impact === 'serious' || violation.impact === 'critical',
  );
  expect(blocking.map((violation) => violation.id)).toEqual([]);
});
