/** Every agent on the roster, walked: what a hire can forget (frontend/README.md, "Hiring an agent"). */

import { readdirSync, readFileSync } from 'node:fs';

import { QueryClient } from '@tanstack/react-query';
import { describe, expect, it } from 'vitest';

import {
  invalidateAfterAssessment,
  invalidateAfterDecision,
  invalidateAfterIngestion,
  invalidateAfterSituationDecision,
  queryKeys,
} from '@/api/queries';
import { briefPayloadV1 } from '@/api/schemas/briefPayloadV1';
import type { AssessmentListItem, BriefResponse } from '@/api/schemas/risk';
import { ASSESSMENT_CAST } from '@/data/shows';
import { assessmentEpisode, participants } from '@/domain/episodes';
import {
  DOOR_WIDTH,
  ROOM_RECTS,
  WALL_LINES,
  officeFurniture,
  roomAt,
  seatsFor,
  type FurnitureItem,
} from '@/domain/floorPlan';
import { groupSnapshots, inboxRows } from '@/domain/inbox';
import {
  FIXED_AGENTS,
  NEW_HIRES,
  ROOMS,
  connectorAgent,
  isLocked,
  rosterFor,
  type AgentKind,
} from '@/domain/roster';
import {
  buildWalkGrid,
  centreOf,
  findPath,
  footprintBox,
  isFree,
  nearestFreeCell,
  type Point,
} from '@/domain/walkGrid';
import { rigFor } from '@/world/kit/characters';

import {
  FRONTEND_ROOT,
  REPO_ROOT,
  allRecordedBriefs,
  recordedAssessmentList,
} from '../support/fixtures';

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

const roster = rosterFor([
  { source: 'csv_demo' },
  { source: 'odoo_mock' },
  { source: 'rest_mock' },
]);
const seats = seatsFor(roster);
const furniture = officeFurniture(roster);
const openRooms = ROOMS.filter((room) => !isLocked(room)).map((room) => room.id);

type Box = readonly [number, number, number, number];
const meets = (a: Box, b: Box) => a[0] < b[2] && a[2] > b[0] && a[1] < b[3] && a[3] > b[1];

describe('every open room and every desk', () => {
  it('has an agent in every open room but the Break Area, and no agent in a locked one', () => {
    const staffed = new Set(roster.map((agent) => agent.room));
    // The Break Area is where those not at work go; nobody is stationed there.
    expect([...staffed].sort()).toEqual(openRooms.filter((id) => id !== 'break-area').sort());
  });

  it('gives every seated agent a chair, and a desk or a table in front of it', () => {
    const inFront = (item: FurnitureItem, x: number, z: number, facing: number) => {
      const [dx, dz] = [item.x - x, item.z - z];
      const ahead = dx * Math.sin(facing) + dz * Math.cos(facing);
      return (
        ahead > 0.5 && ahead < 1.6 && Math.abs(dx * Math.cos(facing) - dz * Math.sin(facing)) < 0.3
      );
    };
    for (const agent of roster) {
      const seat = seats.get(agent.id)!;
      if (seat.pose !== 'sit') continue;
      const here = furniture.filter((item) => item.room === agent.room);
      const chairs = here.filter(
        (item) =>
          (item.kind === 'chair' || item.kind === 'executiveChair') &&
          Math.hypot(item.x - seat.x, item.z - seat.z) < 0.2,
      );
      const desks = here.filter(
        (item) =>
          ['desk', 'executiveDesk', 'roundTable'].includes(item.kind) &&
          inFront(item, seat.x, seat.z, seat.facing),
      );
      expect([agent.tag, chairs.length, desks.length]).toEqual([agent.tag, 1, 1]);
    }
    // Only MEMORY, the archive's robot, and the connectors in the loading bay stand.
    expect(
      FIXED_AGENTS.filter((agent) => seats.get(agent.id)!.pose === 'stand').map(
        (agent) => agent.id,
      ),
    ).toEqual(['memory']);
  });

  const doorways = WALL_LINES.filter((line) => line.kind === 'inner').flatMap((line) =>
    line.doors.map((door) => {
      const point = (along: number, across: number): Point =>
        line.axis === 'x' ? [along, line.at + across] : [line.at + across, along];
      const zone: Box = [
        ...point(door - DOOR_WIDTH / 2, -0.6),
        ...point(door + DOOR_WIDTH / 2, 0.6),
      ];
      const sides = [-0.6, 0, 0.6].map((across) => point(door, across));
      return { name: `${line.axis}=${line.at} at ${door}`, zone, sides };
    }),
  );

  it('keeps every doorway free of furniture and open to walk through', () => {
    const grid = buildWalkGrid(furniture);
    expect(doorways.length).toBeGreaterThan(openRooms.length);
    for (const { name, zone, sides } of doorways) {
      const inTheWay = furniture.filter((item) => {
        const box = footprintBox(item);
        return box !== null && meets(box, zone);
      });
      expect(inTheWay.map((item) => `${item.kind} in ${name}`)).toEqual([]);
      for (const side of sides) expect(isFree(grid, side), name).toBe(true);
    }
  });

  it('lets every agent walk from the Break Area to its own seat, in its own room', () => {
    const grid = buildWalkGrid(furniture);
    for (const agent of roster) {
      const seat = seats.get(agent.id)!;
      expect(roomAt(seat.x, seat.z), agent.tag).toBe(agent.room);
      expect(findPath(grid, [27, 12], [seat.x, seat.z]), agent.tag).not.toBeNull();
      // A walk may leave a seat through furniture, so a seat shut in would still have one: the
      // open floor must be a step away.
      const [x, z] = centreOf(grid, nearestFreeCell(grid, [seat.x, seat.z])!);
      expect(Math.hypot(x - seat.x, z - seat.z), agent.tag).toBeLessThan(1.1);
    }
  });

  it('stands every piece of furniture whole inside its room, and none in another', () => {
    const pieces = furniture.flatMap((item) => {
      const box = footprintBox(item);
      return box === null ? [] : [{ name: `${item.kind} at ${item.x}, ${item.z}`, item, box }];
    });
    pieces.forEach(({ name, item, box }, index) => {
      const room = ROOM_RECTS[item.room];
      expect(box[0], name).toBeGreaterThan(room.x);
      expect(box[1], name).toBeGreaterThan(room.z);
      expect(box[2], name).toBeLessThan(room.x + room.width);
      expect(box[3], name).toBeLessThan(room.z + room.depth);
      const under = pieces.slice(index + 1).filter((other) => meets(box, other.box));
      expect(under.map((other) => `${other.name} in ${name}`)).toEqual([]);
    });
  });
});

describe('every lazily loaded panel', () => {
  /** What each `import()` in `src/` loads, but for the 3D world, which has a budget of its own. */
  const lazy = readdirSync(`${FRONTEND_ROOT}/src`, { recursive: true, encoding: 'utf8' })
    .filter((name) => /\.tsx?$/.test(name))
    .flatMap((name) => [
      ...readFileSync(`${FRONTEND_ROOT}/src/${name}`, 'utf8').matchAll(
        /\bimport\(\s*'([^']+)'\s*\)/g,
      ),
    ])
    .map((match) => match[1]!)
    .filter((path) => path !== '@/world/Office');

  it('has a file name that ends in Panel, and a budget in the bundle report', () => {
    const files = [...new Set(lazy.map((path) => path.split('/').at(-1)!))].sort();
    expect(files.filter((file) => !file.endsWith('Panel'))).toEqual([]);
    const report = readFileSync(`${FRONTEND_ROOT}/tools/bundle-report.ts`, 'utf8');
    const budgeted = [...report.matchAll(/^ {2}\['(\w+)', '[^']+'\],$/gm)].map((match) => match[1]);
    expect(budgeted.sort()).toEqual(files);
  });
});

type Event = 'decision' | 'assessment' | 'ingestion' | 'situationDecision';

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
  situationLists: ['decision', 'assessment', 'ingestion', 'situationDecision'],
  situations: ['decision', 'assessment', 'ingestion', 'situationDecision'],
} satisfies Record<keyof typeof queryKeys, Event[]>;

describe('every kind of request', () => {
  it.each([
    ['decision', (client: QueryClient) => invalidateAfterDecision(client, 'x')],
    ['assessment', invalidateAfterAssessment],
    ['ingestion', invalidateAfterIngestion],
    ['situationDecision', invalidateAfterSituationDecision],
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
