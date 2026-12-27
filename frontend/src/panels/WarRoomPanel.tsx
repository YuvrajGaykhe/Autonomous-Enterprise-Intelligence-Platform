/**
 * FINANCE_AGENT's panel, the War Room (VS-04 plan §2, §8): every deal on which two or more functions
 * want different things at the HUD's `as_of`, exactly as `GET /situations` computed and ordered them.
 *
 * An empty list says what was looked at. What became of a decision is kept here and not inside its
 * situation, so the message stays when the situation is gone.
 */

import { useQuery } from '@tanstack/react-query';
import type { ReactNode } from 'react';

import { callsBehind } from '@/api/queries';
import type { SituationsResponse } from '@/api/schemas/situations';
import { situationsQuery } from '@/api/situations';
import { COPY, fill } from '@/copy';
import { useShownDate } from '@/data/shownDate';
import { lookedAtWords } from '@/domain/situation';
import { EmptyState, ErrorState, LoadingState } from '@/states/states';

import { ApiXray } from './ApiXray';
import { AUTO_UNRESOLVED, Section } from './parts';
import { DecisionNotice, useSituationDecisions, type Draft } from './WarRoomDecision';
import { SituationArticle } from './WarRoomSituation';

/** What was looked at, and what the API says that this view cannot say. */
function Reach({ response }: { response: SituationsResponse }) {
  return (
    <>
      <Section id="war-room-looked-at" title="What was looked at">
        <p className="text-sm">{lookedAtWords(response.looked_at)}</p>
      </Section>
      <Section id="war-room-limitations" title="What this view cannot say">
        <ul aria-label="Limitations" className="list-disc space-y-1 pl-5 text-sm">
          {response.limitation_texts.map((limitation) => (
            <li key={limitation.code}>{limitation.text}</li>
          ))}
        </ul>
      </Section>
    </>
  );
}

interface StrayDraft {
  draft: Draft;
  /** Null when its situation is gone, undefined when the page cannot say. */
  now: null | undefined;
}

/** The drafts whose message the page must show by itself, because their situation is not on it. */
function strayDrafts(
  drafts: readonly Draft[],
  date: string | null,
  response: SituationsResponse | undefined,
): StrayDraft[] {
  const present = new Set(response?.situations.map((item) => item.payload.object_ref));
  return drafts.flatMap((draft): StrayDraft[] => {
    const now = draft.asOf === date && response !== undefined ? null : undefined;
    if (draft.asOf !== date) return draft.followed ? [{ draft, now }] : [];
    if (present.has(draft.objectRef)) return [];
    // A draft that was never sent has a message only once its situation is known to be gone.
    const touched = draft.choice !== null || draft.note.trim() !== '';
    return draft.phase.kind !== 'editing' || (now === null && touched) ? [{ draft, now }] : [];
  });
}

export function WarRoomPanel() {
  const date = useShownDate();
  const query = useQuery({ ...situationsQuery(date ?? ''), enabled: date !== null });
  // After a failed reload the older answer is not shown: nobody may decide on it.
  const response = query.isSuccess ? query.data.data : undefined;
  const decisions = useSituationDecisions(date, response?.situations ?? []);

  let body: ReactNode;
  if (date === null) {
    body = <EmptyState message={AUTO_UNRESOLVED} />;
  } else if (query.isError) {
    body = <ErrorState error={query.error} onRetry={() => void query.refetch()} />;
  } else if (response === undefined) {
    body = <LoadingState label="the situations" lines={6} />;
  } else {
    body = (
      <>
        {response.situations.length === 0 && (
          <EmptyState message={fill(COPY.situationNone, { date: response.scope.as_of })} />
        )}
        {response.situations.map((situation) => (
          <SituationArticle
            key={situation.payload.object_ref}
            situation={situation}
            decisions={decisions}
          />
        ))}
        <Reach response={response} />
      </>
    );
  }
  return (
    <div className="space-y-4">
      {strayDrafts(decisions.drafts, date, response).map(({ draft, now }) => (
        <DecisionNotice
          key={`${draft.asOf} ${draft.objectRef}`}
          draft={draft}
          now={now}
          onCheckAgain={() => decisions.checkAgain(draft)}
        />
      ))}
      {body}
      <ApiXray calls={callsBehind(query)} />
    </div>
  );
}
