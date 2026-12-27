/**
 * What the War Room says about a situation, and the decision request on one (VS-04 plan §2, §3,
 * §8).
 *
 * The API found each situation, settled it and ordered it. This module picks the words and states
 * the request. It computes, ranks and converts nothing.
 */

import type {
  Situation,
  SituationCondition,
  SituationDecision,
  SituationDecisionRequest,
  SituationOutcome,
  SituationPosition,
  SituationsResponse,
} from '@/api/schemas/situations';

import { counted } from './counted';
import { chainHead, checkDecisionForm, type DecisionForm } from './decisionChain';

export type FunctionName = SituationPosition['function'];
export type ActionName = SituationPosition['proposed_action'];

export const FUNCTION_WORDS: Record<FunctionName, string> = {
  SUPPORT: 'Support',
  SALES: 'Sales',
  FINANCE: 'Finance',
};

export const ACTION_WORDS: Record<ActionName, string> = {
  ESCALATE_TO_ACCOUNT_OWNER_PER_SLA: 'Escalate to the account owner, as the SLA says',
  SCHEDULE_EXECUTIVE_SPONSOR_CALL: "Schedule an executive sponsor's call",
  ASSIGN_DEDICATED_SUPPORT_OWNER: 'Assign a dedicated support owner',
  PAUSE_DEAL_PUSH_UNTIL_TICKETS_RESOLVED: 'Pause the deal until the tickets are resolved',
  REVIEW_INVOICE_DISPUTE: 'Review the invoice dispute',
  ACCELERATE_DEAL_CLOSE: 'Close the deal faster',
  NO_ACTION: 'Take no action',
  RENEW_CONTRACT_BEFORE_DEAL: 'Renew the contract before pursuing the deal',
};

/** What one entry of a situation's history approved. A rejection approves nothing. */
export function approvedWords(action: ActionName | null): string {
  return action === null ? 'Approved: nothing.' : `Approved: ${ACTION_WORDS[action]}.`;
}

export type Standing = 'PREVAILED' | 'OVERRULED' | 'UNDECIDED';

export const STANDING_WORDS: Record<Standing, string> = {
  PREVAILED: 'Prevailed',
  OVERRULED: 'Overruled',
  UNDECIDED: 'Undecided',
};

/** How one position stands under the rules. A decision by a person does not change it. */
export function standingOf(position: SituationPosition, outcome: SituationOutcome): Standing {
  if (outcome.recommended_action === null) return 'UNDECIDED';
  return position.proposed_action === outcome.recommended_action ? 'PREVAILED' : 'OVERRULED';
}

const CONDITION_LABELS = new Map([
  ['support_band_at_least', 'Risk band at least'],
  ['open_sla_breach_high_count_at_least', 'High-priority tickets open past their target, at least'],
]);

/** A condition of the rule, with what was required and found. An unknown name stays as it is. */
export function conditionWords({ name, required, found, holds }: SituationCondition): string {
  const label = CONDITION_LABELS.get(name) ?? `${name}:`;
  return `${label} ${required}. Found: ${found}. ${holds ? 'Holds.' : 'Does not hold.'}`;
}

/** What was looked at, which explains a short list or an empty one. */
export function lookedAtWords({ open_deals, positions }: SituationsResponse['looked_at']): string {
  const each = positions.map(
    (item) => `${FUNCTION_WORDS[item.function]} has a position on ${item.open_deals}`,
  );
  return `${[`Looked at ${counted(open_deals, 'open deal')}`, ...each].join('. ')}.`;
}

export interface ActionChoice {
  action: ActionName;
  /** Who proposed it, and what it is. */
  label: string;
}

/** What an undecided situation can be approved as: each proposed action once, in the API's order. */
export function actionChoices(positions: readonly SituationPosition[]): ActionChoice[] {
  return [...new Set(positions.map((position) => position.proposed_action))].map((action) => {
    const who = positions
      .filter((position) => position.proposed_action === action)
      .map((position) => FUNCTION_WORDS[position.function]);
    return { action, label: `${who.join(' and ')}: ${ACTION_WORDS[action]}` };
  });
}

export interface SituationForm extends DecisionForm {
  /** The chosen position's action. Only an approval of an undecided situation reads it. */
  action: ActionName | null;
}

export type SituationFormCheck =
  { ok: true; request: SituationDecisionRequest } | { ok: false; problems: string[] };

/** The request the form states about the situation on the screen, or what stops it. */
export function buildSituationRequest(
  form: SituationForm,
  { asOf, sourceSystem, situation }: { asOf: string; sourceSystem: string; situation: Situation },
): SituationFormCheck {
  const { actor, note, problems } = checkDecisionForm(form);
  const { outcome, object_ref, positions } = situation.payload;
  let action: ActionName | null = null;
  if (form.decision === 'APPROVED') {
    action = outcome.recommended_action;
    if (action === null) {
      action =
        positions.find((item) => item.proposed_action === form.action)?.proposed_action ?? null;
      if (action === null) problems.push('Choose the position to approve.');
    }
  }
  if (form.decision === null || problems.length > 0) return { ok: false, problems };
  return {
    ok: true,
    request: {
      as_of: asOf,
      source_system: sourceSystem,
      object_ref,
      payload_hash: situation.payload_hash,
      actor,
      decision: form.decision,
      action,
      note,
      supersedes_id: chainHead(situation.decisions)?.id ?? null,
    },
  };
}

/** Whether a re-read history holds the decision that was sent (R-F-7). */
export function situationDecisionLanded(
  decisions: readonly SituationDecision[],
  sent: SituationDecisionRequest,
): SituationDecision | null {
  return (
    decisions.find(
      (item) =>
        item.supersedes_id === sent.supersedes_id &&
        item.actor === sent.actor &&
        item.decision === sent.decision &&
        item.note === sent.note &&
        item.payload_hash === sent.payload_hash &&
        // A settled situation may be approved without naming its recommendation.
        (sent.action === null || item.approved_action === sent.action),
    ) ?? null
  );
}
