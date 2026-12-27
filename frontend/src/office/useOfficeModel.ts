/**
 * The office's model (spec §9.2–§9.6, §8.7): each agent's state from the requests behind its
 * panel, SIGNALS_AGENT's board, the CEO's tray and corkboard. TanStack Query shares these requests
 * with the panels, so opening a panel reads what the office already loaded. The requests of
 * ACCOUNT_AGENT and FINANCE_AGENT are the exceptions: each panel makes its own, and the office only
 * watches.
 *
 * While a show plays (F4), its frame overrides the states of the agents it moves: WORKING, HANDOFF
 * or DONE, with the step's caption, where to be and when; the tray follows the deliveries; the
 * arrows are the show's. An agent the show leaves idle keeps its own state (WAITING, ERROR, the
 * loading bubble).
 *
 * Outside a show every agent is idle, in the Break Area, with two exceptions. PIPELINE_AGENT,
 * ACCOUNT_AGENT and FINANCE_AGENT work at their desks while their own requests are in flight. A new
 * hire waits at its desk to be welcomed.
 */

import { useQueries, useQuery } from '@tanstack/react-query';

import { describeFailure } from '@/api/failures';
import {
  assessmentQuery,
  briefQuery,
  decisionsQuery,
  healthQuery,
  pipelineQuery,
  queryKeys,
  sourceHealthQuery,
} from '@/api/queries';
import { useShownDate } from '@/data/shownDate';
import { useInbox, useSnapshotParam } from '@/data/useInbox';
import { useRoster } from '@/data/useRoster';
import { useSelectedRow, type SelectedRowState } from '@/data/useSelectedRow';
import { combine, officeStatus, type Readiness } from '@/domain/agentLook';
import { signalRows } from '@/domain/briefView';
import { pendingCount } from '@/domain/inbox';
import { pipelineScreen, signalsBoard } from '@/domain/monitor';
import type { Agent } from '@/domain/roster';
import { useAsOf } from '@/hud/useAsOf';
import { newcomer, ownWork, type Arrow, type Directive } from '@/domain/director';
import { useDirector } from '@/state/director';

import { usePanelRequest, type PanelRequest } from './usePanelRequest';
import type {
  AgentCue,
  BoardState,
  CorkNote,
  PipelineScreenState,
  StampCue,
  WorldAgent,
} from './worldTypes';

/** PIPELINE_AGENT's caption while its request is in flight. It states no value: none exists yet. */
export const PIPELINE_CAPTION = 'READING PIPELINE…';
/** ACCOUNT_AGENT's caption while its panel's request is in flight. It states no value either. */
export const ACCOUNT_CAPTION = 'READING ACCOUNT…';
/** FINANCE_AGENT's caption while its panel's request is in flight. It states no value either. */
export const SITUATIONS_CAPTION = 'READING SITUATIONS…';

/** An agent this browser has not met (§9.13). */
export interface Newcomer {
  agentId: string;
  /** Its ceremony is playing; until then it waits at its desk. */
  welcomed: boolean;
}

interface QueryLike<T> {
  isPending: boolean;
  isError: boolean;
  error: unknown;
  data: T | undefined;
}

function failureLine(error: unknown): string {
  const failure = describeFailure(error);
  return `${failure.message} (${failure.code})`;
}

/** A query as readiness; `problem` reads a failure the response itself reports. */
function fromQuery<T>(query: QueryLike<T>, problem?: (data: T) => string | null): Readiness {
  if (query.isError) return { kind: 'failed', reason: failureLine(query.error) };
  if (query.data === undefined) return { kind: 'loading' };
  const reason = problem?.(query.data) ?? null;
  return reason === null ? { kind: 'ready' } : { kind: 'failed', reason };
}

function selectionReadiness(selected: SelectedRowState): Readiness {
  if (selected.status === 'loading') return { kind: 'loading' };
  if (selected.status === 'error') return { kind: 'failed', reason: failureLine(selected.error) };
  return { kind: 'ready' };
}

export interface OfficeModel {
  agents: WorldAgent[];
  board: BoardState;
  pipelineScreen: PipelineScreenState;
  trayCount: number | null;
  notes: CorkNote[];
  arrows: readonly Arrow[];
  stamp: StampCue | null;
  /** The banner of the replay that plays; null when none does. */
  banner: string | null;
}

/** What the staff directory says of an agent the show moves. */
export function cueDetail(directive: Directive, fallback: string): string {
  switch (directive.state) {
    case 'WORKING':
      return `Working: ${directive.caption ?? ''}`;
    case 'HANDOFF':
      return directive.caption === null ? 'On the way' : `Handing over: ${directive.caption}`;
    case 'DONE':
      return 'Done';
    default:
      return directive.place.kind === 'desk' && fallback === 'Idle'
        ? 'Idle, at the desk'
        : fallback;
  }
}

export function useOfficeModel(newHires: readonly Newcomer[] = []): OfficeModel {
  const { roster } = useRoster();
  const [asOf] = useAsOf();
  const [snapshotParam] = useSnapshotParam();
  const inbox = useInbox(asOf, snapshotParam);
  const selected = useSelectedRow();
  const row = selected.status === 'ready' ? selected.row : null;

  const health = useQuery(healthQuery());
  const connectors = roster.filter((agent) => agent.kind === 'connector');
  const sourceHealth = useQueries({
    queries: connectors.map((agent) => sourceHealthQuery(agent.id)),
  });
  const brief = useQuery({ ...briefQuery(row?.briefId ?? ''), enabled: row !== null });
  const assessment = useQuery({
    ...assessmentQuery(row?.assessmentId ?? ''),
    enabled: row !== null,
  });
  const decisions = useQuery({ ...decisionsQuery(row?.briefId ?? ''), enabled: row !== null });
  // The pipeline follows the shown date, not the selected brief. Auto has no date until a run
  // resolves one; until then there is nothing to read, so its agent is idle.
  const pipelineDate = useShownDate();
  const pipeline = useQuery({
    ...pipelineQuery(pipelineDate ?? ''),
    enabled: pipelineDate !== null,
  });
  // Two agents' panels make their own requests. With no customer chosen there is no account to
  // read, and with no panel open there is nothing to watch, so each agent is idle.
  const account = usePanelRequest(queryKeys.accounts);
  const finance = usePanelRequest(queryKeys.situationLists);
  const ofItsPanel = ({ error }: PanelRequest): Readiness =>
    error === null ? { kind: 'ready' } : { kind: 'failed', reason: failureLine(error) };

  const connectorStates = new Map(
    sourceHealth.map((query, index) => [
      connectors[index]?.id,
      fromQuery(query, ({ data }) =>
        data.status === 'unhealthy' ? 'Its source reports unhealthy.' : null,
      ),
    ]),
  );
  const selection = selectionReadiness(selected);
  const onSelection = (query: QueryLike<unknown>) =>
    row === null ? selection : combine(selection, fromQuery(query));

  const readiness = (agent: Agent): Readiness => {
    switch (agent.kind) {
      case 'connector':
        return connectorStates.get(agent.id) ?? { kind: 'loading' };
      case 'memory':
        return fromQuery(health, ({ data }) =>
          data.status === 'healthy'
            ? null
            : `The API reports ${data.status}, database ${data.checks.database}.`,
        );
      case 'linker':
      case 'reconciler':
      case 'briefWriter':
        return onSelection(brief);
      case 'signals':
      case 'sales':
      case 'support':
        return onSelection(assessment);
      case 'pipeline':
        return pipelineDate === null ? { kind: 'ready' } : fromQuery(pipeline);
      case 'account':
        return ofItsPanel(account);
      case 'finance':
        return ofItsPanel(finance);
      case 'ceo':
        if (inbox.status === 'loading') return { kind: 'loading' };
        if (inbox.status === 'error') return { kind: 'failed', reason: failureLine(inbox.error) };
        return {
          kind: 'ready',
          pendingBriefs: inbox.status === 'ready' ? pendingCount(inbox.rows) : 0,
        };
    }
  };

  const show = useDirector((state) => state.show);
  const frame = useDirector((state) => state.frame);
  const stamp = useDirector((state) => state.stamp);
  const hired = (agent: Agent) => newHires.find(({ agentId }) => agentId === agent.id);
  /** What asks for an agent: a show first, then its own request, then its welcome. */
  const directiveFor = (agent: Agent): Directive | undefined => {
    const shown = show === null ? undefined : frame?.directives.get(agent.id);
    if (shown !== undefined) return shown;
    if (agent.kind === 'pipeline' && pipeline.isFetching) return ownWork(PIPELINE_CAPTION);
    if (agent.kind === 'account' && account.reading) return ownWork(ACCOUNT_CAPTION);
    if (agent.kind === 'finance' && finance.reading) return ownWork(SITUATIONS_CAPTION);
    const newHire = hired(agent);
    return newHire === undefined ? undefined : newcomer(newHire.welcomed);
  };
  const agents = roster.map((agent): WorldAgent => {
    const status = officeStatus(readiness(agent));
    const directive = directiveFor(agent);
    if (directive === undefined) return { agent, ...status };
    const cue: AgentCue = {
      place: directive.place,
      caption: directive.caption,
      carrying: directive.carrying,
      cheer: directive.cheer,
      arriveBy:
        show === null || directive.arriveBy === null
          ? null
          : show.startedAt + directive.arriveBy * 1000,
    };
    const welcome = hired(agent)?.welcomed === true ? { welcome: true as const } : {};
    return directive.state === 'IDLE'
      ? { agent, ...status, ...welcome, detail: cueDetail(directive, status.detail), cue }
      : {
          agent,
          state: directive.state,
          bubble: status.bubble,
          detail: cueDetail(directive, status.detail),
          cue,
        };
  });

  let board: BoardState;
  if (row === null) {
    board =
      selected.status === 'loading'
        ? { kind: 'loading' }
        : selected.status === 'error'
          ? { kind: 'error' }
          : { kind: 'empty' };
  } else if (assessment.isError) {
    board = { kind: 'error' };
  } else if (assessment.data === undefined) {
    board = { kind: 'loading' };
  } else {
    const detail = assessment.data.data;
    board = {
      kind: 'ready',
      board: signalsBoard(detail.customer_source_id, detail.band, signalRows(detail.signals)),
    };
  }

  let screen: PipelineScreenState;
  if (pipelineDate === null) screen = { kind: 'undated' };
  else if (pipeline.isError) screen = { kind: 'error' };
  else if (pipeline.data === undefined) screen = { kind: 'loading' };
  else screen = { kind: 'ready', screen: pipelineScreen(pipeline.data.data.view) };

  return {
    agents,
    board,
    pipelineScreen: screen,
    trayCount: frame?.trayCount ?? (inbox.status === 'ready' ? inbox.rows.length : null),
    notes: (decisions.data?.data ?? []).map((decision, index) => ({
      ordinal: index + 1,
      decision: decision.decision,
    })),
    arrows: frame?.arrows ?? [],
    stamp,
    banner: show?.kind === 'replay' ? show.banner : null,
  };
}
