/**
 * The query layer (spec §6.7): every query returns its data with the calls behind it, and the
 * writes invalidate exactly the keys §6.7 names. `countAssessments` and `countRuns` read a total in
 * one request.
 */

import { QueryClient } from '@tanstack/react-query';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { accountQuery } from '@/api/accounts';
import { REQUEST_ID_HEADER } from '@/api/client';
import {
  assessmentQuery,
  assessmentsQuery,
  briefQuery,
  decisionsQuery,
  entitiesQuery,
  entityTotalQuery,
  invalidateAfterAssessment,
  invalidateAfterIngestion,
  invalidateAfterDecision,
  invalidateAfterSituationDecision,
  metricsQuery,
  pipelineQuery,
  queryKeys,
  runErrorsQuery,
  runsQuery,
  sourceHealthQuery,
  sourcesQuery,
} from '@/api/queries';
import { countRuns } from '@/api/ingestion';
import type { SituationDecisionRequest } from '@/api/schemas/situations';
import { countAssessments } from '@/api/risk';
import { recordSituationDecision, situationsQuery } from '@/api/situations';

import {
  EXCHANGE_FILES,
  loadExchanges,
  recorded,
  situationFlow,
  type RecordedExchange,
} from '../support/fixtures';
import { LATER_STATE_FILES } from '../support/server';

const recordings = EXCHANGE_FILES.filter((file) => !LATER_STATE_FILES.includes(file)).flatMap(
  (file) => loadExchanges(file).filter((item) => item.method === 'GET'),
);
let paths: string[];

/** Answer each GET from the recording of its exact path, else of its pathname. */
beforeEach(() => {
  paths = [];
  vi.stubGlobal(
    'fetch',
    vi.fn((input: URL) => {
      const path = `${input.pathname}${input.search}`;
      paths.push(path);
      const exact = recordings.find((item) => item.path === path);
      const byPathname = recordings.find((item) => item.path.split('?')[0] === input.pathname);
      const found = (exact ?? byPathname) as RecordedExchange;
      return Promise.resolve(
        new Response(JSON.stringify(found.body), {
          status: found.status,
          headers: { [REQUEST_ID_HEADER]: 'rid-query' },
        }),
      );
    }),
  );
});
afterEach(() => vi.unstubAllGlobals());

const signal = new AbortController().signal;

async function run<T>(options: { queryFn?: unknown }): Promise<T> {
  const queryFn = options.queryFn as (context: { signal: AbortSignal }) => Promise<T>;
  return await queryFn({ signal });
}

type Result = { data: unknown; calls: { requestId: string | null }[] };

describe('every query carries its calls', () => {
  const briefId = (loadExchanges('briefs.json')[0]?.path ?? '').split('/').pop() ?? '';
  const assessmentId =
    (loadExchanges('assessment-details.json')[0]?.path ?? '').split('/').pop() ?? '';
  const runId = (loadExchanges('ingestion.json')[1]?.path ?? '').split('/').pop() ?? '';

  it.each([
    ['sources', sourcesQuery(), ['sources']],
    ['source health', sourceHealthQuery('csv_demo'), ['source-health', 'csv_demo']],
    ['runs', runsQuery(), ['runs']],
    ['run errors', runErrorsQuery(runId), ['run-errors', runId]],
    ['metrics', metricsQuery(), ['metrics']],
    ['entities', entitiesQuery('customers'), ['entities', 'customers']],
    ['entity total', entityTotalQuery('deals'), ['entity-total', 'deals']],
    ['assessments', assessmentsQuery('2026-09-18'), ['assessments', '2026-09-18']],
    ['assessment', assessmentQuery(assessmentId), ['assessment', assessmentId]],
    ['brief', briefQuery(briefId), ['brief', briefId]],
    ['decisions', decisionsQuery(briefId), ['decisions', briefId]],
    ['pipeline view', pipelineQuery('2026-09-18'), ['pipeline', '2026-09-18']],
    ['account', accountQuery('CUST-007', '2026-09-18'), ['account', 'CUST-007', '2026-09-18']],
    ['situations', situationsQuery('2026-09-18'), ['situations', '2026-09-18']],
  ] as const)('%s', async (_name, options, key) => {
    expect(options.queryKey).toEqual(key);
    const result = await run<Result>(options);
    expect(result.calls.length).toBeGreaterThan(0);
    expect(result.calls.every((call) => call.requestId === 'rid-query')).toBe(true);
    expect(result.data).toBeDefined();
  });

  it('reads the recorded values through the queries', async () => {
    expect((await run<{ data: unknown[] }>(sourcesQuery())).data).toHaveLength(3);
    expect((await run<{ data: number }>(entityTotalQuery('customers'))).data).toBe(50);
    expect((await run<{ data: unknown[] }>(assessmentsQuery('2026-09-18'))).data).toHaveLength(50);
    expect((await run<{ data: { supported: boolean } }>(briefQuery(briefId))).data.supported).toBe(
      true,
    );
    expect((await run<{ data: unknown[] }>(decisionsQuery(briefId))).data).toEqual([]);
  });

  it('reads the recorded pipeline view at its date, for the one source system', async () => {
    type View = { data: { view_hash: string; view: { scope: { as_of: string } } } };
    const assessed = await run<View>(pipelineQuery('2026-09-18'));
    expect(paths).toEqual(['/api/v1/pipeline/view?as_of=2026-09-18&source_system=csv_demo']);
    expect(assessed.data.view_hash).toMatch(/^614e0ff8add0/);
    expect(assessed.data.view.scope.as_of).toBe('2026-09-18');

    const unassessed = await run<View>(pipelineQuery('2026-09-19'));
    expect(unassessed.data.view.scope.as_of).toBe('2026-09-19');
    expect(unassessed.data.view_hash).not.toBe(assessed.data.view_hash);
  });

  it('reads the recorded account of one customer at its date', async () => {
    type View = { data: { view: { customer: { id: string }; scope: { as_of: string } } } };
    const { data } = await run<View>(accountQuery('CUST-015', '2026-09-18'));
    expect(paths).toEqual(['/api/v1/accounts/CUST-015?as_of=2026-09-18&source_system=csv_demo']);
    expect(data.view.customer.id).toBe('CUST-015');
    expect(data.view.scope.as_of).toBe('2026-09-18');
  });

  it('reads the recorded situations at their date, for the one source system', async () => {
    type View = { data: { situations: { payload_hash: string }[] } };
    const { data } = await run<View>(situationsQuery('2026-09-18'));
    expect(paths).toEqual(['/api/v1/situations?as_of=2026-09-18&source_system=csv_demo']);
    expect(data.situations[0]?.payload_hash).toMatch(/^1824f202/);
  });

  it('posts a decision on a situation once, with the body as it was built', async () => {
    const [approval] = situationFlow();
    const sent: unknown[] = [];
    vi.stubGlobal(
      'fetch',
      vi.fn((input: URL, init: RequestInit) => {
        sent.push([init.method, input.pathname, JSON.parse(init.body as string)]);
        return Promise.resolve(
          new Response(JSON.stringify(approval?.body), {
            status: 201,
            headers: { [REQUEST_ID_HEADER]: 'rid-post' },
          }),
        );
      }),
    );
    const request = approval?.request_body as SituationDecisionRequest;
    const result = await recordSituationDecision(request);
    expect(sent).toEqual([['POST', '/api/v1/situations/decisions', request]]);
    expect(result.data).toEqual(approval?.body);
  });

  it('sends a customer id as one part of the address, whatever it holds', async () => {
    const unknown = recorded(
      'accounts.json',
      'GET',
      '/api/v1/accounts/CUST-999?as_of=2026-09-18&source_system=csv_demo',
    );
    vi.stubGlobal(
      'fetch',
      vi.fn((input: URL) => {
        paths.push(`${input.pathname}${input.search}`);
        return Promise.resolve(
          new Response(JSON.stringify(unknown.body), { status: unknown.status }),
        );
      }),
    );
    await expect(run(accountQuery('A&B ?#/1', '2026-09-18'))).rejects.toMatchObject({
      code: 'CUSTOMER_NOT_FOUND',
    });
    expect(paths).toEqual([
      '/api/v1/accounts/A%26B%20%3F%23%2F1?as_of=2026-09-18&source_system=csv_demo',
    ]);
  });
});

describe('countAssessments', () => {
  it('reads the total at one as_of with a single-row request', async () => {
    const result = await countAssessments('2026-09-18');
    expect(paths).toEqual(['/api/v1/risk/assessments?as_of=2026-09-18&limit=1&offset=0']);
    expect(result.total).toBe(50);
    expect(result.call.requestId).toBe('rid-query');
  });

  it('reads the total at every date for Auto', async () => {
    await countAssessments(null);
    expect(paths).toEqual(['/api/v1/risk/assessments?limit=1&offset=0']);
  });
});

describe('invalidation (§6.7)', () => {
  function seeded() {
    const client = new QueryClient();
    const keys = [
      queryKeys.brief('b1'),
      queryKeys.brief('b2'),
      queryKeys.decisions('b1'),
      queryKeys.decisions('b2'),
      queryKeys.assessments('2026-09-18'),
      queryKeys.assessments('2026-08-27'),
      queryKeys.assessment('a1'),
      queryKeys.pipeline('2026-09-18'),
      queryKeys.pipeline('2026-09-19'),
      queryKeys.account('c1', '2026-09-18'),
      queryKeys.account('c2', '2026-09-19'),
      queryKeys.situations('2026-09-18'),
      queryKeys.situations('2026-05-06'),
      queryKeys.sources,
    ];
    for (const key of keys) client.setQueryData(key, { data: null, calls: [] });
    return client;
  }

  function stale(client: QueryClient): string[] {
    return client
      .getQueryCache()
      .getAll()
      .filter((query) => query.state.isInvalidated)
      .map((query) => query.queryKey.join('/'))
      .sort();
  }

  it('after a decision on a brief: it, its decisions, every list, account and situation', async () => {
    const client = seeded();
    await invalidateAfterDecision(client, 'b1');
    expect(stale(client)).toEqual([
      'account/c1/2026-09-18',
      'account/c2/2026-09-19',
      'assessments/2026-08-27',
      'assessments/2026-09-18',
      'brief/b1',
      'decisions/b1',
      'situations/2026-05-06',
      'situations/2026-09-18',
    ]);
  });

  it('after an assessment run: every assessment list, pipeline view, account and situation', async () => {
    const client = seeded();
    await invalidateAfterAssessment(client);
    expect(stale(client)).toEqual([
      'account/c1/2026-09-18',
      'account/c2/2026-09-19',
      'assessments/2026-08-27',
      'assessments/2026-09-18',
      'pipeline/2026-09-18',
      'pipeline/2026-09-19',
      'situations/2026-05-06',
      'situations/2026-09-18',
    ]);
  });

  it('after a decision on a situation: the situations, and nothing else', async () => {
    const client = seeded();
    await invalidateAfterSituationDecision(client);
    expect(stale(client)).toEqual(['situations/2026-05-06', 'situations/2026-09-18']);
  });

  it('after an ingestion run: the runs, the metrics, every record count, record list, pipeline view, account and situation', async () => {
    const client = seeded();
    for (const key of [
      queryKeys.runs,
      queryKeys.metrics,
      queryKeys.entityTotal('customers'),
      queryKeys.entities('deals'),
    ])
      client.setQueryData(key, { data: null, calls: [] });
    await invalidateAfterIngestion(client);
    expect(stale(client)).toEqual([
      'account/c1/2026-09-18',
      'account/c2/2026-09-19',
      'entities/deals',
      'entity-total/customers',
      'metrics',
      'pipeline/2026-09-18',
      'pipeline/2026-09-19',
      'runs',
      'situations/2026-05-06',
      'situations/2026-09-18',
    ]);
  });
});

describe('countRuns (R-F-7)', () => {
  it('reads the total of every run with a single-row request', async () => {
    const counted = await countRuns();
    expect(paths.at(-1)).toBe('/api/v1/ingestion/runs?limit=1&offset=0');
    expect(counted.total).toBe(1);
    expect(counted.call.requestId).toBe('rid-query');
  });
});
