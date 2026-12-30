/**
 * The office page (spec §8.1–§8.5, §9, §10, §11): its model from the recorded fixtures, the staff
 * directory, the panels as drawers and the brief overlay, the view and pixel switches, the camera
 * controls, the evidence highlight and the WebGL fallback (§9.11).
 *
 * jsdom has no WebGL, so the 3D world is replaced by a stub that records the props the page hands
 * it, and the WebGL probe is controlled by the test. The e2e tests draw the real world.
 */

import { act, fireEvent, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { queryKeys } from '@/api/queries';
import type { PipelineViewResponse } from '@/api/schemas/pipeline';
import { COPY, fill, ROLE_LINES } from '@/copy';
import { startLive } from '@/data/shows';
import { CEREMONY_MS, HIRED } from '@/domain/hiring';
import { NEW_HIRES } from '@/domain/roster';
import { hiredKey } from '@/lib/storage';
import { HIGHLIGHT_MS } from '@/office/OfficePage';
import { ACCOUNT_CAPTION, PIPELINE_CAPTION } from '@/office/useOfficeModel';
import type { WorldProps } from '@/office/worldTypes';
import { useCamera } from '@/state/camera';
import { useDirector } from '@/state/director';
import { useHiring } from '@/state/hiring';
import { useSession } from '@/state/session';
import { useTour } from '@/state/tour';

import { briefBodies, briefId, flowExchange, hang, refuse } from '../support/api';
import { recordedBody } from '../support/fixtures';
import { renderRoute } from '../support/render';
import { answer, server } from '../support/server';

const stub = vi.hoisted(() => ({
  webgl: true,
  fail: false,
  props: null as WorldProps | null,
  /** Who cheers under a "NEW HIRE!" sign, each time that changed from one render to the next. */
  welcomes: [] as string[],
}));

vi.mock('@/lib/webgl', () => ({ canCreateWebGL: () => stub.webgl }));

vi.mock('@/world/Office', async () => {
  const { createElement } = await import('react');
  return {
    default: (props: WorldProps) => {
      stub.props = props;
      const welcomed = props.agents.filter((world) => world.welcome).map((world) => world.agent.id);
      if (welcomed.join(' ') !== (stub.welcomes.at(-1) ?? ''))
        stub.welcomes.push(welcomed.join(' '));
      if (stub.fail) throw new Error('WebGL could not start');
      return createElement('div', { 'data-testid': 'world' });
    },
  };
});

beforeEach(() => {
  stub.webgl = true;
  stub.fail = false;
  stub.props = null;
  stub.welcomes = [];
});

afterEach(() => {
  vi.useRealTimers();
});

function props(): WorldProps {
  if (stub.props === null) throw new Error('the world has not rendered');
  return stub.props;
}

async function openOffice(path = '/') {
  const view = renderRoute(path);
  await screen.findByTestId('world');
  return view;
}

function directory() {
  return screen.getByRole('navigation', { name: 'Staff directory' });
}

function office() {
  return screen.getByTestId('office');
}

function wallScreen() {
  return screen.getByRole('region', { name: "PIPELINE_AGENT's wall screen", hidden: true });
}

const detail = recordedBody<{ customer_source_id: string; signals: Record<string, unknown> }>(
  'assessment-details.json',
  'GET',
  `/api/v1/risk/assessments/${briefBodies()[0]?.assessment_id ?? ''}`,
);

describe('the office at / (D-F-6, §9.2)', () => {
  it('is the home screen: the world, the staff directory and the view controls', async () => {
    const { router } = await openOffice('/?as_of=2026-09-18');

    expect(router.state.location.pathname).toBe('/');
    expect(screen.getByRole('region', { name: '3D office' })).toBeInTheDocument();
    expect(screen.getByRole('toolbar', { name: 'View controls' })).toBeInTheDocument();
    const links = within(directory()).getAllByRole('link');
    expect(links[0]).toHaveTextContent('CEO inbox');
    expect(links[0]).toHaveAttribute('href', '/?as_of=2026-09-18&inbox=1');
    expect(within(directory()).getByText(COPY.aboutAgents)).toBeInTheDocument();
    await within(directory()).findByText('REST_MOCK_AGENT');
    expect(within(directory()).getAllByRole('link')).toHaveLength(15);
    expect(within(directory()).getByRole('link', { name: /^ACCOUNT_AGENT/ })).toHaveAttribute(
      'href',
      '/?as_of=2026-09-18&agent=account',
    );
  });

  it.each([
    ['pipeline', 'PIPELINE_AGENT', 'Pipeline Room'],
    ['account', 'ACCOUNT_AGENT', 'Account 360'],
    ['finance', 'FINANCE_AGENT', 'War Room'],
  ])("names %s's room in the directory and in its panel's title", async (id, tag, room) => {
    await openOffice(`/?as_of=2026-09-18&agent=${id}`);

    const entry = document.querySelector(`a[data-agent="${id}"]`);
    expect(entry).toHaveTextContent(`${tag}, ${room}`);
    const drawer = await screen.findByRole('dialog', { name: `${room} · ${tag}` });
    expect(within(drawer).getByRole('heading', { level: 1 })).toHaveTextContent(`${room} ${tag}`);
  });

  it('names no room with an agent whose room has no panel of its own', async () => {
    await openOffice('/?as_of=2026-09-18&agent=memory');

    expect(await screen.findByRole('dialog', { name: 'MEMORY' })).toBeInTheDocument();
    expect(document.querySelector('a[data-agent="memory"]')).not.toHaveTextContent('Data Dock');
  });

  it("hands the world every agent's state, from the requests behind its panel", async () => {
    await openOffice();

    await waitFor(() => expect(props().agents).toHaveLength(14));
    await waitFor(() =>
      expect(
        Object.fromEntries(props().agents.map((world) => [world.agent.id, world.detail])),
      ).toEqual({
        csv_demo: 'Idle',
        odoo_mock: 'Its source reports unhealthy.',
        rest_mock: 'Its source reports unhealthy.',
        memory: 'Idle',
        linker: 'Idle',
        signals: 'Idle',
        sales: 'Idle',
        support: 'Idle',
        reconciler: 'Idle',
        'brief-writer': 'Idle',
        pipeline: 'Idle',
        account: 'Idle',
        finance: 'Idle',
        ceo: '3 briefs await your decision',
      }),
    );
    const states = Object.fromEntries(props().agents.map((world) => [world.agent.id, world.state]));
    expect(states).toMatchObject({ odoo_mock: 'ERROR', ceo: 'WAITING', linker: 'IDLE' });
    expect(props().agents.find((world) => world.agent.id === 'ceo')?.bubble).toBe('waiting');
    expect(props().agents.some((world) => world.state === 'WORKING')).toBe(false);

    const entry = within(directory()).getByRole('link', { name: /ODOO_MOCK_AGENT/ });
    expect(entry).toHaveTextContent('Its source reports unhealthy.');
    expect(entry.querySelector('[data-bulb="error"]')).toHaveTextContent('!');
  });

  it("draws SIGNALS_AGENT's board and the tray from the selected brief, and mirrors them in text", async () => {
    await openOffice();

    await waitFor(() => expect(props().board.kind).toBe('ready'));
    const board = props().board;
    if (board.kind !== 'ready') throw new Error('the board is not ready');
    expect(board.board.title).toBe(`SIGNALS ${detail.customer_source_id}`);
    expect(board.board.footer).toBe('BAND CRITICAL');
    expect(props().trayCount).toBe(3);
    expect(props().notes).toEqual([]);

    const mirror = screen.getByRole('region', { name: "SIGNALS_AGENT's board" });
    expect(within(mirror).getByText(`SIGNALS ${detail.customer_source_id}`)).toBeInTheDocument();
    expect(
      within(mirror).getByText(
        `S1 open_ticket_count: ${String(detail.signals['open_ticket_count'])}`,
      ),
    ).toBeInTheDocument();
    expect(within(mirror).getAllByRole('listitem')).toHaveLength(14);
    expect(
      within(screen.getByRole('region', { name: "The CEO's corkboard" })).getByText(
        'No decision is pinned for the selected brief.',
      ),
    ).toBeInTheDocument();
  });

  it('pins one note per decision on the selected brief', async () => {
    const chain = flowExchange(
      (item) => item.method === 'GET' && item.path.endsWith(`/${briefId(0)}/decisions`),
    );
    server.use(
      http.get(`*/api/v1/risk/briefs/${briefId(0)}/decisions`, () => answer(chain, 'rid-chain')),
    );
    await openOffice();

    await waitFor(() =>
      expect(props().notes).toEqual([
        { ordinal: 1, decision: 'APPROVED' },
        { ordinal: 2, decision: 'REJECTED' },
      ]),
    );
    const corkboard = screen.getByRole('region', { name: "The CEO's corkboard" });
    expect(within(corkboard).getByText('Decision 2: REJECTED')).toBeInTheDocument();
  });

  it('shows the loading bubble while the data loads, and ERROR when a request fails', async () => {
    server.use(
      http.get('*/api/v1/health', () => refuse(404, 'NOT_FOUND', null, 'rid-down')),
      http.get('*/api/v1/risk/assessments', hang),
    );
    await openOffice();

    await waitFor(() => {
      const memory = props().agents.find((world) => world.agent.id === 'memory');
      expect(memory?.state).toBe('ERROR');
    });
    const linker = props().agents.find((world) => world.agent.id === 'linker');
    expect(linker).toMatchObject({ state: 'IDLE', bubble: 'loading' });
    expect(props().board).toEqual({ kind: 'loading' });
    expect(props().trayCount).toBeNull();
    const memory = props().agents.find((world) => world.agent.id === 'memory');
    expect(memory?.detail).toContain('NOT_FOUND');
    expect(screen.getByRole('region', { name: "SIGNALS_AGENT's board" })).toHaveTextContent(
      'The board is loading.',
    );
  });

  it('says the board is blank when there is no brief, and when its assessment fails', async () => {
    server.use(
      http.get(`*/api/v1/risk/assessments/:id`, () => refuse(404, 'ASSESSMENT_NOT_FOUND')),
    );
    const { unmount } = await openOffice();
    await waitFor(() => expect(props().board).toEqual({ kind: 'error' }));
    expect(screen.getByRole('region', { name: "SIGNALS_AGENT's board" })).toHaveTextContent(
      'its assessment could not be read',
    );
    unmount();

    server.use(
      http.get('*/api/v1/risk/assessments', () =>
        HttpResponse.json({ items: [], total: 0, limit: 500, offset: 0 }),
      ),
    );
    await openOffice('/?as_of=2026-01-01');
    await waitFor(() => expect(props().board).toEqual({ kind: 'empty' }));
    expect(props().trayCount).toBe(0);
    expect(props().agents.find((world) => world.agent.id === 'ceo')?.detail).toBe('Idle');
  });
});

describe("PIPELINE_AGENT's state (§9.4)", () => {
  const pipeline = () => props().agents.find((world) => world.agent.id === 'pipeline');

  /** Count the pipeline requests by their date, answering as recorded. */
  function watchPipeline() {
    const dates: (string | null)[] = [];
    server.use(
      http.get('*/api/v1/pipeline/view', ({ request }) => {
        dates.push(new URL(request.url).searchParams.get('as_of'));
        return undefined;
      }),
    );
    return dates;
  }

  it('works at its desk only while its own request is in flight, then is idle', async () => {
    let release: () => void = () => undefined;
    const gate = new Promise<void>((done) => {
      release = done;
    });
    server.use(
      http.get('*/api/v1/pipeline/view', async () => {
        await gate;
        return undefined;
      }),
    );
    await openOffice('/?as_of=2026-09-19');

    // Everything else has loaded; its own request is still in flight.
    await waitFor(() =>
      expect(props().agents.find((world) => world.agent.id === 'memory')?.bubble).toBeNull(),
    );
    expect(pipeline()).toMatchObject({
      state: 'WORKING',
      detail: `Working: ${PIPELINE_CAPTION}`,
      cue: { place: { kind: 'desk' }, caption: PIPELINE_CAPTION, arriveBy: null },
    });
    expect(props().agents.filter((world) => world.state === 'WORKING')).toHaveLength(1);
    expect(props().pipelineScreen).toEqual({ kind: 'loading' });
    release();
    await waitFor(() =>
      expect(pipeline()).toMatchObject({ state: 'IDLE', bubble: null, detail: 'Idle' }),
    );
    expect(pipeline()?.cue).toBeUndefined();
  });

  it('works again while its view is read again, and its screen keeps the last figures', async () => {
    const { client } = await openOffice('/?as_of=2026-09-18');
    await waitFor(() => expect(pipeline()?.detail).toBe('Idle'));
    server.use(http.get('*/api/v1/pipeline/view', hang));

    act(() => void client.invalidateQueries({ queryKey: queryKeys.pipelineViews }));

    await waitFor(() => expect(pipeline()?.state).toBe('WORKING'));
    expect(props().pipelineScreen.kind).toBe('ready');
  });

  it('asks for the date in the top bar', async () => {
    const dates = watchPipeline();
    await openOffice('/?as_of=2026-09-19');

    await waitFor(() => expect(dates).toEqual(['2026-09-19']));
  });

  it('is in ERROR with the reason when its request fails, and leaves the others alone', async () => {
    server.use(http.get('*/api/v1/pipeline/view', () => refuse(409, 'FX_RATE_MISSING')));
    await openOffice('/?as_of=2026-09-18');

    await waitFor(() => expect(pipeline()).toMatchObject({ state: 'ERROR', bubble: null }));
    expect(pipeline()?.detail).toContain('FX_RATE_MISSING');
    expect(props().pipelineScreen).toEqual({ kind: 'error' });
    expect(wallScreen()).toHaveTextContent('its pipeline could not be read');
    const entry = within(directory()).getByRole('link', { name: /^PIPELINE_AGENT/ });
    expect(entry.querySelector('[data-bulb="error"]')).toHaveTextContent('!');
    await waitFor(() =>
      expect(props().agents.find((world) => world.agent.id === 'linker')?.detail).toBe('Idle'),
    );
  });

  it('is idle under Auto until a run resolves a date, and asks for nothing', async () => {
    const dates = watchPipeline();
    await openOffice('/?as_of=auto');

    await waitFor(() =>
      expect(props().agents.find((world) => world.agent.id === 'memory')?.bubble).toBeNull(),
    );
    expect(pipeline()).toMatchObject({ state: 'IDLE', bubble: null, detail: 'Idle' });
    expect(props().pipelineScreen).toEqual({ kind: 'undated' });
    expect(wallScreen()).toHaveTextContent('Auto has no date until an assessment runs.');
    expect(dates).toEqual([]);

    act(() =>
      useSession.getState().setLastRun({
        requested: { kind: 'auto' },
        asOf: '2026-09-19',
        status: 200,
        assessmentIds: [],
        briefCount: 0,
        createdCount: 0,
      }),
    );
    await waitFor(() => expect(dates).toEqual(['2026-09-19']));
  });
});

describe("ACCOUNT_AGENT's state (§9.4, VS-03 plan §8)", () => {
  const account = () => props().agents.find((world) => world.agent.id === 'account');
  const panel = '/?as_of=2026-09-18&agent=account';

  /** List the customers whose account is asked for, answering as recorded. */
  function watchAccounts() {
    const asked: unknown[] = [];
    server.use(
      http.get('*/api/v1/accounts/:id', ({ params }) => {
        asked.push(params['id']);
        return undefined;
      }),
    );
    return asked;
  }

  it('is idle until a customer is chosen, and the office itself asks for no account', async () => {
    const asked = watchAccounts();
    // A customer left in the address opens no account while its panel is closed.
    const { client } = await openOffice('/?as_of=2026-09-18&customer=CUST-007');
    await waitFor(() => expect(client.isFetching()).toBe(0));
    expect(account()).toMatchObject({ state: 'IDLE', bubble: null, detail: 'Idle' });
    expect(account()?.cue).toBeUndefined();

    act(() => props().onOpenAgent('linker'));
    await screen.findByRole('dialog', { name: 'LINKER_AGENT' });
    await waitFor(() => expect(client.isFetching()).toBe(0));
    expect(asked).toEqual([]);
    expect(client.getQueryCache().findAll({ queryKey: queryKeys.accounts })).toEqual([]);
  });

  it('is idle in its open panel with no customer, and under Auto with no date', async () => {
    const asked = watchAccounts();
    const { client, unmount } = await openOffice(panel);
    await screen.findByText(COPY.accountChoose);
    await waitFor(() => expect(client.isFetching()).toBe(0));
    expect(account()).toMatchObject({ state: 'IDLE', bubble: null, detail: 'Idle' });
    unmount();

    const auto = await openOffice('/?as_of=auto&agent=account&customer=CUST-007');
    await screen.findByRole('combobox', { name: 'Customer' });
    await waitFor(() => expect(auto.client.isFetching()).toBe(0));
    expect(account()).toMatchObject({ state: 'IDLE', bubble: null, detail: 'Idle' });
    expect(asked).toEqual([]);
  });

  it('works at its desk only while its panel reads an account, then is idle', async () => {
    let release: () => void = () => undefined;
    const gate = new Promise<void>((done) => {
      release = done;
    });
    const asked: unknown[] = [];
    server.use(
      http.get('*/api/v1/accounts/:id', async ({ params }) => {
        asked.push(params['id']);
        await gate;
        return undefined;
      }),
    );
    await openOffice(`${panel}&customer=CUST-007`);

    // Everything else has loaded; its own request is still in flight.
    await waitFor(() =>
      expect(
        props()
          .agents.filter((world) => world.state === 'WORKING')
          .map((world) => world.agent.id),
      ).toEqual(['account']),
    );
    expect(account()).toMatchObject({
      detail: `Working: ${ACCOUNT_CAPTION}`,
      cue: { place: { kind: 'desk' }, caption: ACCOUNT_CAPTION, arriveBy: null },
    });
    release();
    await waitFor(() =>
      expect(account()).toMatchObject({ state: 'IDLE', bubble: null, detail: 'Idle' }),
    );
    expect(account()?.cue).toBeUndefined();
    expect(await screen.findByRole('region', { name: 'At a glance' })).toBeInTheDocument();
    // The panel's one request: the office watched it and sent none of its own.
    expect(asked).toEqual(['CUST-007']);
  });

  it('works again for the next customer, and while the same account is read again', async () => {
    const { client } = await openOffice(`${panel}&customer=CUST-007`);
    await screen.findByRole('region', { name: 'At a glance' });
    expect(account()?.state).toBe('IDLE');
    server.use(http.get('*/api/v1/accounts/:id', hang));

    act(() => void client.invalidateQueries({ queryKey: queryKeys.accounts }));
    await waitFor(() => expect(account()?.state).toBe('WORKING'));
    act(() => void client.cancelQueries({ queryKey: queryKeys.accounts }));
    await waitFor(() => expect(account()?.state).toBe('IDLE'));

    await userEvent.selectOptions(screen.getByRole('combobox', { name: 'Customer' }), 'CUST-015');
    await waitFor(() => expect(account()?.state).toBe('WORKING'));
  });

  it('is in ERROR with the reason while its panel shows an account that could not be read', async () => {
    const { client } = await openOffice(`${panel}&customer=CUST-999`);

    await waitFor(() => expect(account()).toMatchObject({ state: 'ERROR', bubble: null }));
    expect(account()?.detail).toContain('CUSTOMER_NOT_FOUND');
    expect(account()?.cue).toBeUndefined();
    const entry = screen.getByRole('link', { name: /ACCOUNT_AGENT/, hidden: true });
    expect(entry.querySelector('[data-bulb="error"]')).toHaveTextContent('!');
    await waitFor(() =>
      expect(props().agents.find((world) => world.agent.id === 'linker')?.detail).toBe('Idle'),
    );

    // Closed, the failure is still in the cache, but it is no longer the agent's state.
    await userEvent.keyboard('{Escape}');
    await waitFor(() => expect(account()).toMatchObject({ state: 'IDLE', detail: 'Idle' }));
    const failed = queryKeys.account('CUST-999', '2026-09-18');
    expect(client.getQueryState(failed)?.status).toBe('error');
  });

  it('leaves the failure behind when the reader chooses another customer', async () => {
    const { client } = await openOffice(`${panel}&customer=CUST-999`);
    await waitFor(() => expect(account()?.state).toBe('ERROR'));

    const picker = screen.getByRole('combobox', { name: 'Customer' });
    await within(picker).findByRole('option', { name: /CUST-007/ });
    await userEvent.selectOptions(picker, 'CUST-007');

    await screen.findByRole('region', { name: 'At a glance' });
    expect(account()).toMatchObject({ state: 'IDLE', detail: 'Idle' });
    const failed = queryKeys.account('CUST-999', '2026-09-18');
    expect(client.getQueryState(failed)?.status).toBe('error');
  });
});

describe("PIPELINE_AGENT's wall screen (pipeline screen plan §4)", () => {
  it("shows the view's own totals and counts, and mirrors them with both notices whole", async () => {
    await openOffice('/?as_of=2026-09-18');

    await waitFor(() => expect(props().pipelineScreen.kind).toBe('ready'));
    const { pipelineScreen } = props();
    if (pipelineScreen.kind !== 'ready') throw new Error('the screen is not ready');
    const { view } = recordedBody<PipelineViewResponse>(
      'pipeline.json',
      'GET',
      '/api/v1/pipeline/view?as_of=2026-09-18&source_system=csv_demo',
    );
    const { screen: shown } = pipelineScreen;
    expect(shown.title).toBe('PIPELINE 2026-09-18');
    expect(shown.footer).toBe('ILLUSTRATIVE RATES');
    expect(shown.rows.map((row) => row.value.replace(/[A-Z ,]/g, ''))).toEqual([
      expect.stringContaining(view.open_pipeline.base.unweighted),
      expect.stringContaining(view.open_pipeline.base.weighted),
      `${view.deal_counts.open}of${view.deal_counts.total}`,
    ]);

    for (const { label, value } of shown.rows)
      expect(within(wallScreen()).getByText(`${label}: ${value}`)).toBeInTheDocument();
    const { base_currency: currency, rate_as_of_date: date } = view.fx;
    expect(wallScreen()).toHaveTextContent(fill(COPY.pipelineRates, { currency, date }));
    expect(wallScreen()).toHaveTextContent(COPY.pipelineWeighted);
  });
});

describe('the "NEW HIRE!" ceremony (§9.13, D-F-4)', () => {
  const pipeline = () => props().agents.find((world) => world.agent.id === 'pipeline');
  const welcome = () => screen.queryByRole('status', { name: 'New hire', hidden: true });
  const met = () => window.localStorage.getItem('aiceohq.hired.pipeline');

  beforeEach(() => window.localStorage.removeItem('aiceohq.hired.pipeline'));
  afterEach(() => vi.unstubAllGlobals());

  /** The office with its data loaded, before the world's first frame. */
  async function arrive(path = '/?as_of=2026-09-18') {
    const view = await openOffice(path);
    await waitFor(() => expect(props().pipelineScreen.kind).toBe('ready'));
    return view;
  }

  it('waits at its desk, is welcomed once the world has drawn, and goes on its break', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const { unmount } = await arrive();
    expect(pipeline()).toMatchObject({
      state: 'IDLE',
      detail: 'Idle, at the desk',
      cue: { place: { kind: 'desk' }, cheer: false, caption: null },
    });
    expect(welcome()).toBeNull();
    expect(met()).toBeNull();

    act(() => props().onReady());
    expect(welcome()).toHaveTextContent('NEW HIRE! PIPELINE_AGENT joins the Pipeline Room');
    // It cheers under its sign, and is still idle: nothing glows without work (§9.4).
    expect(pipeline()).toMatchObject({ state: 'IDLE', welcome: true, cue: { cheer: true } });
    expect(met()).toBe('yes');

    act(() => {
      vi.advanceTimersByTime(CEREMONY_MS);
    });
    expect(welcome()).toBeNull();
    expect(pipeline()?.cue).toBeUndefined();
    expect(pipeline()?.welcome).toBeUndefined();

    unmount();
    await arrive();
    act(() => props().onReady());
    expect(welcome()).toBeNull();
    expect(pipeline()?.cue).toBeUndefined();
  });

  it('ends when its banner is closed', async () => {
    await arrive();
    act(() => props().onReady());
    await userEvent.click(screen.getByRole('button', { name: 'Close the welcome' }));
    expect(welcome()).toBeNull();
    expect(pipeline()?.cue).toBeUndefined();
  });

  it('waits behind an open panel, and ends at once when one opens', async () => {
    await arrive('/?as_of=2026-09-18&agent=memory');
    act(() => props().onReady());
    expect(welcome()).toBeNull();
    expect(met()).toBeNull();

    await userEvent.keyboard('{Escape}');
    await waitFor(() => expect(welcome()).not.toBeNull());

    act(() => props().onOpenAgent('pipeline'));
    expect(welcome()).toBeNull();
    await userEvent.keyboard('{Escape}');
    expect(welcome()).toBeNull();
  });

  it('waits for the tour and for a show', async () => {
    await arrive();
    act(() => useTour.getState().start());
    act(() => props().onReady());
    expect(welcome()).toBeNull();
    act(() => {
      startLive('assessment', ['memory']);
      useTour.getState().close();
    });
    expect(welcome()).toBeNull();
    act(() => useDirector.getState().end());
    expect(welcome()).not.toBeNull();
  });

  it('is skipped with still, and under reduced motion, and stays unseen', async () => {
    const { unmount } = await arrive('/?as_of=2026-09-18&still=1');
    act(() => props().onReady());
    expect(welcome()).toBeNull();
    expect(pipeline()?.cue).toBeUndefined();
    unmount();

    vi.stubGlobal('matchMedia', (query: string) => ({
      // A wide window whose reader asks for reduced motion.
      matches: true,
      media: query,
      addEventListener: () => undefined,
      removeEventListener: () => undefined,
    }));
    await arrive();
    expect(props().reducedMotion).toBe(true);
    act(() => props().onReady());
    expect(welcome()).toBeNull();
    expect(pipeline()?.cue).toBeUndefined();
    expect(met()).toBeNull();
  });

  it('plays once per page load when storage is unavailable', async () => {
    vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => {
      throw new Error('storage is off');
    });
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new Error('storage is off');
    });
    try {
      const { unmount } = renderRoute('/?as_of=2026-09-18&inbox=1');
      await screen.findByTestId('world');
      act(() => props().onReady());
      act(() => useTour.setState({ open: false }));
      await userEvent.keyboard('{Escape}');
      await waitFor(() => expect(welcome()).toHaveTextContent('PIPELINE_AGENT'));
      // Leaving the office ends it, and it does not start again on the way back: the next one does.
      unmount();
      expect(useHiring.getState()).toMatchObject({ playing: false, agentId: 'account' });
      const back = await openOffice('/?as_of=2026-09-18&inbox=1');
      act(() => props().onReady());
      await userEvent.keyboard('{Escape}');
      await waitFor(() => expect(welcome()).toHaveTextContent('ACCOUNT_AGENT'));
      // Met on this page load, though nothing remembers it: PIPELINE_AGENT waits for no second turn.
      expect(pipeline()?.cue).toBeUndefined();
      back.unmount();
      expect(useHiring.getState()).toMatchObject({ playing: false, agentId: 'finance' });
      const third = await openOffice('/?as_of=2026-09-18&inbox=1');
      act(() => props().onReady());
      await userEvent.keyboard('{Escape}');
      await waitFor(() => expect(welcome()).toHaveTextContent('FINANCE_AGENT'));
      third.unmount();
      expect(useHiring.getState()).toMatchObject({ playing: false, agentId: null });
      await openOffice('/?as_of=2026-09-18&inbox=1');
      expect(useHiring.getState().agentId).toBeNull();
      expect(stub.welcomes).toEqual(['pipeline', '', 'account', '', 'finance', '']);
    } finally {
      vi.restoreAllMocks();
    }
  });
});

describe('three new hires in one browser (§9.13)', () => {
  const hire = (id: string) => props().agents.find((world) => world.agent.id === id);
  const banner = () => screen.queryByRole('status', { name: 'New hire', hidden: true });
  const met = () => NEW_HIRES.filter((id) => window.localStorage.getItem(hiredKey(id)) === HIRED);
  /** Idle at its desk until its turn comes. */
  const WAITING = {
    state: 'IDLE',
    detail: 'Idle, at the desk',
    cue: { place: { kind: 'desk' }, cheer: false, caption: null },
  };

  beforeEach(() => {
    for (const id of NEW_HIRES) window.localStorage.removeItem(hiredKey(id));
  });
  afterEach(() => vi.unstubAllGlobals());

  /** The office with its data loaded, before the world's first frame. */
  async function arrive(path = '/?as_of=2026-09-18') {
    const view = await openOffice(path);
    await waitFor(() => expect(props().pipelineScreen.kind).toBe('ready'));
    return view;
  }

  it('welcomes each once, the older first, while the other waits at its desk', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const { unmount } = await arrive();
    expect(hire('pipeline')).toMatchObject(WAITING);
    expect(hire('account')).toMatchObject(WAITING);
    expect(banner()).toBeNull();

    act(() => props().onReady());
    expect(banner()).toHaveTextContent('NEW HIRE! PIPELINE_AGENT joins the Pipeline Room');
    expect(hire('pipeline')).toMatchObject({ state: 'IDLE', welcome: true, cue: { cheer: true } });
    expect(hire('account')).toMatchObject(WAITING);
    expect(met()).toEqual(['pipeline']);

    act(() => {
      vi.advanceTimersByTime(CEREMONY_MS);
    });
    expect(banner()).toHaveTextContent('NEW HIRE! ACCOUNT_AGENT joins Account 360');
    expect(hire('account')).toMatchObject({ state: 'IDLE', welcome: true, cue: { cheer: true } });
    expect(hire('pipeline')?.cue).toBeUndefined();
    expect(hire('finance')).toMatchObject(WAITING);
    expect(met()).toEqual(['pipeline', 'account']);

    act(() => {
      vi.advanceTimersByTime(CEREMONY_MS);
    });
    expect(banner()).toHaveTextContent('NEW HIRE! FINANCE_AGENT joins the War Room');
    expect(hire('finance')).toMatchObject({ state: 'IDLE', welcome: true, cue: { cheer: true } });
    expect(hire('account')?.cue).toBeUndefined();
    expect(met()).toEqual(['pipeline', 'account', 'finance']);

    act(() => {
      vi.advanceTimersByTime(CEREMONY_MS);
    });
    expect(banner()).toBeNull();
    expect(hire('finance')?.cue).toBeUndefined();

    unmount();
    await arrive();
    act(() => props().onReady());
    expect(banner()).toBeNull();
    // In every frame drawn, one welcome at most: they never overlapped, and none came back.
    expect(stub.welcomes).toEqual(['pipeline', '', 'account', '', 'finance', '']);
  });

  it.each([
    ['account', 'ACCOUNT_AGENT joins Account 360'],
    ['pipeline', 'PIPELINE_AGENT joins the Pipeline Room'],
    ['finance', 'FINANCE_AGENT joins the War Room'],
  ])('has met every hire but %s, so it welcomes that one only', async (unmet, words) => {
    const known = NEW_HIRES.filter((id) => id !== unmet);
    for (const id of known) window.localStorage.setItem(hiredKey(id), HIRED);
    await arrive();
    for (const id of known) expect(hire(id)?.cue).toBeUndefined();
    expect(hire(unmet)).toMatchObject(WAITING);

    act(() => props().onReady());
    expect(banner()).toHaveTextContent(`NEW HIRE! ${words}`);
    await userEvent.click(screen.getByRole('button', { name: 'Close the welcome' }));
    expect(banner()).toBeNull();
    expect(stub.welcomes).toEqual([unmet, '']);
  });

  it('goes on to the next each time a banner is closed', async () => {
    await arrive();
    act(() => props().onReady());
    await userEvent.click(screen.getByRole('button', { name: 'Close the welcome' }));
    expect(banner()).toHaveTextContent('ACCOUNT_AGENT');
    await userEvent.click(screen.getByRole('button', { name: 'Close the welcome' }));
    expect(banner()).toHaveTextContent('FINANCE_AGENT');
    await userEvent.click(screen.getByRole('button', { name: 'Close the welcome' }));
    expect(banner()).toBeNull();
    expect(stub.welcomes).toEqual(['pipeline', '', 'account', '', 'finance', '']);
  });

  it.each([
    {
      what: 'a panel',
      begin: () => props().onOpenAgent('memory'),
      finish: () => void fireEvent.click(screen.getByRole('button', { name: 'Close' })),
    },
    {
      what: 'the tour',
      begin: () => useTour.getState().start(),
      finish: () => useTour.getState().close(),
    },
    {
      what: 'a show',
      begin: () => void startLive('assessment', ['memory']),
      finish: () => useDirector.getState().end(),
    },
  ])('ends the first at once for $what, and still gives the second its turn', async (step) => {
    await arrive();
    act(() => props().onReady());
    expect(banner()).toHaveTextContent('PIPELINE_AGENT');

    act(step.begin);
    expect(banner()).toBeNull();
    expect(met()).toEqual(['pipeline']);
    expect(hire('pipeline')?.cue).toBeUndefined();
    expect(hire('account')).toMatchObject(WAITING);

    act(step.finish);
    await waitFor(() => expect(banner()).toHaveTextContent('ACCOUNT_AGENT'));
    expect(met()).toEqual(['pipeline', 'account']);
    expect(hire('finance')).toMatchObject(WAITING);
    expect(stub.welcomes).toEqual(['pipeline', '', 'account']);
  });

  it('skips them all with still and under reduced motion, and has met none', async () => {
    const { unmount } = await arrive('/?as_of=2026-09-18&still=1');
    act(() => props().onReady());
    expect(banner()).toBeNull();
    expect(props().agents.some((world) => world.cue !== undefined)).toBe(false);
    unmount();

    vi.stubGlobal('matchMedia', (query: string) => ({
      // A wide window whose reader asks for reduced motion.
      matches: true,
      media: query,
      addEventListener: () => undefined,
      removeEventListener: () => undefined,
    }));
    await arrive();
    expect(props().reducedMotion).toBe(true);
    act(() => props().onReady());
    expect(banner()).toBeNull();
    expect(props().agents.some((world) => world.cue !== undefined)).toBe(false);
    expect(met()).toEqual([]);
    expect(stub.welcomes).toEqual([]);
  });
});

describe('panels as drawers (§8.3, §10)', () => {
  it('opens an agent from the staff directory, and returns focus when it closes', async () => {
    const { router } = await openOffice('/?as_of=2026-09-18');
    const entry = await within(directory()).findByRole('link', { name: /^MEMORY/ });

    await userEvent.click(entry);

    expect(router.state.location.search).toBe('?as_of=2026-09-18&agent=memory');
    const drawer = await screen.findByRole('dialog', { name: 'MEMORY' });
    expect(within(drawer).getByText(ROLE_LINES.memory)).toBeInTheDocument();
    expect(await within(drawer).findByText('Canonical records')).toBeInTheDocument();
    expect(props().openAgentId).toBe('memory');
    expect(entry).toHaveAttribute('aria-current', 'true');

    await userEvent.keyboard('{Escape}');

    await waitFor(() => expect(router.state.location.search).toBe('?as_of=2026-09-18'));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    await waitFor(() => expect(entry).toHaveFocus());
  });

  it('opens a deep-linked agent, and gives focus back to the office when it closes', async () => {
    const { router } = await openOffice('/?agent=reconciler');

    const drawer = await screen.findByRole('dialog', { name: 'RECONCILER_AGENT' });
    await userEvent.click(within(drawer).getByRole('button', { name: 'Close' }));

    await waitFor(() => expect(router.state.location.search).toBe(''));
    await waitFor(() => expect(screen.getByRole('region', { name: '3D office' })).toHaveFocus());
  });

  it('says so for an agent that does not work here, once the roster has loaded', async () => {
    await openOffice('/?agent=nobody');

    const drawer = await screen.findByRole('dialog', { name: 'Agent' });
    expect(
      await within(drawer).findByText('No agent named nobody works in this office.'),
    ).toBeInTheDocument();
  });

  it('waits for the roster before judging an unknown agent', async () => {
    server.use(http.get('*/api/v1/sources', hang));
    await openOffice('/?agent=csv_demo');

    const drawer = await screen.findByRole('dialog', { name: 'Agent' });
    expect(within(drawer).getByText('Loading the agent roster…')).toBeInTheDocument();
  });

  it('opens the CEO inbox, and a brief over the office from it', async () => {
    const { router } = await openOffice('/?inbox=1&as_of=2026-09-18');

    const inbox = await screen.findByRole('dialog', { name: 'CEO inbox' });
    expect(within(inbox).getByText(ROLE_LINES.ceo)).toBeInTheDocument();
    const rows = await within(inbox).findAllByTestId('inbox-row');
    expect(rows).toHaveLength(3);
    const open = within(rows[0] as HTMLElement).getByRole('link', { name: /^Open the brief on / });
    expect(open).toHaveAttribute('href', `/brief/${briefId(0)}?as_of=2026-09-18`);
    expect(props().openAgentId).toBe('ceo');

    await userEvent.click(open);

    expect(router.state.location.pathname).toBe(`/brief/${briefId(0)}`);
    const overlay = await screen.findByRole('dialog', { name: 'Brief' });
    expect(await within(overlay).findByRole('region', { name: 'Technical' })).toBeInTheDocument();
    expect(screen.getByTestId('world')).toBeInTheDocument();

    await userEvent.click(within(overlay).getByRole('button', { name: 'Close' }));
    await waitFor(() => expect(router.state.location.pathname).toBe('/'));
    expect(router.state.location.search).toBe('?as_of=2026-09-18');
  });

  it("keeps panel links in the office: a brief's not-found state leads to the office inbox", async () => {
    const missing = '00000000-0000-4000-8000-000000000000';
    server.use(
      http.get(`*/api/v1/risk/briefs/${missing}`, () => refuse(404, 'BRIEF_NOT_FOUND')),
      http.get(`*/api/v1/risk/briefs/${missing}/decisions`, () => refuse(404, 'BRIEF_NOT_FOUND')),
    );
    await openOffice(`/brief/${missing}?as_of=2026-09-18`);

    const overlay = await screen.findByRole('dialog', { name: 'Brief' });
    const back = await within(overlay).findByRole('link', { name: /inbox/i });
    expect(back).toHaveAttribute('href', '/?as_of=2026-09-18&inbox=1');
  });

  it('shows the selected brief in agent panels, linking to it over the office', async () => {
    await openOffice('/?agent=linker&as_of=2026-09-18');

    const drawer = await screen.findByRole('dialog', { name: 'LINKER_AGENT' });
    const link = await within(drawer).findByRole('link', { name: 'Meridian Textiles' });
    expect(link).toHaveAttribute('href', `/brief/${briefId(0)}?as_of=2026-09-18`);
  });

  it('opens what the world asks for', async () => {
    const { router } = await openOffice('/?pixel=0');

    act(() => props().onOpenAgent('signals'));
    expect(router.state.location.search).toBe('?pixel=0&agent=signals');
    act(() => props().onOpenInbox());
    expect(router.state.location.search).toBe('?pixel=0&inbox=1');
  });
});

describe('the evidence highlight (§8.4)', () => {
  it("highlights SUPPORT_AGENT's desk for a ticket and LINKER_AGENT's for a document, for a while", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const user = userEvent.setup({ advanceTimers: (ms) => vi.advanceTimersByTime(ms) });
    await openOffice(`/brief/${briefId(0)}?as_of=2026-09-18`);
    const overlay = await screen.findByRole('dialog', { name: 'Brief' });
    const tickets = await within(overlay).findByRole('region', { name: 'Evidence: tickets' });

    await user.click(
      within(tickets).getAllByRole('button', { name: /created_at$/ })[0] as HTMLElement,
    );
    expect(office()).toHaveAttribute('data-highlight', 'support');
    expect(props().highlightedAgentId).toBe('support');
    await user.keyboard('{Escape}');

    const quotes = within(overlay).getByRole('region', { name: 'Evidence: cited quotes' });
    await user.click(
      within(quotes).getAllByRole('button', { name: /^DOC-\d{3} \[/ })[0] as HTMLElement,
    );
    expect(office()).toHaveAttribute('data-highlight', 'linker');

    act(() => {
      vi.advanceTimersByTime(HIGHLIGHT_MS);
    });
    expect(office()).toHaveAttribute('data-highlight', '');
  });

  it('highlights nothing in Classic view', async () => {
    renderRoute(`/classic/briefs/${briefId(0)}?as_of=2026-09-18`);
    const tickets = await screen.findByRole('region', { name: 'Evidence: tickets' });

    await userEvent.click(
      within(tickets).getAllByRole('button', { name: /created_at$/ })[0] as HTMLElement,
    );

    expect(useSession.getState().highlightedAgentId).toBeNull();
  });
});

describe('the view controls (§9.8)', () => {
  it('turns, zooms and resets from the toolbar and the keys', async () => {
    await openOffice();
    const toolbar = screen.getByRole('toolbar', { name: 'View controls' });
    expect(office()).toHaveAttribute('data-yaw', '45');
    expect(within(toolbar).getByRole('button', { name: 'Zoom out (minus)' })).toBeDisabled();

    await userEvent.click(within(toolbar).getByRole('button', { name: 'Turn right (E)' }));
    expect(office()).toHaveAttribute('data-yaw', '135');
    await userEvent.click(within(toolbar).getByRole('button', { name: 'Turn left (Q)' }));
    await userEvent.click(within(toolbar).getByRole('button', { name: 'Turn left (Q)' }));
    expect(office()).toHaveAttribute('data-yaw', '315');
    await userEvent.click(within(toolbar).getByRole('button', { name: 'Zoom in (plus)' }));
    await userEvent.click(within(toolbar).getByRole('button', { name: 'Zoom in (plus)' }));
    expect(office()).toHaveAttribute('data-zoom', '2');
    expect(within(toolbar).getByRole('button', { name: 'Zoom in (plus)' })).toBeDisabled();

    await userEvent.click(within(toolbar).getByRole('button', { name: 'Reset the view (0)' }));
    expect(office()).toHaveAttribute('data-yaw', '45');
    expect(office()).toHaveAttribute('data-zoom', '0');

    act(() => screen.getByRole('region', { name: '3D office' }).focus());
    await userEvent.keyboard('e+');
    expect(office()).toHaveAttribute('data-yaw', '135');
    expect(office()).toHaveAttribute('data-zoom', '1');
    await userEvent.keyboard('Q-0');
    expect(office()).toHaveAttribute('data-yaw', '45');
    expect(office()).toHaveAttribute('data-zoom', '0');

    const before = useCamera.getState().target;
    await userEvent.keyboard('{ArrowRight}{ArrowDown}');
    expect(useCamera.getState().target).not.toEqual(before);
    await userEvent.keyboard('{Control>}e{/Control}x');
    expect(office()).toHaveAttribute('data-yaw', '45');
  });

  it('leaves the keys alone in a field and in an open panel', async () => {
    await openOffice('/?agent=memory');
    await screen.findByRole('dialog', { name: 'MEMORY' });

    await userEvent.keyboard('e');
    expect(office()).toHaveAttribute('data-yaw', '45');
  });

  it('pans with a drag and zooms with the wheel', async () => {
    await openOffice();
    const viewport = screen.getByRole('region', { name: '3D office' });
    useCamera.setState({ pixelsPerUnit: 20 });
    const before = useCamera.getState().target;

    await userEvent.pointer([
      { keys: '[MouseLeft>]', target: viewport, coords: { clientX: 100, clientY: 100 } },
      { target: viewport, coords: { clientX: 140, clientY: 100 } },
      { keys: '[/MouseLeft]', target: viewport },
    ]);
    const dragged = useCamera.getState().target;
    expect(dragged).not.toEqual(before);
    await userEvent.pointer({ target: viewport, coords: { clientX: 300, clientY: 100 } });
    expect(useCamera.getState().target).toEqual(dragged);

    act(() => {
      viewport.dispatchEvent(new WheelEvent('wheel', { deltaY: -50, bubbles: true }));
    });
    expect(office()).toHaveAttribute('data-zoom', '0');
    act(() => {
      viewport.dispatchEvent(new WheelEvent('wheel', { deltaY: -50, bubbles: true }));
    });
    expect(office()).toHaveAttribute('data-zoom', '1');
    act(() => {
      viewport.dispatchEvent(new WheelEvent('wheel', { deltaY: 100, bubbles: true }));
    });
    expect(office()).toHaveAttribute('data-zoom', '0');
  });
});

describe('the view and pixel switches (§8.2, §11)', () => {
  it('switches to the Classic twin of the address and remembers the choice', async () => {
    const { router } = await openOffice('/?as_of=2026-09-18&still=1');
    const views = screen.getByRole('navigation', { name: 'View' });
    expect(within(views).getByRole('link', { name: 'Office' })).toHaveAttribute(
      'aria-current',
      'page',
    );

    await userEvent.click(within(views).getByRole('link', { name: 'Classic' }));

    expect(router.state.location.pathname).toBe('/classic');
    expect(router.state.location.search).toBe('?as_of=2026-09-18');
    expect(window.localStorage.getItem('aiceohq.view')).toBe('classic');
    expect(screen.queryByRole('group', { name: 'Rendering' })).not.toBeInTheDocument();
  });

  it('sends a reader who chose Classic there from /, without the WebGL notice', async () => {
    window.localStorage.setItem('aiceohq.view', 'classic');
    const { router } = renderRoute('/?inbox=1');

    await waitFor(() => expect(router.state.location.pathname).toBe('/classic/inbox'));
    expect(screen.queryByText(COPY.webglFallback)).not.toBeInTheDocument();
  });

  it('switches back to the office twin, and remembers that too', async () => {
    window.localStorage.setItem('aiceohq.view', 'classic');
    const { router } = renderRoute(`/classic/briefs/${briefId(0)}`);
    const views = screen.getByRole('navigation', { name: 'View' });

    await userEvent.click(within(views).getByRole('link', { name: 'Office' }));

    expect(router.state.location.pathname).toBe(`/brief/${briefId(0)}`);
    expect(window.localStorage.getItem('aiceohq.view')).toBe('office');
    await screen.findByTestId('world');
  });

  it('switches between pixel art and smooth toon, remembering the choice', async () => {
    const { router } = await openOffice();
    const group = screen.getByRole('group', { name: 'Rendering' });
    expect(within(group).getByRole('button', { name: 'Pixel' })).toHaveAttribute(
      'aria-pressed',
      'true',
    );
    expect(props().pixel).toBe(true);
    expect(office()).toHaveAttribute('data-pixel', '1');

    await userEvent.click(within(group).getByRole('button', { name: 'Smooth' }));

    expect(within(group).getByRole('button', { name: 'Smooth' })).toHaveAttribute(
      'aria-pressed',
      'true',
    );
    expect(props().pixel).toBe(false);
    expect(window.localStorage.getItem('aiceohq.pixel')).toBe('0');
    expect(router.state.location.search).toBe('');
  });

  it('lets ?pixel=0 choose smooth, and clears it when the reader chooses', async () => {
    const { router } = await openOffice('/?pixel=0&as_of=2026-09-18');
    const group = screen.getByRole('group', { name: 'Rendering' });
    expect(within(group).getByRole('button', { name: 'Smooth' })).toHaveAttribute(
      'aria-pressed',
      'true',
    );

    await userEvent.click(within(group).getByRole('button', { name: 'Pixel' }));

    expect(router.state.location.search).toBe('?as_of=2026-09-18');
    expect(props().pixel).toBe(true);
  });

  it('passes still and perf to the world, and the product name leads home in each view', async () => {
    await openOffice('/?still=1&perf=1');
    expect(props()).toMatchObject({ still: true, perf: true, reducedMotion: false });
    expect(screen.getByRole('link', { name: COPY.productName })).toHaveAttribute(
      'href',
      '/?still=1&perf=1',
    );
  });
});

describe('the WebGL fallback (§9.11, AC-F-8)', () => {
  it('opens the Classic twin with the notice when WebGL cannot start', async () => {
    stub.webgl = false;
    const { router } = renderRoute('/?agent=linker&as_of=auto&pixel=0');

    await waitFor(() => expect(router.state.location.pathname).toBe('/classic/agents/linker'));
    expect(router.state.location.search).toBe('?as_of=auto');
    expect(await screen.findByText(COPY.webglFallback)).toBeInTheDocument();
    expect(screen.queryByTestId('world')).not.toBeInTheDocument();
  });

  it('falls back when the world fails, and stays in Classic for the session', async () => {
    stub.fail = true;
    vi.spyOn(console, 'error').mockImplementation(() => undefined);
    const { router } = renderRoute(`/brief/${briefId(0)}`);

    await waitFor(() =>
      expect(router.state.location.pathname).toBe(`/classic/briefs/${briefId(0)}`),
    );
    expect(await screen.findByText(COPY.webglFallback)).toBeInTheDocument();
    expect(useSession.getState().webglFailed).toBe(true);

    stub.fail = false;
    await act(() => router.navigate('/'));
    await waitFor(() => expect(router.state.location.pathname).toBe('/classic'));
  });

  it('survives one lost WebGL context and falls back on the second', async () => {
    const { router } = await openOffice();

    act(() => props().onContextLost());
    expect(router.state.location.pathname).toBe('/');
    act(() => props().onContextLost());

    await waitFor(() => expect(router.state.location.pathname).toBe('/classic'));
    expect(await screen.findByText(COPY.webglFallback)).toBeInTheDocument();
  });

  it('marks the world ready once it has drawn its first frame', async () => {
    await openOffice();
    expect(office()).toHaveAttribute('data-world', 'loading');
    act(() => props().onReady());
    expect(office()).toHaveAttribute('data-world', 'ready');
  });
});
