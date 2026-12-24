/**
 * What the office page hands the 3D world (spec §9). The world is a lazy chunk (§9.10), so the
 * page imports only these types from it: every value the world draws is computed here, from API
 * responses, before it crosses (D-F-1, AC-F-1).
 */

import type { AgentState, Bubble } from '@/domain/agentLook';
import type { Arrow, Place } from '@/domain/director';
import type { Board, PipelineScreen } from '@/domain/monitor';
import type { Agent } from '@/domain/roster';

/** What a show asks of an agent (§9.4–§9.6): where to be, and what it holds and says. */
export interface AgentCue {
  place: Place;
  /** The step's caption (§9.5), shown in the agent's bubble. */
  caption: string | null;
  carrying: boolean;
  cheer: boolean;
  /** When the walk there should be over, as `performance.now()` milliseconds; null: no hurry. */
  arriveBy: number | null;
}

export interface WorldAgent {
  agent: Agent;
  state: AgentState;
  bubble: Bubble;
  detail: string;
  /**
   * Absent when nothing asks for the agent: it is idle, in the Break Area (the owner's F4 ruling).
   * A show, the agent's own request in flight and its "NEW HIRE!" ceremony give it one.
   */
  cue?: AgentCue;
  /** The sign over it while its ceremony plays (§9.13). */
  welcome?: true;
}

/** The decision stamp on the CEO's desk (§9.5, the decision episode). */
export interface StampCue {
  /** Changes with every decision, so the same decision twice stamps twice. */
  id: number;
  decision: 'APPROVED' | 'REJECTED';
}

/** SIGNALS_AGENT's board: the selected customer's signals, or why there are none. */
export type BoardState =
  { kind: 'loading' } | { kind: 'empty' } | { kind: 'error' } | { kind: 'ready'; board: Board };

/** PIPELINE_AGENT's wall screen: the shown date's totals, or why there are none. */
export type PipelineScreenState =
  | { kind: 'loading' }
  /** Auto has no date until a run resolves one. */
  | { kind: 'undated' }
  | { kind: 'error' }
  | { kind: 'ready'; screen: PipelineScreen };

/** One decision on the selected brief, as the CEO's corkboard pins it (§8.6). */
export interface CorkNote {
  ordinal: number;
  decision: 'APPROVED' | 'REJECTED';
}

export interface WorldProps {
  agents: readonly WorldAgent[];
  board: BoardState;
  pipelineScreen: PipelineScreenState;
  /** The inbox's rows, for the paper in the CEO's tray; null until the inbox has loaded. */
  trayCount: number | null;
  /** The show's hand-off and conflict arrows (§9.3, §9.5). */
  arrows: readonly Arrow[];
  /** The latest decision's stamp, while it lands. */
  stamp: StampCue | null;
  notes: readonly CorkNote[];
  /** The agent whose panel is open. */
  openAgentId: string | null;
  highlightedAgentId: string | null;
  pixel: boolean;
  /** `?still=1`: nothing moves on its own, and the world renders on demand (§8.1). */
  still: boolean;
  /** `?perf=1`: the frame-time overlay, with every agent kept walking (§9.10). */
  perf: boolean;
  reducedMotion: boolean;
  onOpenAgent: (agentId: string) => void;
  onOpenInbox: () => void;
  /** The first frame has been drawn. */
  onReady: () => void;
  onContextLost: () => void;
}
