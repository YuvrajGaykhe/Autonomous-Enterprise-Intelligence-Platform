/**
 * New hires (spec §9.13, D-F-4) and PIPELINE_AGENT's wall screen (pipeline screen plan §4): who is
 * welcomed next, what an agent is asked to do for its own request and its welcome, and the
 * screen's words from the recorded view.
 */

import { describe, expect, it } from 'vitest';

import type { PipelineViewResponse } from '@/api/schemas/pipeline';
import { LOOKS } from '@/domain/agentLook';
import { newcomer, ownWork } from '@/domain/director';
import { nextHire } from '@/domain/hiring';
import { pipelineScreen } from '@/domain/monitor';
import { FIXED_AGENTS, NEW_HIRES, ROOMS } from '@/domain/roster';
import { hiredKey } from '@/lib/storage';

import { recordedBody } from '../support/fixtures';

const { view } = recordedBody<PipelineViewResponse>(
  'pipeline.json',
  'GET',
  '/api/v1/pipeline/view?as_of=2026-09-18&source_system=csv_demo',
);

describe('new hires (§9.13)', () => {
  it('welcomes the first agent this browser has not met, then nobody', () => {
    expect(nextHire(['a', 'b'], () => false)).toBe('a');
    expect(nextHire(['a', 'b'], (id) => id === 'a')).toBe('b');
    expect(nextHire(['a', 'b'], () => true)).toBeNull();
  });

  it('welcomes PIPELINE_AGENT, ACCOUNT_AGENT, then FINANCE_AGENT, each once, but not one it has met', () => {
    const welcomes = (met: string[]) => {
      const order: string[] = [];
      for (;;) {
        const id = nextHire(NEW_HIRES, (each) => met.includes(each) || order.includes(each));
        if (id === null) return order;
        order.push(id);
      }
    };
    expect(welcomes([])).toEqual(['pipeline', 'account', 'finance']);
    expect(welcomes(['pipeline'])).toEqual(['account', 'finance']);
    expect(welcomes(['account'])).toEqual(['pipeline', 'finance']);
    expect(welcomes(['pipeline', 'account'])).toEqual(['finance']);
    expect(welcomes(['pipeline', 'account', 'finance'])).toEqual([]);
  });

  it('names only fixed agents that work in an open room, each with its own key', () => {
    for (const id of NEW_HIRES) {
      const agent = FIXED_AGENTS.find((each) => each.id === id);
      expect(ROOMS.find((room) => room.id === agent?.room)?.opensWith).toBeNull();
      expect(hiredKey(id)).toBe(`aiceohq.hired.${id}`);
    }
  });

  it('keeps a new hire idle at its desk, cheering only while it is welcomed', () => {
    expect(newcomer(false)).toMatchObject({ state: 'IDLE', place: { kind: 'desk' }, cheer: false });
    expect(newcomer(true)).toMatchObject({ state: 'IDLE', place: { kind: 'desk' }, cheer: true });
    expect(LOOKS[newcomer(true).state].glow).toBe(false);
  });

  it('works at the desk for an agent’s own request, under its caption', () => {
    expect(ownWork('READING…')).toEqual({
      state: 'WORKING',
      place: { kind: 'desk' },
      caption: 'READING…',
      carrying: false,
      cheer: false,
      arriveBy: null,
    });
  });
});

describe("PIPELINE_AGENT's wall screen", () => {
  it('shows the recorded view’s totals, whole, and its counts', () => {
    expect(pipelineScreen(view)).toEqual({
      title: 'PIPELINE 2026-09-18',
      rows: [
        { label: 'UNWEIGHTED', value: 'INR 73,442,577.10' },
        { label: 'WEIGHTED', value: expect.stringMatching(/^INR [\d,]+\.\d{2,}$/) as string },
        { label: 'OPEN DEALS', value: `${view.deal_counts.open} of ${view.deal_counts.total}` },
      ],
      rates: { currency: 'INR', date: view.fx.rate_as_of_date },
      footer: 'ILLUSTRATIVE RATES',
    });
  });

  it('says how many open deals the totals leave out', () => {
    const unvalued = { ...view, deal_counts: { ...view.deal_counts, open_unvalued: 2 } };
    expect(pipelineScreen(unvalued).rows.at(-1)).toEqual({ label: 'WITH NO VALUE', value: '2' });
  });
});
