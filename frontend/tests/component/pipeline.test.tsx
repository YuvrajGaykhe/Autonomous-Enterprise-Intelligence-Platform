/**
 * PIPELINE_AGENT's panel (pipeline screen plan §2, §3), from the recorded views at 2026-09-18
 * (assessed) and 2026-09-19 (not assessed). A situation the demo data does not hold is made by
 * changing a copy of the recorded view; the one hand-written body is the 409's, as its test says.
 */

import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import type { PipelineView, PipelineViewResponse } from '@/api/schemas/pipeline';
import { COPY, ROLE_LINES } from '@/copy';
import { AUTO_UNRESOLVED } from '@/panels/CeoInbox';
import { useSession } from '@/state/session';

import { hang, refuse } from '../support/api';
import { recordedBody, recordedEntities } from '../support/fixtures';
import { renderRoute } from '../support/render';
import { server } from '../support/server';

const ASSESSED = '2026-09-18';
const UNASSESSED = '2026-09-19';
const VIEW_ROUTE = '*/api/v1/pipeline/view';
const RATES_NOTICE =
  'INR figures use illustrative exchange rates stated for 2026-10-01. They are not market rates.';

function recordedView(date = ASSESSED): PipelineViewResponse {
  return recordedBody<PipelineViewResponse>(
    'pipeline.json',
    'GET',
    `/api/v1/pipeline/view?as_of=${date}&source_system=csv_demo`,
  );
}

/** Serve the recorded view with a change. */
function serveChanged(change: (view: PipelineView) => void, date = ASSESSED) {
  const response = recordedView(date);
  change(response.view);
  server.use(http.get(VIEW_ROUTE, () => HttpResponse.json(response)));
}

function bucketOf<T extends { key: string }>(buckets: readonly T[], key: string): T {
  const found = buckets.find((bucket) => bucket.key === key);
  if (found === undefined) throw new Error(`no bucket ${key}`);
  return found;
}

const open = (query = `?as_of=${ASSESSED}`) => renderRoute(`/classic/agents/pipeline${query}`);

async function openLoaded(query?: string) {
  const view = open(query);
  await screen.findByRole('region', { name: 'Open pipeline' });
  return view;
}

const region = (name: string) => screen.getByRole('region', { name });

/** A table's body rows, each as its cells' text. */
function rowsOf(caption: string): string[][] {
  const table = screen.getByRole('table', { name: caption });
  return within(table)
    .getAllByRole('row')
    .slice(1)
    .map((row) => [...row.children].map((cell) => cell.textContent));
}

function holders(name: string): string[] {
  const list = within(region('Concentration')).getByRole('list', { name });
  return within(list)
    .getAllByRole('listitem')
    .map((item) => item.textContent);
}

describe('the headline', () => {
  it('states both totals, the open count, and the two notices directly below', async () => {
    await openLoaded();

    expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent('PIPELINE_AGENT');
    expect(screen.getByText(ROLE_LINES.pipeline)).toBeInTheDocument();
    const headline = region('Open pipeline');
    expect(within(headline).getByText('INR 73,442,577.10')).toBeVisible();
    expect(within(headline).getByText('INR 32,375,999.45')).toBeVisible();
    expect(within(headline).getByText('30 of 44')).toBeVisible();
    expect(within(headline).getByText(ASSESSED)).toBeVisible();
    expect(within(headline).getByText(RATES_NOTICE)).toBeVisible();
    expect(within(headline).getByText(COPY.pipelineWeighted)).toBeVisible();
  });

  it('takes the base currency from the rate set', async () => {
    serveChanged((view) => {
      view.fx.base_currency = 'CHF';
      view.open_pipeline.base.currency = 'CHF';
    });
    await openLoaded();

    const headline = region('Open pipeline');
    expect(within(headline).getByText('CHF 73,442,577.10')).toBeInTheDocument();
    expect(within(headline).getByText(/^CHF figures use illustrative/)).toBeInTheDocument();
    expect(screen.getByRole('columnheader', { name: 'Amount in CHF' })).toBeInTheDocument();
  });
});

describe('at-risk customers with open deals', () => {
  it('lists each with its band and amounts, in the API’s order', async () => {
    await openLoaded();

    expect(rowsOf('Customers at WATCH or above')).toEqual([
      ['Meridian TextilesCUST-007', 'CRITICALEXECUTIVE', '1', 'INR 455,722.40', 'INR 410,150.50'],
      ['Redwood FinservCUST-036', 'WATCH', '1', 'INR 499,000.00', 'INR 149,700.00'],
    ]);
    expect(screen.queryByText(COPY.pipelineUnassessed)).toBeNull();
  });

  it('says so when no assessed customer is at risk', async () => {
    serveChanged((view) => {
      view.risk_coincidence = [];
    });
    await openLoaded();

    expect(
      within(region('At-risk customers with open deals')).getByText(
        'No assessed customer at WATCH or above holds an open deal.',
      ),
    ).toBeInTheDocument();
  });

  it('counts the open deals of customers an assessment left out', async () => {
    serveChanged((view) => {
      bucketOf(view.by_customer, 'CUST-042').band = 'UNASSESSED';
    });
    await openLoaded();

    expect(
      screen.getByText('Open deals whose customer has no assessment at this date: 4.'),
    ).toBeInTheDocument();
  });

  it('not assessed: both risk sections say so, with no band and the run button', async () => {
    await openLoaded(`?as_of=${UNASSESSED}`);

    const atRisk = region('At-risk customers with open deals');
    expect(within(atRisk).getByText(COPY.pipelineUnassessed)).toBeInTheDocument();
    expect(within(atRisk).getByRole('button', { name: 'Run assessment' })).toBeEnabled();
    const breakdowns = region('Breakdowns');
    expect(within(breakdowns).getByText(COPY.pipelineUnassessed)).toBeInTheDocument();
    expect(rowsOf('By risk band')).toEqual([
      ['Risk not assessedUNASSESSED', '23', '30', 'INR 73,442,577.10', 'INR 32,375,999.45'],
    ]);
    expect(document.querySelector('[data-band]')).toBeNull();
    // Every other figure is as usual.
    expect(within(region('Open pipeline')).getByText('INR 73,442,577.10')).toBeInTheDocument();
    expect(holders('By customer')[0]).toContain('25.56%');
  });
});

describe('concentration', () => {
  it('shows the largest holders with amount and share, each with a bar of that length', async () => {
    await openLoaded();

    expect(holders('By customer')).toEqual([
      'Cedarline Motors CUST-042INR 18,769,993.30 25.56%',
      'Unity Pharma CUST-015INR 12,797,000.00 17.42%',
      'Quantix Health CUST-037INR 9,663,333.00 13.16%',
      'Trident Energy CUST-010INR 6,692,000.00 9.11%',
      'Bluepeak Pharma CUST-049INR 5,830,000.00 7.94%',
    ]);
    expect(holders('By owner')).toEqual([
      'Nikhil Patel EMP-010INR 43,424,922.45 59.13%',
      'Vikram Pillai EMP-007INR 15,127,311.85 20.60%',
      'Neha Joshi EMP-008INR 13,780,842.80 18.76%',
      'Lakshmi Bhat EMP-009INR 1,109,500.00 1.51%',
    ]);
    const concentration = within(region('Concentration'));
    expect(concentration.getByText('The largest 5 of 23.')).toBeInTheDocument();
    expect(concentration.getAllByTestId('share-bar')[0]).toHaveStyle({ width: '25.56%' });
  });

  it('switches to the weighted amounts, where another customer leads', async () => {
    await openLoaded();
    const switcher = screen.getByRole('group', { name: 'Amounts used for the shares' });
    const weighted = within(switcher).getByRole('button', { name: 'Weighted' });
    const unweighted = within(switcher).getByRole('button', { name: 'Unweighted' });
    expect(unweighted).toHaveAttribute('aria-pressed', 'true');
    expect(weighted).toHaveAttribute('aria-pressed', 'false');

    await userEvent.click(weighted);

    expect(weighted).toHaveAttribute('aria-pressed', 'true');
    expect(unweighted).toHaveAttribute('aria-pressed', 'false');
    expect(holders('By customer').slice(0, 2)).toEqual([
      'Unity Pharma CUST-015INR 8,957,900.00 27.67%',
      'Cedarline Motors CUST-042INR 5,089,882.45 15.72%',
    ]);
    expect(holders('By owner')[1]).toBe('Neha Joshi EMP-008INR 8,373,333.60 25.86%');

    await userEvent.click(unweighted);
    expect(holders('By customer')[0]).toContain('25.56%');
  });

  it('words a holder that is no customer or employee', async () => {
    serveChanged((view) => {
      const { by_customer: customers, by_owner: owners } = view.concentration;
      Object.assign(customers.unweighted.top[0] ?? {}, { key: 'UNLINKED', pseudo: true });
      Object.assign(owners.unweighted.top[0] ?? {}, { key: 'UNASSIGNED', pseudo: true });
    });
    await openLoaded();

    expect(holders('By customer')[0]).toMatch(/^No customer in Layer 1 UNLINKED/);
    expect(holders('By owner')[0]).toMatch(/^No owner stated UNASSIGNED/);
  });

  it('states no share of a zero total, and says why', async () => {
    serveChanged((view) => {
      const { by_customer: customers, by_owner: owners } = view.concentration;
      for (const block of [customers.unweighted, owners.unweighted]) {
        Object.assign(block, {
          total: '0',
          holder_count: 0,
          top: [],
          cumulative: [],
          hhi: null,
          reason: 'NO_OPEN_EXPOSURE',
        });
      }
    });
    await openLoaded();

    const concentration = region('Concentration');
    expect(
      within(concentration).getAllByText('The total is zero, so nobody has a share of it.'),
    ).toHaveLength(2);
    expect(within(concentration).queryByRole('list')).toBeNull();
    expect(
      within(region('Technical details')).getAllByText('none, the total is zero'),
    ).toHaveLength(2);
  });
});

describe('the breakdowns', () => {
  it('by stage, by owner and by risk band', async () => {
    await openLoaded();

    expect(rowsOf('By stage')).toEqual([
      ['negotiation', '14', 'INR 31,187,137.10', 'INR 21,710,089.45'],
      ['qualification', '16', 'INR 42,255,440.00', 'INR 10,665,910.00'],
      ['won', '0', 'INR 0.00', 'INR 0.00'],
    ]);
    expect(rowsOf('By owner')).toContainEqual([
      'Nikhil PatelEMP-010',
      '12',
      'INR 43,424,922.45',
      'INR 19,613,917.20',
    ]);
    expect(rowsOf('By risk band')).toEqual([
      ['CRITICAL', '1', '1', 'INR 455,722.40', 'INR 410,150.50'],
      ['ELEVATED', '0', '0', 'INR 0.00', 'INR 0.00'],
      ['WATCH', '1', '1', 'INR 499,000.00', 'INR 149,700.00'],
      ['NONE', '21', '28', 'INR 72,487,854.70', 'INR 31,816,148.95'],
    ]);
  });

  it('by expected close, keeping the months without a deal', async () => {
    await openLoaded();

    const rows = rowsOf('By expected close');
    expect(rows).toHaveLength(12);
    expect(rows[0]).toEqual(['2026-09', '1', 'INR 4,200,000.00', 'INR 1,260,000.00']);
    expect(rows[11]).toEqual(['2027-08', '0', 'INR 0.00', 'INR 0.00']);
  });

  it('by currency, with the original amounts, the rate and the base amounts', async () => {
    await openLoaded();

    expect(rowsOf('By currency')).toEqual([
      ['EUR', '1', 'EUR 96,633.33', 'EUR 38,653.33', '100', 'INR 9,663,333.00', 'INR 3,865,333.00'],
      [
        'INR',
        '21',
        'INR 47,342,500.00',
        'INR 20,707,975.00',
        '1',
        'INR 47,342,500.00',
        'INR 20,707,975.00',
      ],
      [
        'USD',
        '8',
        'USD 193,373.46',
        'USD 91,796.37',
        '85',
        'INR 16,436,744.10',
        'INR 7,802,691.45',
      ],
    ]);
  });

  it('words a special row that holds a deal', async () => {
    serveChanged((view) => {
      bucketOf(view.by_expected_close, 'OVERDUE').deal_count = 2;
      bucketOf(view.by_owner, 'UNRESOLVED').deal_count = 1;
      bucketOf(view.by_risk_band, 'UNLINKED').deal_count = 1;
    });
    await openLoaded();

    expect(rowsOf('By expected close')[0]?.[0]).toBe('Expected before this dateOVERDUE');
    expect(rowsOf('By owner').at(-1)?.[0]).toBe('Stated owner is not in Layer 1UNRESOLVED');
    expect(rowsOf('By risk band').at(-1)?.[0]).toBe('No customer in Layer 1UNLINKED');
  });

  it('every table scrolls in its own box, which a keyboard can reach', async () => {
    await openLoaded();

    const boxes = screen.getAllByRole('region', { name: /, scrollable table$/ });
    expect(boxes).toHaveLength(7);
    for (const box of boxes) {
      expect(box).toHaveAttribute('tabindex', '0');
      expect(within(box).getByRole('table')).toBeInTheDocument();
    }
  });
});

describe('the open deals', () => {
  it('lists all thirty in the API’s order, each opening its record', async () => {
    await openLoaded();

    const rows = rowsOf('30 open deals');
    expect(rows).toHaveLength(30);
    expect(rows.map((row) => row[0])).toEqual(
      recordedView().view.open_deals.map((deal) => deal.id),
    );
    expect(rows[0]).toEqual([
      'DEAL-001',
      'Meridian TextilesCUST-007',
      'Vikram PillaiEMP-007',
      'negotiation',
      'USD 5,361.44',
      '90%',
      'INR 455,722.40',
      '2027-03-05',
    ]);

    await userEvent.click(within(region('Open deals')).getByRole('button', { name: 'DEAL-001' }));
    const dialog = await screen.findByRole('dialog', { name: 'deals DEAL-001' });
    expect(await within(dialog).findByText('5361.44')).toBeInTheDocument();
  });

  it('a deal without a value says what it does not state', async () => {
    serveChanged((view) => {
      view.deal_counts.open_unvalued = 1;
      Object.assign(view.open_deals[0] ?? {}, {
        state: 'OPEN_UNVALUED',
        stage: null,
        amount: null,
        currency: null,
        probability: null,
        expected_close_date: null,
        owner_source_id: null,
        owner: null,
        customer: null,
        native_weighted: null,
        base_unweighted: null,
        base_weighted: null,
      });
    });
    await openLoaded();

    expect(rowsOf('30 open deals')[0]).toEqual([
      'DEAL-001',
      'Not in Layer 1CUST-007',
      'None stated',
      'None stated',
      'No amount stated',
      'None stated',
      'No value',
      'None stated',
    ]);
    expect(
      screen.getByText('Open deals with no value: 1. They are listed here and are in no total.'),
    ).toBeInTheDocument();
    // The headline says so too: its totals leave that deal out.
    expect(
      within(region('Open pipeline')).getByText(
        'Open deals with no value, left out of these totals: 1.',
      ),
    ).toBeInTheDocument();
  });
});

describe("a customer's name opens the account (VS-03 plan §8)", () => {
  const accountLinks = (part: HTMLElement) =>
    within(part).queryAllByRole('link', { name: /^Open the account of / });
  const listOf = (name: string) => within(region('Concentration')).getByRole('list', { name });

  it('from each place that names a customer, in this view and at this date', async () => {
    const { router } = await openLoaded();

    const account = (customer: string) =>
      `/classic/agents/account?as_of=${ASSESSED}&customer=${customer}`;
    for (const section of [region('At-risk customers with open deals'), region('Open deals')]) {
      const link = within(section).getByRole('link', {
        name: 'Open the account of Meridian Textiles',
      });
      expect(link).toHaveTextContent(/^Meridian Textiles$/);
      expect(link).toHaveAttribute('href', account('CUST-007'));
    }
    expect(
      accountLinks(listOf('By customer')).map((link) => [
        link.textContent,
        link.getAttribute('href'),
      ]),
    ).toEqual([
      ['Cedarline Motors', account('CUST-042')],
      ['Unity Pharma', account('CUST-015')],
      ['Quantix Health', account('CUST-037')],
      ['Trident Energy', account('CUST-010')],
      ['Bluepeak Pharma', account('CUST-049')],
    ]);

    await userEvent.click(accountLinks(listOf('By customer'))[0] as HTMLElement);
    expect(router.state.location.pathname).toBe('/classic/agents/account');
    expect(router.state.location.search).toBe(`?as_of=${ASSESSED}&customer=CUST-042`);
  });

  it('for every customer listed, and for no owner', async () => {
    await openLoaded();

    expect(accountLinks(region('At-risk customers with open deals'))).toHaveLength(2);
    expect(accountLinks(region('Open deals'))).toHaveLength(30);
    expect(within(listOf('By owner')).queryByRole('link')).toBeNull();
    expect(within(region('Breakdowns')).queryByRole('link')).toBeNull();
  });

  it('while the id beside it still opens the record', async () => {
    await openLoaded();

    const atRisk = region('At-risk customers with open deals');
    await userEvent.click(within(atRisk).getByRole('button', { name: 'CUST-007' }));
    const dialog = await screen.findByRole('dialog', { name: 'customers CUST-007' });
    expect(await within(dialog).findByText('Meridian Textiles')).toBeInTheDocument();
  });

  it('never for a bucket that is no customer, or for a customer not in Layer 1', async () => {
    const { items, ...page } = recordedEntities<{ items: { source_id: string }[] }>('customers');
    server.use(
      http.get('*/api/v1/entities/customers', () =>
        HttpResponse.json({
          ...page,
          items: items.filter((customer) => customer.source_id !== 'CUST-036'),
        }),
      ),
    );
    serveChanged((view) => {
      const [holder] = view.concentration.by_customer.unweighted.top;
      Object.assign(holder ?? {}, { key: 'UNLINKED', pseudo: true });
      Object.assign(view.open_deals[0] ?? {}, { customer: null });
    });
    await openLoaded();

    expect(accountLinks(listOf('By customer'))).toHaveLength(4);
    expect(holders('By customer')[0]).toMatch(/^No customer in Layer 1 UNLINKED/);

    expect(rowsOf('30 open deals')[0]?.[1]).toBe('Not in Layer 1CUST-007');
    expect(
      within(region('Open deals')).queryByRole('link', {
        name: 'Open the account of Meridian Textiles',
      }),
    ).toBeNull();

    const atRisk = region('At-risk customers with open deals');
    expect(rowsOf('Customers at WATCH or above')[1]?.[0]).toBe('Name not in Layer 1CUST-036');
    expect(accountLinks(atRisk)).toHaveLength(1);
    expect(within(atRisk).getByRole('button', { name: 'CUST-036' })).toBeInTheDocument();
  });
});

describe('what the view cannot say, and the technical details', () => {
  it('shows the nine limitations word for word', async () => {
    await openLoaded();

    const list = within(region('What this view cannot say')).getByRole('list', {
      name: 'Limitations',
    });
    const texts = within(list)
      .getAllByRole('listitem')
      .map((item) => item.textContent);
    expect(texts).toHaveLength(9);
    expect(texts).toEqual(recordedView().limitation_texts.map((item) => item.text));
    expect(screen.getByText('The API states none for this view.')).toBeInTheDocument();
  });

  it('shows the data-quality notes, on a deal or on the whole view', async () => {
    serveChanged((view) => {
      view.data_quality.push({
        code: 'OWNER_KEY_UNRESOLVED',
        entity: 'deals',
        id: 'DEAL-002',
        fields: ['owner_source_id'],
        key: 'gone',
      });
    }, UNASSESSED);
    await openLoaded(`?as_of=${UNASSESSED}`);

    const notes = within(screen.getByRole('list', { name: 'Data-quality notes' }))
      .getAllByRole('listitem')
      .map((item) => item.textContent);
    expect(notes).toEqual([
      'NO_ASSESSMENT_FOR_SCOPEthe whole view',
      'OWNER_KEY_UNRESOLVEDDEAL-002owner_source_idkey gone',
    ]);
  });

  it('shows the hash, the rate set, the versions and the HHI figures', async () => {
    await openLoaded();

    const technical = within(region('Technical details'));
    const { view, view_hash: viewHash } = recordedView();
    for (const text of [
      viewHash,
      view.scope.layer1_fingerprint,
      view.fx.rate_set_digest,
      view.fx.source_note,
      '1, stated for 2026-10-01',
      '1 USD = INR 85',
      '1 EUR = INR 100',
      'view 1, pipeline 1, rules 1, linker 1',
      '0.135',
      '0.1369',
      '0.4275',
      '0.4505',
    ]) {
      expect(technical.getByText(text)).toBeInTheDocument();
    }
  });

  it('shows the API call of every request', async () => {
    await openLoaded();

    const calls = rowsOf('Requests behind this panel').map((row) => row[0]);
    expect(calls).toEqual([
      'GET /api/v1/pipeline/view?as_of=2026-09-18&source_system=csv_demo',
      'GET /api/v1/entities/customers?limit=500&offset=0',
      'GET /api/v1/entities/employees?limit=500&offset=0',
    ]);
  });
});

describe('when there is no normal answer (plan §2)', () => {
  it('Auto before a run asks for a date, and sends no request for the view', async () => {
    let asked = 0;
    server.use(
      http.get(VIEW_ROUTE, () => {
        asked += 1;
        return HttpResponse.json(recordedView());
      }),
    );
    open('?as_of=auto');

    expect(await screen.findByText(AUTO_UNRESOLVED)).toBeInTheDocument();
    await screen.findByText('(2 requests)');
    expect(asked).toBe(0);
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
    await openLoaded('?as_of=auto');

    expect(within(region('Open pipeline')).getByText(UNASSESSED)).toBeInTheDocument();
  });

  it.each([VIEW_ROUTE, '*/api/v1/entities/customers', '*/api/v1/entities/employees'])(
    'shows no figure while %s is loading',
    async (route) => {
      server.use(http.get(route, hang));
      open();

      expect(await screen.findByText('(2 requests)')).toBeInTheDocument();
      expect(screen.getByText('Loading the open pipeline…')).toBeInTheDocument();
      expect(screen.queryByText(/INR/)).toBeNull();
    },
  );

  it('an error shows its request id, and Retry loads the panel', async () => {
    const user = userEvent.setup();
    server.use(
      http.get(VIEW_ROUTE, () => refuse(422, 'INVALID_REQUEST', [], 'rid-pipeline'), {
        once: true,
      }),
    );
    open();

    expect(await screen.findByRole('alert')).toHaveTextContent('rid-pipeline');
    expect(screen.queryByText(/INR/)).toBeNull();
    // The refused request is listed too.
    await waitFor(() => expect(rowsOf('Requests behind this panel')).toHaveLength(3));
    expect(rowsOf('Requests behind this panel')[0]?.slice(1, 2)).toEqual(['422']);

    await user.click(screen.getByRole('button', { name: 'Retry' }));
    expect(await screen.findByRole('region', { name: 'Open pipeline' })).toBeInTheDocument();
  });

  it('a name list that fails is an error too, never a panel without names', async () => {
    server.use(
      http.get('*/api/v1/entities/employees', () =>
        refuse(422, 'INVALID_REQUEST', [], 'rid-employees'),
      ),
    );
    open();

    expect(await screen.findByRole('alert')).toHaveTextContent('rid-employees');
    expect(screen.queryByText(/INR/)).toBeNull();
  });

  // The demo data cannot produce a 409, so this body is hand-written in the API's error format
  // (`get_pipeline_view` in app/api/v1/pipeline.py).
  it('a currency without a rate is named, with the rate set and the request id', async () => {
    server.use(
      http.get(VIEW_ROUTE, () =>
        refuse(
          409,
          'FX_RATE_MISSING',
          { currencies: ['CHF', 'JPY'], rate_set_version: '1' },
          'rid-rate',
        ),
      ),
    );
    open();

    expect(
      await screen.findByText('No figure can be shown: rate set 1 holds no rate for CHF, JPY.'),
    ).toBeInTheDocument();
    expect(screen.getByRole('alert')).toHaveTextContent('FX_RATE_MISSING');
    expect(screen.getByRole('alert')).toHaveTextContent('rid-rate');
    expect(screen.getByRole('button', { name: 'Retry' })).toBeInTheDocument();
    expect(screen.queryByRole('region', { name: 'Open pipeline' })).toBeNull();
  });

  it('no open deal: the closed count, and the limitations still', async () => {
    serveChanged((view) => {
      Object.assign(view.deal_counts, { total: 14, open: 0, open_valued: 0 });
      view.open_deals = [];
    });
    open();

    expect(await screen.findByText(COPY.pipelineNoOpenDeals)).toBeInTheDocument();
    expect(screen.getByText('Closed deals at 2026-09-18: 14.')).toBeInTheDocument();
    expect(
      within(screen.getByRole('list', { name: 'Limitations' })).getAllByRole('listitem'),
    ).toHaveLength(9);
    expect(region('Technical details')).toBeInTheDocument();
    expect(screen.queryByRole('region', { name: 'Open pipeline' })).toBeNull();
  });
});
