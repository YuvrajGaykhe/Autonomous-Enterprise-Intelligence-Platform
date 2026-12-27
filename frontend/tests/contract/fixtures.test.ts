/**
 * The recorded fixtures are genuine and this frontend's schemas accept them (spec §12.2, AC-F-16).
 *
 * The anchors are the specification's §3 values, observed at `733b19b` and re-measured at F1:
 * the three payload hashes, the pinned Layer 1 fingerprint and the golden CUST-007 narrative,
 * which is read here and never written.
 */

import { execFileSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';

import { describe, expect, it } from 'vitest';
import type { z } from 'zod';

import { errorEnvelope } from '@/api/client';
import { briefPayloadV1 } from '@/api/schemas/briefPayloadV1';
import { ENTITY_TYPES, entityPages } from '@/api/schemas/entities';
import {
  errorListResponse,
  healthResponse,
  ingestionMetricsResponse,
  ingestionRunCreatedResponse,
  ingestionRunResponse,
  runListResponse,
  sourceHealthResponse,
  sourceListResponse,
} from '@/api/schemas/operations';
import { accountViewResponse, type AccountViewResponse } from '@/api/schemas/accounts';
import { pipelineViewResponse, type PipelineViewResponse } from '@/api/schemas/pipeline';
import {
  situationDecisionRequest,
  situationDecisionResponse,
  situationsResponse,
  type SituationDecision,
  type SituationsResponse,
} from '@/api/schemas/situations';
import {
  assessmentDetailResponse,
  assessmentListResponse,
  assessmentRunResponse,
  briefResponse,
  decisionHistoryResponse,
  decisionResponse,
} from '@/api/schemas/risk';

import {
  EXCHANGE_FILES,
  FIXTURE_DIR,
  REPO_ROOT,
  loadExchanges,
  allRecordedBriefs,
  decisionFlow,
  loadJson,
  recorded,
  recordedBriefs,
  recordedSituations,
  situationFlow,
  type RecordedExchange,
} from '../support/fixtures';

/** Specification §3 (OBSERVED at 733b19b; re-measured at F1's baseline). */
const PINNED_FINGERPRINT = '1d891b0b543f961836b0a33abbe4ac563ee7229154a4caeca63594bd76357b00';
const PAYLOAD_HASHES = {
  'CUST-007': 'e93c29cfb6094284d7ea6fe84bf966ad0b40995fccdc4e2a671b502a7f16c946',
  'CUST-025': '08c99ced40996611c8f7bb4ea48e918fabe0e9cd68390122d0f86faa50738770',
  'CUST-036': 'a6240ac1edd4890724568adc7a8bd8f99add305638b9dcb179429ae67d06b637',
} as const;
const MIGRATION_HEAD = '5d39d5ba6828';
const GOLDEN_BRIEF = 'tests/golden/vs01_cust007_brief.txt';

const UUID = '[0-9a-f-]{36}';
const ROUTES: readonly (readonly [RegExp, z.ZodType])[] = [
  [/^GET \/api\/v1\/health$/, healthResponse],
  [/^GET \/api\/v1\/sources$/, sourceListResponse],
  [/^GET \/api\/v1\/sources\/[a-z_]+\/health$/, sourceHealthResponse],
  [/^GET \/api\/v1\/ingestion\/runs\?/, runListResponse],
  [new RegExp(`^GET /api/v1/ingestion/runs/${UUID}$`), ingestionRunResponse],
  [new RegExp(`^GET /api/v1/ingestion/runs/${UUID}/errors\\?`), errorListResponse],
  [/^GET \/api\/v1\/metrics\/ingestion$/, ingestionMetricsResponse],
  [/^POST \/api\/v1\/ingestion\/runs$/, ingestionRunCreatedResponse],
  [/^POST \/api\/v1\/risk\/assessments$/, assessmentRunResponse],
  [/^GET \/api\/v1\/risk\/assessments\?/, assessmentListResponse],
  [new RegExp(`^GET /api/v1/risk/assessments/${UUID}$`), assessmentDetailResponse],
  [new RegExp(`^GET /api/v1/risk/briefs/${UUID}$`), briefResponse],
  [new RegExp(`^GET /api/v1/risk/briefs/${UUID}/decisions$`), decisionHistoryResponse],
  [new RegExp(`^POST /api/v1/risk/briefs/${UUID}/decision$`), decisionResponse],
  [/^GET \/api\/v1\/pipeline\/view\?/, pipelineViewResponse],
  [/^GET \/api\/v1\/accounts\/CUST-\d{3}\?/, accountViewResponse],
  [/^GET \/api\/v1\/situations\?/, situationsResponse],
  [/^POST \/api\/v1\/situations\/decisions$/, situationDecisionResponse],
  ...ENTITY_TYPES.map(
    (type) => [new RegExp(`^GET /api/v1/entities/${type}\\?`), entityPages[type]] as const,
  ),
];

/** A refusal's body is the API's error envelope, whatever the route. */
function schemaFor(exchange: RecordedExchange): z.ZodType {
  if (exchange.status >= 400) return errorEnvelope;
  const key = `${exchange.method} ${exchange.path}`;
  const matches = ROUTES.filter(([pattern]) => pattern.test(key));
  if (matches.length !== 1) throw new Error(`${key} matches ${matches.length} routes`);
  return (matches[0] as readonly [RegExp, z.ZodType])[1];
}

/** M1's canonical_json: sorted keys at every depth, compact separators, non-ASCII as itself. */
function canonicalJson(value: unknown): string {
  if (Array.isArray(value)) return `[${value.map(canonicalJson).join(',')}]`;
  if (value !== null && typeof value === 'object') {
    const record = value as Record<string, unknown>;
    const members = Object.keys(record)
      .sort()
      .map((key) => `${JSON.stringify(key)}:${canonicalJson(record[key])}`);
    return `{${members.join(',')}}`;
  }
  return JSON.stringify(value);
}

interface BriefBody {
  payload_hash: string;
  narrative: string;
  payload: { customer: { id: string }; scope: { layer1_fingerprint: string } };
}

const briefs = recordedBriefs().map((exchange) => exchange.body as BriefBody);
const everyBrief = allRecordedBriefs().map((exchange) => exchange.body as BriefBody);

describe('every recorded exchange', () => {
  const all = EXCHANGE_FILES.flatMap((file) =>
    loadExchanges(file).map((exchange) => [file, exchange] as const),
  );

  it('covers the fixture set of PROVENANCE.json', () => {
    const provenance = loadJson('PROVENANCE.json') as { files: Record<string, string[]> };
    expect(Object.keys(provenance.files).sort()).toEqual(
      [...EXCHANGE_FILES, 'openapi.json'].sort(),
    );
    for (const file of EXCHANGE_FILES) {
      expect(provenance.files[file]).toEqual(
        loadExchanges(file).map((item) => `${item.method} ${item.path} ${item.status}`),
      );
    }
  });

  it.each(
    all.map(([file, exchange]) => [`${file}: ${exchange.method} ${exchange.path}`, exchange]),
  )('parses strictly: %s', (_name, exchange) => {
    const parsed = schemaFor(exchange).safeParse(exchange.body);
    expect(parsed.error?.issues ?? []).toEqual([]);
  });
});

describe('the recorded briefs', () => {
  it('are exactly the three briefs of §3, CUST-007 first', () => {
    expect(briefs.map((brief) => brief.payload.customer.id)).toEqual([
      'CUST-007',
      'CUST-025',
      'CUST-036',
    ]);
  });

  it.each(briefs.map((brief) => [brief.payload.customer.id, brief] as const))(
    '%s parses as payload version 1 and carries its §3 hash and the pinned fingerprint',
    (customer, brief) => {
      expect(briefPayloadV1.safeParse(brief.payload).error?.issues ?? []).toEqual([]);
      expect(brief.payload_hash).toBe(PAYLOAD_HASHES[customer as keyof typeof PAYLOAD_HASHES]);
      expect(brief.payload.scope.layer1_fingerprint).toBe(PINNED_FINGERPRINT);
    },
  );

  it.each(everyBrief.map((brief) => [brief.payload.customer.id, brief] as const))(
    "%s's payload hashes to its payload_hash under canonical_json (a test-only provenance proof)",
    (_customer, brief) => {
      const digest = createHash('sha256')
        .update(canonicalJson(brief.payload), 'utf8')
        .digest('hex');
      expect(digest).toBe(brief.payload_hash);
    },
  );

  it('live in briefs.json only, as owner ruling 3 requires: no other fixture holds a brief body', () => {
    const elsewhere = EXCHANGE_FILES.filter((file) => file !== 'briefs.json').flatMap((file) =>
      loadExchanges(file)
        .filter((exchange) => new RegExp(`^/api/v1/risk/briefs/${UUID}$`).test(exchange.path))
        .filter((exchange) => exchange.status === 200)
        .map((exchange) => `${file}: ${exchange.path}`),
    );
    expect(elsewhere).toEqual([]);
    expect(everyBrief.length).toBeGreaterThan(briefs.length);
  });

  it("CUST-007's narrative is byte-identical to the golden brief", () => {
    const golden = readFileSync(`${REPO_ROOT}${GOLDEN_BRIEF}`, 'utf8');
    expect(briefs[0]?.narrative).toBe(golden);
  });
});

describe('the recorded decision flow (§7.5, §7.6)', () => {
  const flow = decisionFlow();
  const reasons = flow.flatMap((exchange) => {
    const error = (exchange.body as { error?: { code: string; details: unknown } }).error;
    if (error === undefined) return [];
    const reason = (error.details as { reason?: string } | null)?.reason;
    return [`${exchange.status} ${error.code}${reason === undefined ? '' : ` ${reason}`}`];
  });

  it('holds a refusal of every kind the API can answer a decision with, from the real API', () => {
    expect(reasons).toEqual([
      '409 DECISION_CONFLICT SUPERSEDES_REQUIRED',
      '409 PAYLOAD_HASH_CONFLICT REQUEST_HASH_MISMATCH',
      '409 DECISION_CONFLICT PREDECESSOR_NOT_ON_BRIEF',
      '422 INVALID_REQUEST',
      '409 DECISION_CONFLICT PREDECESSOR_NOT_HEAD',
      '404 BRIEF_NOT_FOUND',
      '404 BRIEF_NOT_FOUND',
      '404 ASSESSMENT_NOT_FOUND',
    ]);
  });

  it('records an approval, then a rejection that supersedes it, on the first brief', () => {
    const created = flow.filter((exchange) => exchange.status === 201);
    const [approval, rejection] = created.map(
      (exchange) => exchange.body as { id: string; decision: string; supersedes_id: string | null },
    );
    expect(approval).toMatchObject({ decision: 'APPROVED', supersedes_id: null });
    expect(rejection).toMatchObject({ decision: 'REJECTED', supersedes_id: approval?.id });
    expect(created[0]?.path).toContain((recordedBriefs()[0]?.body as { id: string }).id);
  });
});

describe('the recorded pipeline views', () => {
  const viewAt = (asOf: string) =>
    recorded('pipeline.json', 'GET', `/api/v1/pipeline/view?as_of=${asOf}&source_system=csv_demo`)
      .body as PipelineViewResponse;
  const assessed = viewAt('2026-09-18');
  const unassessed = viewAt('2026-09-19');

  it("carry the acceptance view's hash at 2026-09-18", () => {
    expect(assessed.view_hash).toMatch(/^614e0ff8add0/);
  });

  it.each([
    ['2026-09-18', assessed],
    ['2026-09-19', unassessed],
  ] as const)(
    '%s hashes to its view_hash under canonical_json and carries the pinned fingerprint',
    (asOf, response) => {
      const digest = createHash('sha256')
        .update(canonicalJson(response.view), 'utf8')
        .digest('hex');
      expect(digest).toBe(response.view_hash);
      expect(response.view.scope.as_of).toBe(asOf);
      expect(response.view.scope.layer1_fingerprint).toBe(PINNED_FINGERPRINT);
    },
  );

  it('hold every open deal in a band at 2026-09-18, and none at 2026-09-19', () => {
    const counts = ({ view }: PipelineViewResponse) =>
      Object.fromEntries(view.by_risk_band.map((bucket) => [bucket.key, bucket.deal_count]));
    expect(assessed.view.deal_counts.open).toBe(30);
    expect(counts(assessed)).toMatchObject({ CRITICAL: 1, WATCH: 1, NONE: 28, UNASSESSED: 0 });
    expect(unassessed.view.deal_counts.open).toBe(30);
    expect(counts(unassessed)).toEqual({
      CRITICAL: 0,
      ELEVATED: 0,
      WATCH: 0,
      NONE: 0,
      UNASSESSED: 30,
      UNLINKED: 0,
    });
    expect(unassessed.view.risk_coincidence).toEqual([]);
    expect(unassessed.view.data_quality.map((note) => note.code)).toEqual([
      'NO_ASSESSMENT_FOR_SCOPE',
    ]);
  });

  it('refuse a request that states no date, with the field it lacks', () => {
    const refusal = recorded('pipeline.json', 'GET', '/api/v1/pipeline/view');
    expect(refusal.status).toBe(422);
    expect(refusal.body).toMatchObject({
      error: { code: 'INVALID_REQUEST', details: [{ loc: ['query', 'as_of'], type: 'missing' }] },
    });
  });
});

describe('the recorded customer accounts', () => {
  const accountAt = (customer: string, asOf: string) =>
    recorded(
      'accounts.json',
      'GET',
      `/api/v1/accounts/${customer}?as_of=${asOf}&source_system=csv_demo`,
    ).body as AccountViewResponse;

  it.each([
    ['CUST-007', '2026-09-18'],
    ['CUST-015', '2026-09-18'],
    ['CUST-050', '2026-09-18'],
    ['CUST-002', '2026-09-18'],
    ['CUST-007', '2026-09-19'],
  ])(
    '%s at %s hashes to its account_hash under canonical_json and carries the pinned fingerprint',
    (customer, asOf) => {
      const response = accountAt(customer, asOf);
      const digest = createHash('sha256')
        .update(canonicalJson(response.view), 'utf8')
        .digest('hex');
      expect(digest).toBe(response.account_hash);
      expect(response.view.customer.id).toBe(customer);
      expect(response.view.scope.as_of).toBe(asOf);
      expect(response.view.scope.layer1_fingerprint).toBe(PINNED_FINGERPRINT);
    },
  );

  it('name the stored brief of CUST-007, which briefs.json also holds', () => {
    const { view, references } = accountAt('CUST-007', '2026-09-18');
    const [brief] = recordedBriefs().map((exchange) => exchange.body as BriefBody & { id: string });
    expect(view.risk).toMatchObject({ state: 'ASSESSED', band: 'CRITICAL' });
    expect(references.briefs).toEqual([{ id: brief?.id, payload_hash: brief?.payload_hash }]);
  });

  it('hold no assessment and no brief at 2026-09-19, which nobody has assessed', () => {
    const { view, references } = accountAt('CUST-007', '2026-09-19');
    expect(view.risk).toEqual({
      state: 'UNASSESSED',
      band: 'UNASSESSED',
      executive_worthy: null,
      satisfied_rules: [],
      briefs: [],
    });
    expect(references).toEqual({ assessment_id: null, briefs: [] });
  });

  it('refuse an unknown customer, and a request that states no date', () => {
    const unknown = recorded(
      'accounts.json',
      'GET',
      '/api/v1/accounts/CUST-999?as_of=2026-09-18&source_system=csv_demo',
    );
    expect(unknown.status).toBe(404);
    expect(unknown.body).toMatchObject({ error: { code: 'CUSTOMER_NOT_FOUND' } });
    const undated = recorded('accounts.json', 'GET', '/api/v1/accounts/CUST-007');
    expect(undated.status).toBe(422);
    expect(undated.body).toMatchObject({
      error: { code: 'INVALID_REQUEST', details: [{ loc: ['query', 'as_of'], type: 'missing' }] },
    });
  });
});

describe('the recorded situations', () => {
  const at = (asOf: string) => recordedSituations<SituationsResponse>(asOf);
  const DATES = ['2026-09-18', '2026-05-06', '2026-12-09', '2026-01-15'];
  const flow = situationFlow();
  const flowViews = flow
    .filter((exchange) => exchange.method === 'GET')
    .map((exchange) => exchange.body as SituationsResponse);
  const shown = (response: SituationsResponse) =>
    response.situations.map((item) => [
      item.payload.object_ref,
      item.payload.outcome.state,
      item.payload.positions.map((position) => position.function).join(' '),
      item.decision_status,
    ]);

  it('hold what each date was recorded for, before anyone decided', () => {
    expect(DATES.map((asOf) => shown(at(asOf)))).toEqual([
      [['DEAL-001', 'DECIDED', 'FINANCE SALES SUPPORT', 'PENDING']],
      [
        ['DEAL-002', 'UNDECIDED', 'SALES SUPPORT', 'PENDING'],
        ['DEAL-001', 'DECIDED', 'FINANCE SALES', 'PENDING'],
      ],
      [['DEAL-001', 'DECIDED', 'SALES SUPPORT', 'PENDING']],
      [],
    ]);
  });

  it("carry the acceptance situation's hash at 2026-09-18, beside its stored churn brief", () => {
    const [situation] = at('2026-09-18').situations;
    expect(situation?.payload_hash).toMatch(/^1824f202/);
    expect(situation?.churn.assessment_id).not.toBeNull();
    expect(situation?.churn.briefs.map((brief) => brief.payload_hash)).toEqual([
      PAYLOAD_HASHES['CUST-007'],
    ]);
  });

  it('hash every payload to its payload_hash, over the pinned fingerprint', () => {
    const items = [...DATES.map(at), ...flowViews].flatMap((response) => response.situations);
    expect(items).toHaveLength(7);
    for (const { payload, payload_hash } of items) {
      const digest = createHash('sha256').update(canonicalJson(payload), 'utf8').digest('hex');
      expect(digest).toBe(payload_hash);
      expect(payload.scope.layer1_fingerprint).toBe(PINNED_FINGERPRINT);
    }
  });

  it('are refused in a newer shape, whichever object of the answer it is in', () => {
    const [answer] = flowViews.map((view) => structuredClone(view));
    const objects = (value: unknown): Record<string, unknown>[] => {
      if (value === null || typeof value !== 'object') return [];
      const inner = Object.values(value).flatMap(objects);
      return Array.isArray(value) ? inner : [value as Record<string, unknown>, ...inner];
    };
    const accepted = objects(answer).filter((object) => {
      object.newer = 1;
      const { success } = situationsResponse.safeParse(answer);
      delete object.newer;
      return success;
    });
    expect(accepted).toEqual([]);
    const [situation] = answer!.situations;
    Object.assign(situation!.payload, { situation_version: 2 });
    expect(situationsResponse.safeParse(answer).error?.issues[0]?.path).toEqual([
      ...['situations', 0, 'payload', 'situation_version'],
    ]);
  });

  it('refuse a request that states no date', () => {
    const undated = recorded('situations.json', 'GET', '/api/v1/situations');
    expect(undated.body).toMatchObject({
      error: { code: 'INVALID_REQUEST', details: [{ loc: ['query', 'as_of'], type: 'missing' }] },
    });
  });

  it('were decided on by requests of the shape this page sends', () => {
    for (const { request_body } of flow.filter((exchange) => exchange.method === 'POST')) {
      expect(situationDecisionRequest.safeParse(request_body).error?.issues ?? []).toEqual([]);
    }
  });

  it('answer every decision of the recorded flow, stored or refused', () => {
    const answers = flow
      .filter((exchange) => exchange.method === 'POST')
      .map((exchange) => {
        if (exchange.status === 201) {
          const { decision, approved_action } = exchange.body as SituationDecision;
          return `201 ${decision} ${approved_action}`;
        }
        const { code, details } = (
          exchange.body as { error: { code: string; details: { reason: string } | null } }
        ).error;
        return `${exchange.status} ${code}${details === null ? '' : ` ${details.reason}`}`;
      });
    expect(answers).toEqual([
      '201 APPROVED PAUSE_DEAL_PUSH_UNTIL_TICKETS_RESOLVED',
      '409 DECISION_CONFLICT SUPERSEDES_REQUIRED',
      '409 PAYLOAD_HASH_CONFLICT REQUEST_HASH_MISMATCH',
      '409 DECISION_CONFLICT PREDECESSOR_NOT_ON_BRIEF',
      '201 REJECTED null',
      '409 DECISION_CONFLICT PREDECESSOR_NOT_HEAD',
      '422 INVALID_REQUEST CHOICE_REQUIRED',
      '201 APPROVED PAUSE_DEAL_PUSH_UNTIL_TICKETS_RESOLVED',
      '404 SITUATION_NOT_FOUND',
    ]);
  });

  it('then show each decision with its situation, whose hash no decision moves', () => {
    expect(flowViews.map(shown)).toEqual([
      [['DEAL-001', 'DECIDED', 'FINANCE SALES SUPPORT', 'REJECTED']],
      [
        ['DEAL-002', 'UNDECIDED', 'SALES SUPPORT', 'APPROVED'],
        ['DEAL-001', 'DECIDED', 'FINANCE SALES', 'PENDING'],
      ],
    ]);
    const [assessed] = flowViews;
    expect(assessed?.situations[0]?.payload).toEqual(at('2026-09-18').situations[0]?.payload);
    expect(assessed?.situations[0]?.decisions).toEqual(
      flow
        .filter((exchange) => exchange.status === 201)
        .slice(0, 2)
        .map((item) => item.body),
    );
  });
});

describe('PROVENANCE.json', () => {
  const provenance = loadJson('PROVENANCE.json') as {
    commit: string;
    backend_paths: string[];
    backend_paths_clean: boolean;
    database: string;
    database_revision: string;
    as_of: string;
    source_system: string;
    recorded_at: string;
  };

  it('records a clean isolated database at the migration head, assessed at 2026-09-18', () => {
    expect(provenance.database).toMatch(/^[a-z][a-z0-9_]*_frontend_e2e$/);
    expect(provenance.database_revision).toBe(MIGRATION_HEAD);
    expect(provenance.as_of).toBe('2026-09-18');
    expect(provenance.source_system).toBe('csv_demo');
    expect(Number.isNaN(Date.parse(provenance.recorded_at))).toBe(false);
  });

  it('names a commit whose backend is the backend the fixtures still describe', () => {
    expect(provenance.backend_paths_clean).toBe(true);
    expect(provenance.backend_paths).toEqual([
      'app',
      'config',
      'migrations',
      'alembic.ini',
      'data',
    ]);
    const diff = execFileSync(
      'git',
      ['diff', '--stat', provenance.commit, '--', ...provenance.backend_paths],
      { cwd: REPO_ROOT, encoding: 'utf8' },
    );
    expect(diff).toBe('');
  });
});

describe('the generated OpenAPI types', () => {
  it('are exactly what openapi-typescript generates from the recorded schema', () => {
    const generated = execFileSync(
      process.execPath,
      ['node_modules/openapi-typescript/bin/cli.js', `${FIXTURE_DIR}openapi.json`],
      { cwd: `${REPO_ROOT}frontend`, encoding: 'utf8', stdio: ['ignore', 'pipe', 'ignore'] },
    );
    const committed = readFileSync(`${REPO_ROOT}frontend/src/api/generated/openapi.d.ts`, 'utf8');
    expect(committed).toBe(generated);
  });
});
