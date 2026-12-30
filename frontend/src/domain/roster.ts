/**
 * The agent roster and the rooms (spec §9.1, §9.2, §9.13; the mapping is DIRECTED, the ids and
 * room names are PROPOSED, §8.1).
 *
 * The roster is the fixed VS-01 set, VS-02's PIPELINE_AGENT, VS-03's ACCOUNT_AGENT and VS-04's
 * FINANCE_AGENT, plus one connector agent per entry of `GET /sources`, in API order. Connectors are
 * never hard-coded.
 * Slices that have not shipped appear only as locked rooms (D-F-4).
 */

import { ROLE_LINES } from '@/copy';

export type AgentKind =
  | 'connector'
  | 'memory'
  | 'linker'
  | 'signals'
  | 'sales'
  | 'support'
  | 'reconciler'
  | 'briefWriter'
  | 'pipeline'
  | 'account'
  | 'finance'
  | 'ceo';

export type RoomId =
  | 'data-dock'
  | 'evidence-lab'
  | 'signals-desk'
  | 'analyst-bullpen'
  | 'debate-table'
  | 'brief-studio'
  | 'ceo-office'
  | 'break-area'
  | 'pipeline-room'
  | 'account-360'
  | 'war-room'
  | 'copilot-desk';

export interface Room {
  id: RoomId;
  name: string;
  /** The slice that opens a locked room; null for an open room. */
  opensWith: number | null;
}

/** Every room, open rooms first (§9.1). */
export const ROOMS: readonly Room[] = [
  { id: 'data-dock', name: 'Data Dock', opensWith: null },
  { id: 'evidence-lab', name: 'Evidence Lab', opensWith: null },
  { id: 'signals-desk', name: 'Signals Desk', opensWith: null },
  { id: 'analyst-bullpen', name: 'Analyst Bullpen', opensWith: null },
  { id: 'debate-table', name: 'Debate Table', opensWith: null },
  { id: 'brief-studio', name: 'Brief Studio', opensWith: null },
  { id: 'ceo-office', name: 'CEO Corner Office', opensWith: null },
  { id: 'break-area', name: 'Break Area', opensWith: null },
  { id: 'pipeline-room', name: 'Pipeline Room', opensWith: null },
  { id: 'account-360', name: 'Account 360', opensWith: null },
  { id: 'war-room', name: 'War Room', opensWith: null },
  { id: 'copilot-desk', name: 'Copilot Desk', opensWith: 5 },
];

export function isLocked(room: Room): boolean {
  return room.opensWith !== null;
}

const ROOM_NAMES = Object.fromEntries(ROOMS.map((room) => [room.id, room.name])) as Readonly<
  Record<RoomId, string>
>;

/** A room's name, as `ROOMS` has it. */
export function roomName(id: RoomId): string {
  return ROOM_NAMES[id];
}

/** ACCOUNT_AGENT's id. Its panel is the one whose address also names a customer. */
export const ACCOUNT_AGENT_ID = 'account';

/** FINANCE_AGENT's id. */
export const FINANCE_AGENT_ID = 'finance';

/**
 * The rooms that open a panel by their name, each with the agent whose panel it is (spec §19,
 * 2026-12-28): the room's sign opens it, and the room is named beside the agent.
 */
export const ROOM_PANELS: Readonly<Partial<Record<RoomId, string>>> = {
  'pipeline-room': 'pipeline',
  'account-360': ACCOUNT_AGENT_ID,
  'war-room': FINANCE_AGENT_ID,
};

/** The name of the room that opens this agent's panel; null when no room does. */
export function panelRoomName(agentId: string): string | null {
  const room = ROOMS.find(({ id }) => ROOM_PANELS[id] === agentId);
  return room?.name ?? null;
}

/**
 * The agents that joined after the office opened, by id, oldest first: each is welcomed once in
 * every browser (§9.13). The README's hiring checklist says when to add one.
 */
export const NEW_HIRES: readonly string[] = ['pipeline', ACCOUNT_AGENT_ID, FINANCE_AGENT_ID];

export interface Agent {
  /** The URL id (§8.1): a connector's source name, or a fixed id. */
  id: string;
  kind: AgentKind;
  /** The in-world name tag. */
  tag: string;
  /** The component the agent stands for. */
  module: string;
  role: string;
  room: RoomId;
}

/**
 * The fixed agents: VS-01's in an assessment's stage order (DERIVED, `app/decisions/assessment.py`),
 * then PIPELINE_AGENT, ACCOUNT_AGENT and FINANCE_AGENT, which have no part in an assessment, then
 * the CEO.
 */
export const FIXED_AGENTS: readonly Agent[] = [
  {
    id: 'memory',
    kind: 'memory',
    tag: 'MEMORY',
    module: 'Layer 1 PostgreSQL',
    role: ROLE_LINES.memory,
    room: 'data-dock',
  },
  {
    id: 'linker',
    kind: 'linker',
    tag: 'LINKER_AGENT',
    module: 'app/evidence/linker.py',
    role: ROLE_LINES.linker,
    room: 'evidence-lab',
  },
  {
    id: 'signals',
    kind: 'signals',
    tag: 'SIGNALS_AGENT',
    module: 'app/intelligence/signals.py, bands.py',
    role: ROLE_LINES.signals,
    room: 'signals-desk',
  },
  {
    id: 'sales',
    kind: 'sales',
    tag: 'SALES_AGENT',
    module: 'app/analysts/commercial.py',
    role: ROLE_LINES.sales,
    room: 'analyst-bullpen',
  },
  {
    id: 'support',
    kind: 'support',
    tag: 'SUPPORT_AGENT',
    module: 'app/analysts/support_risk.py',
    role: ROLE_LINES.support,
    room: 'analyst-bullpen',
  },
  {
    id: 'reconciler',
    kind: 'reconciler',
    tag: 'RECONCILER_AGENT',
    module: 'app/decisions/reconciler.py, policy.py, conflicts.py',
    role: ROLE_LINES.reconciler,
    room: 'debate-table',
  },
  {
    id: 'brief-writer',
    kind: 'briefWriter',
    tag: 'BRIEF_WRITER',
    module: 'app/decisions/brief.py, payload.py',
    role: ROLE_LINES.briefWriter,
    room: 'brief-studio',
  },
  {
    id: 'pipeline',
    kind: 'pipeline',
    tag: 'PIPELINE_AGENT',
    module: 'app/pipeline/*, app/fx/*',
    role: ROLE_LINES.pipeline,
    room: 'pipeline-room',
  },
  {
    id: ACCOUNT_AGENT_ID,
    kind: 'account',
    tag: 'ACCOUNT_AGENT',
    module: 'app/accounts/*',
    role: ROLE_LINES.account,
    room: 'account-360',
  },
  {
    id: FINANCE_AGENT_ID,
    kind: 'finance',
    tag: 'FINANCE_AGENT',
    module: 'app/situations/*',
    role: ROLE_LINES.finance,
    room: 'war-room',
  },
  {
    id: 'ceo',
    kind: 'ceo',
    tag: 'CEO',
    module: 'app/decisions/approval.py',
    role: ROLE_LINES.ceo,
    room: 'ceo-office',
  },
];

/** One connector agent for one configured source: `csv_demo` → `CSV_DEMO_AGENT`. */
export function connectorAgent(source: string): Agent {
  return {
    id: source,
    kind: 'connector',
    tag: `${source.toUpperCase()}_AGENT`,
    module: 'app/connectors/*',
    role: ROLE_LINES.connector,
    room: 'data-dock',
  };
}

/**
 * Whether a source is one of the local mock servers, by the backend's own source names
 * (`odoo_mock`, `rest_mock`). The hosted site cannot reach them (§16), so their panels say so.
 */
export function isMockSource(source: string): boolean {
  return source.endsWith('_mock');
}

/**
 * The roster: every source's connector in API order, then the fixed agents. A source whose name
 * is a fixed agent's id would be unreachable by URL, so the fixed agent keeps the id.
 */
export function rosterFor(sources: readonly { source: string }[]): Agent[] {
  const fixedIds = new Set(FIXED_AGENTS.map((agent) => agent.id));
  return [
    ...sources
      .filter((item) => !fixedIds.has(item.source))
      .map((item) => connectorAgent(item.source)),
    ...FIXED_AGENTS,
  ];
}

export function agentById(roster: readonly Agent[], id: string): Agent | null {
  return roster.find((agent) => agent.id === id) ?? null;
}

/**
 * The desk an evidence link points at in the office (§8.4): a support ticket at SUPPORT_AGENT's,
 * a document at LINKER_AGENT's. Other records point at no desk.
 */
export function evidenceDesk(entity: string): string | null {
  if (entity === 'support_tickets') return 'support';
  if (entity === 'documents') return 'linker';
  return null;
}
