/**
 * One situation, whole (VS-04 plan §2, §3): the deal, what the rule recommends or that none settles
 * it, every position with its reason and citations, the rule, the churn brief beside it, the
 * history, and the form.
 *
 * An undecided situation never looks like a recommendation. Who prevailed and what holds is said in
 * words, never by colour only.
 */

import { CircleCheck, CircleHelp, CircleX, Scale, type LucideIcon } from 'lucide-react';
import { useId, type ReactNode } from 'react';
import { Link } from 'react-router';

import type { Situation, SituationEvidence, SituationPosition } from '@/api/schemas/situations';
import { useViewLinks } from '@/app/links';
import { COPY } from '@/copy';
import { shortFingerprint } from '@/domain/inbox';
import { SITUATION_MESSAGES } from '@/domain/outcomes';
import {
  ACTION_WORDS,
  FUNCTION_WORDS,
  STANDING_WORDS,
  conditionWords,
  standingOf,
  type Standing,
} from '@/domain/situation';
import { cn } from '@/lib/utils';

import { Words } from './AccountParts';
import { BandChip, DecisionStatusChip } from './chips';
import { DecisionChainView } from './DecisionChain';
import { EvidenceList, RecordLink } from './evidence';
import { AccountLink, Facts, mono } from './parts';
import { SituationDecisionForm, type SituationDecisions } from './WarRoomDecision';

/** More citations than this are folded away, under a line that says how many there are. */
const CITATIONS_IN_VIEW = 4;

function Part({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="space-y-2">
      <h3 className="text-sm font-semibold">{title}</h3>
      {children}
    </div>
  );
}

const STANDING_STYLE: Record<Standing, { icon: LucideIcon; className: string }> = {
  PREVAILED: { icon: CircleCheck, className: 'border-ok bg-ok/10' },
  OVERRULED: { icon: CircleX, className: 'bg-muted' },
  UNDECIDED: { icon: CircleHelp, className: 'border-band-watch bg-band-watch/15' },
};

function StandingChip({ standing }: { standing: Standing }) {
  const { icon: Icon, className } = STANDING_STYLE[standing];
  return (
    <span
      className={cn(
        'inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-xs font-semibold whitespace-nowrap',
        className,
      )}
    >
      <Icon aria-hidden="true" className="size-3.5" />
      {STANDING_WORDS[standing]}
    </span>
  );
}

function Citations({
  evidence,
  sourceSystem,
}: {
  evidence: readonly SituationEvidence[];
  sourceSystem: string;
}) {
  // A citation that needs two lines in a narrow card keeps to the left, as text does.
  const list = (
    <div className="[&_button]:text-left">
      <EvidenceList evidence={evidence} sourceSystem={sourceSystem} />
    </div>
  );
  if (evidence.length <= CITATIONS_IN_VIEW) return list;
  return (
    <details>
      <summary className="cursor-pointer text-xs font-medium">
        All {evidence.length} citations
      </summary>
      <div className="mt-1">{list}</div>
    </details>
  );
}

function PositionCard({
  position,
  standing,
  sourceSystem,
}: {
  position: SituationPosition;
  standing: Standing;
  sourceSystem: string;
}) {
  return (
    <li
      className={cn(
        'min-w-0 space-y-2 rounded-lg border p-3',
        standing === 'PREVAILED' && 'border-ok',
      )}
    >
      <p className="flex flex-wrap items-center justify-between gap-2">
        <span className="font-semibold">{FUNCTION_WORDS[position.function]}</span>
        <StandingChip standing={standing} />
      </p>
      <p className="text-sm font-medium">{ACTION_WORDS[position.proposed_action]}</p>
      <p className="text-sm text-muted-foreground">
        <Words>{position.rationale}</Words>
      </p>
      <Citations evidence={position.evidence} sourceSystem={sourceSystem} />
    </li>
  );
}

/** The outcome in one sentence, and for an undecided situation the API's reasons. */
function Headline({ outcome }: { outcome: Situation['payload']['outcome'] }) {
  if (outcome.recommended_action !== null) {
    return (
      <p className="flex items-start gap-2 rounded-lg border border-ok bg-ok/10 px-3 py-2">
        <Scale aria-hidden="true" className="mt-1 size-4 shrink-0" />
        <span>
          Rule <span className="font-mono text-sm">{outcome.rule}</span> recommends:{' '}
          <strong className="font-semibold">{ACTION_WORDS[outcome.recommended_action]}</strong>.
        </span>
      </p>
    );
  }
  return (
    <div className="flex items-start gap-2 rounded-lg border border-band-watch bg-band-watch/15 px-3 py-2">
      <CircleHelp aria-hidden="true" className="mt-1 size-4 shrink-0" />
      <div className="space-y-1">
        <p className="font-semibold">{COPY.situationUndecided}</p>
        {outcome.why.map((sentence) => (
          <p key={sentence} className="text-sm">
            {sentence}
          </p>
        ))}
      </div>
    </div>
  );
}

/** The rule that settled it, or the one that was tried, with its conditions and documents. */
function RulePart({ situation }: { situation: Situation }) {
  const { outcome, scope } = situation.payload;
  const settled = outcome.recommended_action !== null;
  return (
    <Part title={settled ? 'The rule that settles it' : 'The rule that was tried'}>
      {outcome.rule === null ? (
        <p className="text-sm">No rule names these positions together.</p>
      ) : (
        <p className="font-mono text-sm">{outcome.rule}</p>
      )}
      {outcome.rationale !== null && (
        <p className="text-sm">
          <Words>{outcome.rationale}</Words>
        </p>
      )}
      {outcome.rule !== null &&
        (outcome.conditions.length === 0 ? (
          <p className="text-sm text-muted-foreground">The rule states no condition.</p>
        ) : (
          <ul aria-label="Conditions" className="space-y-1 text-sm">
            {outcome.conditions.map((condition) => {
              const Icon = condition.holds ? CircleCheck : CircleX;
              return (
                <li key={condition.name} className="flex items-start gap-2">
                  <Icon
                    aria-hidden="true"
                    className={cn(
                      'mt-0.5 size-4 shrink-0',
                      condition.holds ? 'text-ok' : 'text-bad',
                    )}
                  />
                  <span className={condition.holds ? undefined : 'font-semibold'}>
                    {conditionWords(condition)}
                  </span>
                </li>
              );
            })}
          </ul>
        ))}
      {settled && (
        <div>
          <p className="text-xs text-muted-foreground">Documents the rule cites</p>
          <Citations evidence={outcome.evidence} sourceSystem={scope.source_system} />
        </div>
      )}
    </Part>
  );
}

function ChurnPart({ churn }: { churn: Situation['churn'] }) {
  const links = useViewLinks();
  return (
    <Part title="The customer's churn brief">
      {churn.assessment_id === null && <p className="text-sm">{COPY.situationUnassessed}</p>}
      {churn.assessment_id !== null && churn.briefs.length === 0 && (
        <p className="text-sm">{COPY.situationNoBrief}</p>
      )}
      {churn.briefs.length > 0 && (
        <ul aria-label="Churn briefs" className="space-y-1 text-sm">
          {churn.briefs.map((brief) => (
            <li key={brief.id} className="flex flex-wrap items-center gap-x-3 gap-y-1">
              <DecisionStatusChip status={brief.decision_status} />
              <Link className="underline" to={links.brief(brief.id)}>
                Open the churn brief
              </Link>
              <span className={`${mono} text-muted-foreground`}>
                policy {brief.policy_version}, hash {shortFingerprint(brief.payload_hash)}
              </span>
            </li>
          ))}
        </ul>
      )}
    </Part>
  );
}

function Technical({ situation }: { situation: Situation }) {
  const { payload, payload_hash: hash } = situation;
  const code = (value: string) => <span className={`${mono} break-all`}>{value}</span>;
  return (
    <details className="text-sm">
      <summary className="cursor-pointer font-medium">Technical details</summary>
      <div className="mt-2">
        <Facts
          rows={[
            ['Payload hash', code(hash)],
            ['Layer 1 fingerprint', code(payload.scope.layer1_fingerprint)],
            [
              'Rule files',
              code(
                `conflict_policy ${payload.rules.conflict_policy}, situation_rules ${payload.rules.situation_rules}`,
              ),
            ],
            [
              'Positions',
              <ul key="p" className={mono}>
                {payload.positions.map((position) => (
                  <li key={position.function}>
                    {position.function} {position.stance} {position.proposed_action}
                  </li>
                ))}
              </ul>,
            ],
          ]}
        />
      </div>
    </details>
  );
}

export function SituationArticle({
  situation,
  decisions,
}: {
  situation: Situation;
  decisions: SituationDecisions;
}) {
  const titleId = useId();
  const { payload } = situation;
  const { customer, outcome, scope } = payload;
  return (
    <article
      aria-labelledby={titleId}
      className="@container space-y-5 rounded-xl border bg-card p-5 text-foreground shadow-xs wrap-anywhere"
    >
      <header className="space-y-2">
        <div className="flex flex-wrap items-baseline gap-x-2">
          <h2 id={titleId} className="text-lg font-semibold">
            {payload.object_name}
          </h2>
          <RecordLink entity="deals" id={payload.object_ref} sourceSystem={scope.source_system} />
        </div>
        <dl className="flex flex-wrap items-center gap-x-6 gap-y-2 text-sm">
          <div className="flex flex-wrap items-baseline gap-x-2">
            <dt className="text-muted-foreground">Customer</dt>
            <dd className="flex flex-wrap items-baseline gap-x-2">
              <AccountLink customerId={customer.id} name={customer.name} />
              <RecordLink entity="customers" id={customer.id} sourceSystem={scope.source_system} />
            </dd>
          </div>
          <div className="flex items-center gap-x-2">
            <dt className="text-muted-foreground">Risk band</dt>
            <dd>
              <BandChip band={payload.risk_band} />
            </dd>
          </div>
          <div className="flex items-center gap-x-2">
            <dt className="text-muted-foreground">Decision</dt>
            <dd>
              <DecisionStatusChip status={situation.decision_status} />
            </dd>
          </div>
        </dl>
      </header>
      <Headline outcome={outcome} />
      <Part title="What each function wants">
        <ul aria-label="Positions" className="grid gap-3 @xl:auto-cols-fr @xl:grid-flow-col">
          {payload.positions.map((position) => (
            <PositionCard
              key={position.function}
              position={position}
              standing={standingOf(position, outcome)}
              sourceSystem={scope.source_system}
            />
          ))}
        </ul>
      </Part>
      <RulePart situation={situation} />
      <ChurnPart churn={situation.churn} />
      <Part title="Decisions on this situation">
        <DecisionChainView items={situation.decisions} empty={SITUATION_MESSAGES.noDecisions} />
      </Part>
      <Part title="Decide">
        <SituationDecisionForm situation={situation} decisions={decisions} />
      </Part>
      <Technical situation={situation} />
    </article>
  );
}
