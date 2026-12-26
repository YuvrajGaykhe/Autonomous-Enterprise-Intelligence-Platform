/** Every agent on the roster, walked: what a hire can forget (frontend/README.md, "Hiring an agent"). */

import { readFileSync } from 'node:fs';

import { QueryClient } from '@tanstack/react-query';
import { describe, expect, it } from 'vitest';

import {
  invalidateAfterAssessment,
  invalidateAfterDecision,
  invalidateAfterIngestion,
  queryKeys,
} from '@/api/queries';
import { briefPayloadV1 } from '@/api/schemas/briefPayloadV1';
import type { AssessmentListItem, BriefResponse } from '@/api/schemas/risk';
import { ASSESSMENT_CAST } from '@/data/shows';
import { assessmentEpisode, participants } from '@/domain/episodes';
import { groupSnapshots, inboxRows } from '@/domain/inbox';
import { FIXED_AGENTS, NEW_HIRES, connectorAgent, type AgentKind } from '@/domain/roster';
import { rigFor } from '@/world/kit/characters';

import { REPO_ROOT, allRecordedBriefs, recordedAssessmentList } from '../support/fixtures';

/** Who was here when the office opened (F3). It never changes: everyone after them is a new hire. */
const OPENED_WITH = [
  'memory',
  'linker',
  'signals',
  'sales',
  'support',
  'reconciler',
  'brief-writer',
  'ceo',
];

describe('every agent on the roster', () => {
  it('who joined after the office opened is welcomed, oldest first', () => {
    expect(NEW_HIRES).toEqual(
      FIXED_AGENTS.map((agent) => agent.id).filter((id) => !OPENED_WITH.includes(id)),
    );
  });

  it('has its role line in Appendix A of the specification', () => {
    const spec = readFileSync(`${REPO_ROOT}CONTEXT/FRONTEND_SPECIFICATION.md`, 'utf8');
    const appendix = spec.slice(spec.indexOf('## Appendix A: fixed copy'));
    const missing = FIXED_AGENTS.filter((agent) => !appendix.includes(`\`${agent.role}\``));
    expect(missing.map((agent) => agent.tag)).toEqual([]);
  });

  it('works in a live assessment only if it takes a step in the recorded one', () => {
    const list = recordedAssessmentList<{ items: AssessmentListItem[] }>().items;
    const snapshot = groupSnapshots(list)[0]!;
    const briefs = new Map(
      allRecordedBriefs().map(({ body }) => [(body as BriefResponse).id, body as BriefResponse]),
    );
    const rows = inboxRows(snapshot, briefs, new Map());
    const brief = briefs.get(rows[0]!.briefId)!;
    const featured = { briefId: brief.id, payload: briefPayloadV1.parse(brief.payload) };
    const episode = assessmentEpisode({ asOf: '2026-09-18', list, snapshot, rows, featured });
    expect([...ASSESSMENT_CAST].sort()).toEqual(participants(episode).sort());
  });
});

/** The colours a body is drawn in. One id for all gives one skin and hair: only the role differs. */
function colours(kind: AgentKind): string[] {
  return [...new Set(rigFor('same', kind, 'stand')?.parts.map((part) => part.color))];
}

describe('every new hire', () => {
  it.each(NEW_HIRES)('%s has clothes and a prop no other agent has', (id) => {
    const { kind } = FIXED_AGENTS.find((agent) => agent.id === id)!;
    const others = new Set(
      [connectorAgent('csv_demo'), ...FIXED_AGENTS]
        .filter((agent) => agent.kind !== kind)
        .flatMap((agent) => colours(agent.kind)),
    );
    // A shirt, legs and at least one colour of its prop.
    expect(colours(kind).filter((colour) => !others.has(colour)).length).toBeGreaterThanOrEqual(3);
  });
});

type Event = 'decision' | 'assessment' | 'ingestion';

/** Every kind of request, and what makes its answer stale (§6.7). A new key must be added here. */
const STALE_AFTER = {
  health: [],
  sources: [],
  sourceHealth: [],
  runs: ['ingestion'],
  runErrors: [],
  metrics: ['ingestion'],
  entities: ['ingestion'],
  entityTotal: ['ingestion'],
  assessmentLists: ['decision', 'assessment'],
  assessments: ['decision', 'assessment'],
  assessment: [],
  brief: ['decision'],
  decisions: ['decision'],
  pipelineViews: ['assessment', 'ingestion'],
  pipeline: ['assessment', 'ingestion'],
  accounts: ['decision', 'assessment', 'ingestion'],
  account: ['decision', 'assessment', 'ingestion'],
} satisfies Record<keyof typeof queryKeys, Event[]>;

describe('every kind of request', () => {
  it.each([
    ['decision', (client: QueryClient) => invalidateAfterDecision(client, 'x')],
    ['assessment', invalidateAfterAssessment],
    ['ingestion', invalidateAfterIngestion],
  ] as const)('is reloaded after each %s that can change its answer', async (event, happens) => {
    const client = new QueryClient();
    const keys = Object.entries(queryKeys).map(([name, key]) => {
      const make = key as (...parts: string[]) => readonly string[];
      return [name, typeof key === 'function' ? make('x', 'x') : key] as const;
    });
    for (const [, key] of keys) client.setQueryData(key, {});
    await happens(client);
    const stale = keys.filter(([, key]) => client.getQueryState(key)?.isInvalidated);
    expect(stale.map(([name]) => name)).toEqual(
      Object.entries(STALE_AFTER)
        .filter(([, events]) => (events as Event[]).includes(event))
        .map(([name]) => name),
    );
  });
});
