/**
 * Deciding on a situation (VS-04 plan §8): the form, what became of each request, and what the
 * reader typed and chose.
 *
 * All of it is kept per date and deal at the panel's level, so a note never appears under another
 * deal or date, and a message outlives its situation. A choice also keeps the payload hash it was
 * made on and counts only while that hash is on the page: an approval can never be carried over to
 * facts nobody has seen.
 *
 * A request without a readable answer has an unknown outcome. The page then reads the situations
 * again, and offers a retry only when it knows that nothing was recorded (R-F-7). The API may
 * still finish such a request later, so every later history is searched for it too. The office's
 * stamp and corkboard belong to the risk brief, so nothing here touches them.
 */

import { useQueryClient } from '@tanstack/react-query';
import { RotateCw, Stamp } from 'lucide-react';
import { useId, useLayoutEffect, useRef, useState, type FormEvent, type ReactNode } from 'react';

import { invalidateAfterSituationDecision } from '@/api/queries';
import type {
  Situation,
  SituationDecision,
  SituationDecisionRequest,
} from '@/api/schemas/situations';
import { fetchSituations, recordSituationDecision } from '@/api/situations';
import { COPY } from '@/copy';
import { chainHead, type DecisionChoice } from '@/domain/decisionChain';
import {
  SITUATION_MESSAGES,
  classifyWriteFailure,
  failureRequestId,
  situationFailureMessage,
  type WriteFailure,
} from '@/domain/outcomes';
import {
  ACTION_WORDS,
  actionChoices,
  approvedWords,
  buildSituationRequest,
  situationDecisionLanded,
  type ActionName,
} from '@/domain/situation';
import { STORAGE_KEYS, readStored, writeStored } from '@/lib/storage';
import { ErrorState } from '@/states/states';
import { Button } from '@/ui/button';

import { ActorField, ChoiceField, NoteField, RequestId } from './DecisionPanel';

type Phase =
  | { kind: 'editing' }
  | { kind: 'sending' }
  | { kind: 'checking'; failure: WriteFailure }
  | { kind: 'check-failed'; error: unknown; sent: SituationDecisionRequest; failure: WriteFailure }
  /** `reread`: found in the history after an unknown outcome. */
  | { kind: 'recorded'; decision: SituationDecision; reread: boolean }
  | { kind: 'failed'; failure: WriteFailure; sent: SituationDecisionRequest }
  /** What the history said after an unknown outcome, when the decision was not in it. */
  | {
      kind: 'checked';
      result: 'not-recorded' | 'stale-head' | 'cannot-tell';
      sent: SituationDecisionRequest;
    };

interface Choice {
  decision: DecisionChoice | null;
  action: ActionName | null;
  /** The payload hash of the situation it was made on. */
  hash: string;
  /** The latest decision that was on the page then. */
  head: string | null;
}

/** What the reader typed, chose and sent about one deal at one date. */
export interface Draft {
  asOf: string;
  objectRef: string;
  objectName: string;
  note: string;
  /** Null until typed: the name this browser remembers is shown. */
  actor: string | null;
  choice: Choice | null;
  phase: Phase;
  /** Still without a known result when the reader moved to another date: its message follows. */
  followed: boolean;
}

/** No second request may start before the first one's result is known. */
const isLocked = ({ phase }: Draft) =>
  phase.kind === 'sending' || phase.kind === 'checking' || phase.kind === 'check-failed';

const draftKey = (asOf: string, objectRef: string) => `${asOf} ${objectRef}`;

const emptyDraft = ({ payload }: Situation): Draft => ({
  asOf: payload.scope.as_of,
  objectRef: payload.object_ref,
  objectName: payload.object_name,
  note: '',
  actor: null,
  choice: null,
  phase: { kind: 'editing' },
  followed: false,
});

const isStaleHead = ({ phase }: Draft) =>
  (phase.kind === 'failed' && phase.failure.kind === 'stale-head') ||
  (phase.kind === 'checked' && phase.result === 'stale-head');

/**
 * The draft beside the history now on the page. A request whose answer was lost can be recorded
 * after the check, and its retry is then refused because of it. Such a decision is in the history,
 * so it must not be offered again. A note that was changed since is kept.
 */
function withHistory(draft: Draft, { decisions }: Situation): Draft {
  const { phase } = draft;
  if (phase.kind !== 'checked' && !(phase.kind === 'failed' && isStaleHead(draft))) return draft;
  const landed = situationDecisionLanded(decisions, phase.sent);
  if (landed === null) return draft;
  return {
    ...draft,
    phase: { kind: 'recorded', decision: landed, reread: true },
    choice: null,
    note: draft.note.trim() === (landed.note ?? '') ? '' : draft.note,
  };
}

/** Where the situations are read again: what a refusal of this kind says is out of date. */
const REREAD = new Set<WriteFailure['kind']>([
  'stale-head',
  'defect',
  'brief-changed',
  'not-found',
]);

export interface SituationDecisions {
  drafts: readonly Draft[];
  draftOf: (situation: Situation) => Draft;
  edit: (situation: Situation, change: Partial<Draft>) => void;
  send: (situation: Situation, request: SituationDecisionRequest) => void;
  checkAgain: (draft: Draft) => void;
}

/** Every draft of this panel, and the one way to send one. */
export function useSituationDecisions(
  date: string | null,
  /** What the page shows now. */
  situations: readonly Situation[],
): SituationDecisions {
  const client = useQueryClient();
  const [drafts, setDrafts] = useState<Readonly<Record<string, Draft>>>({});
  const [shown, setShown] = useState(date);
  if (shown !== date) {
    setShown(date);
    setDrafts((all) =>
      Object.fromEntries(
        Object.entries(all).map(([key, draft]) => [key, { ...draft, followed: isLocked(draft) }]),
      ),
    );
  }
  for (const situation of situations) {
    const key = draftKey(situation.payload.scope.as_of, situation.payload.object_ref);
    const draft = drafts[key];
    if (draft === undefined) continue;
    if (withHistory(draft, situation) === draft) continue;
    setDrafts((all) => ({ ...all, [key]: withHistory(all[key] ?? draft, situation) }));
  }

  function change(key: string, part: Partial<Draft>) {
    setDrafts((all) => {
      const draft = all[key];
      return draft === undefined ? all : { ...all, [key]: { ...draft, ...part } };
    });
  }

  function edit(situation: Situation, part: Partial<Draft>) {
    const key = draftKey(situation.payload.scope.as_of, situation.payload.object_ref);
    setDrafts((all) => ({ ...all, [key]: { ...(all[key] ?? emptyDraft(situation)), ...part } }));
  }

  function recorded(key: string, decision: SituationDecision, reread: boolean) {
    change(key, { phase: { kind: 'recorded', decision, reread }, note: '', choice: null });
  }

  async function check(key: string, sent: SituationDecisionRequest, failure: WriteFailure) {
    change(key, { phase: { kind: 'checking', failure } });
    try {
      const { situations } = (await fetchSituations(sent.as_of)).data;
      const now = situations.find((item) => item.payload.object_ref === sent.object_ref);
      const landed = now === undefined ? null : situationDecisionLanded(now.decisions, sent);
      if (landed !== null) {
        recorded(key, landed, true);
      } else if (now?.payload_hash !== sent.payload_hash) {
        // The history of the situation that was decided on is no longer served.
        change(key, { phase: { kind: 'checked', result: 'cannot-tell', sent } });
      } else {
        const moved = (chainHead(now.decisions)?.id ?? null) !== sent.supersedes_id;
        change(key, {
          phase: { kind: 'checked', result: moved ? 'stale-head' : 'not-recorded', sent },
        });
      }
    } catch (error) {
      change(key, { phase: { kind: 'check-failed', error, sent, failure } });
      return;
    }
    await invalidateAfterSituationDecision(client);
  }

  async function submit(key: string, sent: SituationDecisionRequest) {
    writeStored(STORAGE_KEYS.actorName, sent.actor);
    try {
      recorded(key, (await recordSituationDecision(sent)).data, false);
    } catch (error) {
      const failure = classifyWriteFailure(error);
      if (failure.kind === 'unknown' || failure.kind === 'unreadable') {
        await check(key, sent, failure);
        return;
      }
      change(key, {
        phase: { kind: 'failed', failure, sent },
        ...(failure.kind === 'brief-changed' && { choice: null }),
      });
      if (!REREAD.has(failure.kind)) return;
    }
    await invalidateAfterSituationDecision(client);
  }

  return {
    drafts: Object.values(drafts),
    draftOf: (situation) =>
      drafts[draftKey(situation.payload.scope.as_of, situation.payload.object_ref)] ??
      emptyDraft(situation),
    edit,
    send: (situation, request) => {
      edit(situation, { phase: { kind: 'sending' } });
      void submit(draftKey(request.as_of, request.object_ref), request);
    },
    checkAgain: ({ asOf, objectRef, phase }) => {
      if (phase.kind === 'check-failed') {
        void check(draftKey(asOf, objectRef), phase.sent, phase.failure);
      }
    },
  };
}

/** The situation's payload hash as it is now; null when it is gone, undefined when not known. */
type Now = string | null | undefined;

function Alert({ children }: { children: ReactNode }) {
  return (
    <div role="alert" className="space-y-2 text-sm">
      {children}
    </div>
  );
}

function SmallButton({ label, onClick }: { label: string; onClick: () => void }) {
  return (
    <Button type="button" variant="outline" size="sm" onClick={onClick}>
      <RotateCw aria-hidden="true" />
      {label}
    </Button>
  );
}

/** What is said politely: a request in flight, and a decision that was recorded. */
function progressWords(phase: Phase, now: Now): string[] {
  switch (phase.kind) {
    case 'sending':
      return ['Recording your decision…'];
    case 'checking':
      return [
        ...(phase.failure.kind === 'unreadable' ? [SITUATION_MESSAGES.unreadable] : []),
        COPY.unknownOutcome,
      ];
    case 'recorded': {
      const { actor, approved_action, decision, payload_hash } = phase.decision;
      const moved = now !== undefined && now !== payload_hash;
      return [
        `Recorded: ${decision} by ${actor}. ${approvedWords(approved_action)}`,
        ...(phase.reread && !moved ? [SITUATION_MESSAGES.recorded] : []),
        ...(moved ? [COPY.situationMovedOn] : []),
      ];
    }
    default:
      return [];
  }
}

function KeptHint() {
  return (
    <p className="text-muted-foreground">
      The history is read again. Your decision and note are kept: send them again to supersede the
      latest decision.
    </p>
  );
}

function Outcome({
  draft,
  now,
  kept = false,
  onRetry,
  onCheckAgain,
}: {
  draft: Draft;
  now: Now;
  /** The choice still stands on the page's situation, so it can be sent as it is. */
  kept?: boolean;
  /** Absent when the form cannot be sent as it is, or is not on the page. */
  onRetry?: (() => void) | undefined;
  onCheckAgain: () => void;
}) {
  const { phase } = draft;
  const retry = onRetry && <SmallButton label="Retry" onClick={onRetry} />;
  const keptHint = kept && <KeptHint />;
  let alert: ReactNode = null;
  if (phase.kind === 'check-failed') {
    alert = (
      <>
        <Alert>
          <p>{SITUATION_MESSAGES.checkFailed}</p>
        </Alert>
        <ErrorState error={phase.error} />
        <SmallButton label="Check again" onClick={onCheckAgain} />
      </>
    );
  } else if (phase.kind === 'checked') {
    // A situation that is gone cannot be sent again. Its notice says so.
    alert = !(phase.result === 'not-recorded' && now === null) && (
      <Alert>
        {phase.result === 'cannot-tell' && <p>{SITUATION_MESSAGES.cannotTell}</p>}
        {phase.result === 'stale-head' && (
          <>
            <p>{SITUATION_MESSAGES.staleHead}</p>
            {keptHint}
          </>
        )}
        {phase.result === 'not-recorded' && (
          <>
            <p>{SITUATION_MESSAGES.notRecorded}</p>
            {retry}
          </>
        )}
      </Alert>
    );
  } else if (
    phase.kind === 'failed' &&
    // The refusal of a stored copy is about that copy only, not about the situation after it.
    !(
      phase.failure.kind === 'payload-mismatch' &&
      now !== undefined &&
      now !== phase.sent.payload_hash
    )
  ) {
    const { failure } = phase;
    alert = (
      <Alert>
        <p>{situationFailureMessage(failure)}</p>
        {failure.kind === 'invalid' && failure.fields.length > 0 && (
          <ul className="list-disc pl-5 font-mono text-xs">
            {failure.fields.map((field) => (
              <li key={field}>{field}</li>
            ))}
          </ul>
        )}
        {failure.kind === 'stale-head' && keptHint}
        {failure.kind === 'brief-changed' && typeof now === 'string' && (
          <p className="text-muted-foreground">
            The situation is read again. Your note is kept: choose again on what it now says.
          </p>
        )}
        <p>
          <RequestId id={failureRequestId(failure)} />
        </p>
        {failure.kind === 'nothing-written' && retry}
      </Alert>
    );
  }
  return (
    <>
      <div role="status" className="space-y-1 text-sm">
        {progressWords(phase, now).map((words) => (
          <p key={words}>{words}</p>
        ))}
      </div>
      {alert}
    </>
  );
}

/** Whether the outcome itself already says that the situation is gone, or needs no such word. */
function saysEnough({ phase }: Draft): boolean {
  return (
    phase.kind === 'recorded' ||
    (phase.kind === 'failed' &&
      situationFailureMessage(phase.failure) === SITUATION_MESSAGES.gone) ||
    (phase.kind === 'checked' && phase.result === 'cannot-tell')
  );
}

/** What became of a decision whose situation is not on the page, with the typed note. */
export function DecisionNotice({
  draft,
  now,
  onCheckAgain,
}: {
  draft: Draft;
  now: null | undefined;
  onCheckAgain: () => void;
}) {
  const ref = useRef<HTMLElement>(null);
  const titleId = useId();
  // The form that held the focus went with its situation; its message takes the focus over.
  useLayoutEffect(() => {
    if (document.activeElement === document.body) ref.current?.focus();
  }, []);
  const gone = now === null && !isLocked(draft) && !saysEnough(draft);
  return (
    <section
      ref={ref}
      tabIndex={-1}
      aria-labelledby={titleId}
      className="space-y-2 rounded-xl border border-band-watch bg-band-watch/15 p-4 wrap-anywhere"
    >
      <p id={titleId} className="text-sm font-semibold">
        {draft.objectName} ({draft.objectRef}), {draft.asOf}
      </p>
      <Outcome
        draft={draft}
        now={now}
        onCheckAgain={() => {
          ref.current?.focus();
          onCheckAgain();
        }}
      />
      {gone && (
        <Alert>
          <p>{SITUATION_MESSAGES.gone}</p>
        </Alert>
      )}
      {draft.note.trim() !== '' && (
        <p className="text-sm whitespace-pre-wrap">Your note: {draft.note}</p>
      )}
    </section>
  );
}

/** Which position an approval approves. A rejection approves none, so it closes the choice. */
function PositionField({
  situation,
  value,
  isRejecting,
  onChange,
}: {
  situation: Situation;
  value: ActionName | null;
  isRejecting: boolean;
  onChange: (action: ActionName) => void;
}) {
  const name = useId();
  return (
    <fieldset disabled={isRejecting} className="space-y-2 disabled:opacity-60">
      <legend className="mb-1 text-sm font-medium">The position to approve</legend>
      {actionChoices(situation.payload.positions).map(({ action, label }) => (
        <label
          key={action}
          className="flex cursor-pointer items-start gap-2 rounded-md border px-3 py-2 text-sm has-[:checked]:border-primary has-[:checked]:bg-muted has-[:checked]:font-medium"
        >
          <input
            type="radio"
            name={name}
            value={action}
            checked={value === action}
            onChange={() => onChange(action)}
            className="mt-0.5 accent-primary"
          />
          {label}
        </label>
      ))}
      {isRejecting && (
        <p className="text-xs text-muted-foreground">A rejection approves no position.</p>
      )}
    </fieldset>
  );
}

export function SituationDecisionForm({
  situation,
  decisions,
}: {
  situation: Situation;
  decisions: SituationDecisions;
}) {
  const { payload, payload_hash: hash } = situation;
  const { recommended_action: recommended } = payload.outcome;
  const draft = decisions.draftOf(situation);
  const { note, phase } = draft;
  const actor = draft.actor ?? readStored(STORAGE_KEYS.actorName) ?? '';
  const choice = draft.choice?.hash === hash ? draft.choice : null;
  const decision = choice?.decision ?? null;
  const action = choice?.action ?? null;

  const head = chainHead(situation.decisions)?.id ?? null;
  const button = useRef<HTMLButtonElement>(null);
  const radioName = useId();
  const locked = isLocked(draft);
  const refused =
    phase.kind === 'failed' &&
    phase.failure.kind === 'payload-mismatch' &&
    phase.sent.payload_hash === hash;
  const check = buildSituationRequest(
    { actor, decision, action, note },
    { asOf: payload.scope.as_of, sourceSystem: payload.scope.source_system, situation },
  );
  const ready = check.ok && !locked && !refused;
  const touched = choice !== null || note !== '';

  function submit() {
    // The fields close and a pressed Retry goes away, but this button stays where it is.
    button.current?.focus();
    if (ready) decisions.send(situation, check.request);
  }

  return (
    <form
      aria-label={`Record a decision on ${payload.object_name}`}
      onSubmit={(event: FormEvent) => {
        event.preventDefault();
        submit();
      }}
      className="max-w-2xl space-y-3"
    >
      {recommended !== null && (
        <p className="text-sm">
          To approve is to approve the recommendation:{' '}
          <span className="font-medium">{ACTION_WORDS[recommended]}</span>.
        </p>
      )}
      <fieldset disabled={locked || refused} className="space-y-3">
        {recommended === null && (
          <PositionField
            situation={situation}
            value={action}
            isRejecting={decision === 'REJECTED'}
            onChange={(next) =>
              decisions.edit(situation, { choice: { decision, action: next, hash, head } })
            }
          />
        )}
        <ChoiceField
          name={radioName}
          value={decision}
          onChange={(next) =>
            decisions.edit(situation, {
              choice: { decision: next, action: next === 'REJECTED' ? null : action, hash, head },
            })
          }
        />
        <NoteField value={note} onChange={(next) => decisions.edit(situation, { note: next })} />
        <ActorField value={actor} onChange={(next) => decisions.edit(situation, { actor: next })} />
      </fieldset>
      <p className="text-xs font-medium">{COPY.decisionDisclaimer}</p>
      {draft.choice !== null && choice === null && !locked && (
        <p role="alert" className="text-sm font-medium">
          {SITUATION_MESSAGES.choiceCleared}
        </p>
      )}
      {choice !== null && choice.head !== head && !locked && !isStaleHead(draft) && (
        <Alert>
          <p>{SITUATION_MESSAGES.staleHead}</p>
          {ready && <KeptHint />}
        </Alert>
      )}
      {touched && !check.ok && !locked && (
        <ul className="list-disc pl-5 text-xs text-muted-foreground">
          {check.problems.map((problem) => (
            <li key={problem}>{problem}</li>
          ))}
        </ul>
      )}
      {/* Never `disabled`, which would drop the focus that a sent decision leaves here. */}
      <Button
        ref={button}
        type="submit"
        aria-disabled={!ready}
        className="w-full aria-disabled:cursor-not-allowed aria-disabled:opacity-50"
      >
        <Stamp aria-hidden="true" />
        {phase.kind === 'sending' ? 'Recording…' : 'Record decision'}
      </Button>
      <Outcome
        draft={draft}
        now={hash}
        kept={ready}
        onRetry={ready ? submit : undefined}
        onCheckAgain={() => {
          button.current?.focus();
          decisions.checkAgain(draft);
        }}
      />
    </form>
  );
}
