/**
 * What the War Room says of a situation, the request it sends on one, and what a refusal means
 * (VS-04 plan §3, §8), on the recorded situations and their decision flow.
 */

import { describe, expect, it } from 'vitest';

import { ApiError, ContractError, NetworkError, type ApiCall } from '@/api/client';
import {
  situationAction,
  type Situation,
  type SituationDecision,
  type SituationDecisionRequest,
  type SituationsResponse,
} from '@/api/schemas/situations';
import { MAX_ACTOR_CODE_POINTS, MAX_NOTE_CODE_POINTS, chainEntries } from '@/domain/decisionChain';
import {
  OUTCOME_MESSAGES,
  SITUATION_MESSAGES,
  classifyWriteFailure,
  situationFailureMessage,
} from '@/domain/outcomes';
import {
  ACTION_WORDS,
  FUNCTION_WORDS,
  actionChoices,
  approvedWords,
  buildSituationRequest,
  conditionWords,
  lookedAtWords,
  situationDecisionLanded,
  standingOf,
  type SituationForm,
} from '@/domain/situation';

import { recordedSituations, situationFlow } from '../support/fixtures';

const at = (asOf: string) => recordedSituations<SituationsResponse>(asOf);
const settled = at('2026-09-18').situations[0] as Situation;
const undecided = at('2026-05-06').situations[0] as Situation;
const flow = situationFlow();
const posts = flow.filter((item) => item.method === 'POST');
const sentBodies = posts.map((item) => item.request_body as SituationDecisionRequest);
/** DEAL-001 as the flow left it: approved, then rejected. */
const decided = (flow.find((item) => item.method === 'GET')?.body as SituationsResponse)
  .situations[0] as Situation;
const [first, second] = decided.decisions as [SituationDecision, SituationDecision];

const form = (over: Partial<SituationForm> = {}): SituationForm => ({
  actor: ' Fixture Recorder ',
  decision: 'APPROVED',
  note: ' Recorded by the fixture tool. ',
  action: null,
  ...over,
});
const build = (input: SituationForm, situation: Situation) =>
  buildSituationRequest(input, {
    asOf: situation.payload.scope.as_of,
    sourceSystem: 'csv_demo',
    situation,
  });
const request = (input: SituationForm, situation: Situation) => {
  const check = build(input, situation);
  if (!check.ok) throw new Error(check.problems.join(' '));
  return check.request;
};

describe('the request a situation form states', () => {
  it('is the recorded first approval, naming the recommendation of a settled one', () => {
    expect(request(form(), settled)).toEqual({
      ...sentBodies[0],
      action: 'PAUSE_DEAL_PUSH_UNTIL_TICKETS_RESOLVED',
    });
  });

  it('never approves anything but the recommendation of a settled situation', () => {
    expect(request(form({ action: 'ACCELERATE_DEAL_CLOSE' }), settled).action).toBe(
      'PAUSE_DEAL_PUSH_UNTIL_TICKETS_RESOLVED',
    );
  });

  it('supersedes the head of the history', () => {
    expect(request(form(), decided).supersedes_id).toBe(second.id);
  });

  it('approves the chosen position of an undecided one', () => {
    expect(request(form({ action: 'ACCELERATE_DEAL_CLOSE' }), undecided).action).toBe(
      'ACCELERATE_DEAL_CLOSE',
    );
  });

  it.each([null, 'RENEW_CONTRACT_BEFORE_DEAL' as const])(
    'needs a proposed position to approve an undecided one, not %s',
    (action) => {
      expect(build(form({ action }), undecided)).toEqual({
        ok: false,
        problems: ['Choose the position to approve.'],
      });
    },
  );

  it.each([settled, undecided])('rejects without any action, whatever was chosen', (situation) => {
    const sent = request(
      form({ decision: 'REJECTED', action: 'ACCELERATE_DEAL_CLOSE' }),
      situation,
    );
    expect([sent.decision, sent.action]).toEqual(['REJECTED', null]);
  });

  it('sends a blank note as no note', () => {
    expect(request(form({ note: '  ' }), settled).note).toBeNull();
  });

  it('refuses what the brief form refuses, in the same words', () => {
    expect(build(form({ decision: null, actor: ' ' }), settled)).toEqual({
      ok: false,
      problems: ['Choose Approve or Reject.', 'Enter your name.'],
    });
    const long = form({
      actor: 'a'.repeat(MAX_ACTOR_CODE_POINTS + 1),
      note: 'n'.repeat(MAX_NOTE_CODE_POINTS + 1),
    });
    expect(build(long, settled)).toEqual({
      ok: false,
      problems: [
        'Your name is longer than 255 characters.',
        'The note is longer than 2000 characters.',
      ],
    });
  });
});

describe('whether a decision that got no answer was recorded', () => {
  const approval = sentBodies[0] as SituationDecisionRequest;
  const chosen = sentBodies[7] as SituationDecisionRequest;

  it('finds it in the history, with the action named or left to the recommendation', () => {
    expect(situationDecisionLanded(decided.decisions, approval)).toEqual(first);
    expect(
      situationDecisionLanded(decided.decisions, { ...approval, action: first.approved_action }),
    ).toEqual(first);
    expect(situationDecisionLanded(decided.decisions, sentBodies[4]!)).toEqual(second);
  });

  it.each([
    { supersedes_id: '00000000-0000-4000-8000-000000000001' },
    { actor: 'Somebody else' },
    { decision: 'REJECTED' as const },
    { note: null },
    { payload_hash: '0'.repeat(64) },
    { action: 'ACCELERATE_DEAL_CLOSE' as const },
  ])('does not take another decision for it: %o', (difference) => {
    expect(situationDecisionLanded(decided.decisions, { ...approval, ...difference })).toBeNull();
  });

  it('finds nothing in an empty history', () => {
    expect(situationDecisionLanded([], chosen)).toBeNull();
  });
});

describe("a situation's history", () => {
  it('is numbered like a brief’s, each entry saying what it approved', () => {
    const entries = chainEntries(decided.decisions);
    expect(
      entries.map((entry) => [entry.mark, approvedWords(entry.decision.approved_action)]),
    ).toEqual([
      ['①', 'Approved: Pause the deal until the tickets are resolved.'],
      ['②', 'Approved: nothing.'],
    ]);
    expect(entries[1]?.supersedes).toEqual({ id: first.id, mark: '①' });
  });
});

describe('the words of a situation', () => {
  it('name every action and function the API can state', () => {
    expect(Object.keys(ACTION_WORDS).sort()).toEqual([...situationAction.options].sort());
    expect(Object.values(FUNCTION_WORDS)).toEqual(['Support', 'Sales', 'Finance']);
  });

  it('say which position prevailed and which were overruled', () => {
    const { positions, outcome } = settled.payload;
    expect(positions.map((item) => [item.function, standingOf(item, outcome)])).toEqual([
      ['FINANCE', 'OVERRULED'],
      ['SALES', 'OVERRULED'],
      ['SUPPORT', 'PREVAILED'],
    ]);
  });

  it('let no position of an undecided situation prevail', () => {
    const { positions, outcome } = undecided.payload;
    expect(positions.map((item) => standingOf(item, outcome))).toEqual(['UNDECIDED', 'UNDECIDED']);
  });

  it('state a condition with what was required and found', () => {
    expect(settled.payload.outcome.conditions.map(conditionWords)).toEqual([
      'Risk band at least ELEVATED. Found: CRITICAL. Holds.',
      'High-priority tickets open past their target, at least 1. Found: 3. Holds.',
    ]);
    expect(undecided.payload.outcome.conditions.map(conditionWords)).toContain(
      'Risk band at least ELEVATED. Found: WATCH. Does not hold.',
    );
  });

  it.each(['a_new_condition', 'toString'])('show the unknown condition %s by its name', (name) => {
    expect(conditionWords({ name, required: 2, found: 'none', holds: false })).toBe(
      `${name}: 2. Found: none. Does not hold.`,
    );
  });

  it('say what was looked at, in the API’s order and figures', () => {
    expect(lookedAtWords(at('2026-01-15').looked_at)).toBe(
      'Looked at 30 open deals. Finance has a position on 0. Sales has a position on 8. ' +
        'Support has a position on 0.',
    );
    expect(lookedAtWords({ open_deals: 1, positions: [] })).toBe('Looked at 1 open deal.');
  });

  it('offer each proposed action once, naming who proposed it', () => {
    const { positions } = undecided.payload;
    expect(actionChoices(positions).map((choice) => choice.label)).toEqual([
      'Sales: Close the deal faster',
      'Support: Pause the deal until the tickets are resolved',
    ]);
    const [sales, support] = positions;
    const agreeing = [sales!, support!, { ...support!, function: 'FINANCE' as const }];
    expect(actionChoices(agreeing).map((choice) => choice.label)).toEqual([
      'Sales: Close the deal faster',
      'Support and Finance: Pause the deal until the tickets are resolved',
    ]);
  });
});

describe('what a failed decision on a situation means', () => {
  const call: ApiCall = { method: 'POST', path: '/x', status: 409, durationMs: 1, requestId: 'r' };
  const refusals = posts
    .filter((item) => item.status >= 400)
    .map((item) => {
      const body = (item.body as { error: ConstructorParameters<typeof ApiError>[1] }).error;
      return new ApiError(item.status, body, body.request_id, call);
    });
  const said = (error: unknown) => {
    const failure = classifyWriteFailure(error);
    return [failure.kind, situationFailureMessage(failure)];
  };
  const refusal = (code: string, status: number, reason: string) =>
    new ApiError(status, { code, message: 'm', details: { reason }, request_id: 'r' }, 'r', call);

  it('is told for every recorded refusal', () => {
    expect(refusals.map(said)).toEqual([
      ['stale-head', SITUATION_MESSAGES.staleHead],
      ['brief-changed', SITUATION_MESSAGES.changed],
      ['defect', OUTCOME_MESSAGES.defect],
      ['stale-head', SITUATION_MESSAGES.staleHead],
      ['invalid', OUTCOME_MESSAGES.defect],
      ['not-found', SITUATION_MESSAGES.gone],
    ]);
  });

  it('is told for the refusals the flow could not record', () => {
    expect(said(refusal('DECISION_CONFLICT', 409, 'CONCURRENT_DECISION'))).toEqual([
      'stale-head',
      SITUATION_MESSAGES.staleHead,
    ]);
    expect(said(refusal('PAYLOAD_HASH_CONFLICT', 409, 'STORED_PAYLOAD_MISMATCH'))).toEqual([
      'payload-mismatch',
      SITUATION_MESSAGES.payloadMismatch,
    ]);
    expect(said(refusal('INTERNAL_ERROR', 500, 'x'))).toEqual([
      'nothing-written',
      OUTCOME_MESSAGES.nothingWritten,
    ]);
    expect(said(refusal('NOT_FOUND', 404, 'x'))).toEqual([
      'not-found',
      OUTCOME_MESSAGES.nothingWritten,
    ]);
    const fields = [{ loc: ['body', 'actor'], message: 'too long' }];
    const body = { code: 'INVALID_REQUEST', message: 'm', details: fields, request_id: 'r' };
    expect(said(new ApiError(422, body, 'r', call))).toEqual(['invalid', OUTCOME_MESSAGES.invalid]);
  });

  it('is unknown without an answer, or with one that cannot be read', () => {
    expect(said(new NetworkError('gone', false, call))).toEqual([
      'unknown',
      'The result is unknown. Checking what was recorded…',
    ]);
    expect(said(new ContractError('odd', [], call))).toEqual([
      'unreadable',
      SITUATION_MESSAGES.unreadable,
    ]);
  });

  it('never speaks of a brief', () => {
    const errors = [...refusals, new NetworkError('gone', false, call), new Error('x')];
    const messages = [...Object.values(SITUATION_MESSAGES), ...errors.map((e) => said(e)[1])];
    expect(messages.filter((message) => /brief/i.test(message as string))).toEqual([]);
  });
});
