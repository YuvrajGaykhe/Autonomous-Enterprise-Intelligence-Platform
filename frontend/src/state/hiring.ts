/**
 * The "NEW HIRE!" ceremony's state (spec §9.13): which new agent waits to be welcomed, and whether
 * its ceremony is playing. An agent counts as met from the moment its ceremony begins, and this
 * browser remembers it. Without storage it is met for this page load only, so the ceremony plays
 * again on the next visit.
 */

import { create } from 'zustand';

import { HIRED, nextHire } from '@/domain/hiring';
import { NEW_HIRES } from '@/domain/roster';
import { hiredKey, readStored, writeStored } from '@/lib/storage';

export interface HiringState {
  /** The agent that waits for its ceremony, or is in it. */
  agentId: string | null;
  playing: boolean;
  /** The agents welcomed since the page loaded. */
  met: readonly string[];
  /** Look for an agent this browser has not met (the office calls it). */
  arrive: () => void;
  /** Begin the waiting agent's ceremony. */
  play: () => void;
  /** End the ceremony that plays, and look for the next new agent. */
  end: () => void;
}

export const initialHiring = {
  agentId: null,
  playing: false,
  met: [],
} satisfies Partial<HiringState>;

function next(met: readonly string[]): string | null {
  return nextHire(
    NEW_HIRES,
    (agentId) => met.includes(agentId) || readStored(hiredKey(agentId)) === HIRED,
  );
}

export const useHiring = create<HiringState>()((set) => ({
  ...initialHiring,
  arrive: () => set((state) => (state.playing ? {} : { agentId: next(state.met) })),
  play: () =>
    set((state) => {
      if (state.agentId === null || state.playing) return {};
      writeStored(hiredKey(state.agentId), HIRED);
      return { playing: true, met: [...state.met, state.agentId] };
    }),
  end: () => set((state) => (state.playing ? { playing: false, agentId: next(state.met) } : {})),
}));
