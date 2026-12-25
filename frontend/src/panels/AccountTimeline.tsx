/**
 * The account panel's timeline (VS-03 plan §2, A4): what is dated up to `as_of`, then what is
 * dated after it. Every event says whether its date is recorded, planned or worked out.
 */

import type { AccountView } from '@/api/schemas/accounts';
import {
  BASIS_WORDS,
  EVENT_WORDS,
  eventTitle,
  laterWords,
  type AccountEvent,
} from '@/domain/account';

import { AccountSection, Words } from './AccountParts';
import { mono } from './BriefDetail';
import { RecordLink } from './evidence';

function Event({ view, event }: { view: AccountView; event: AccountEvent }) {
  const title = eventTitle(view, event);
  return (
    <li className="grid grid-cols-[5.5rem_1fr] items-baseline gap-x-3 text-sm">
      <span className={mono}>{event.date}</span>
      <span className="flex min-w-0 flex-wrap items-baseline gap-x-2">
        <span>
          <span className="font-medium">{EVENT_WORDS[event.kind]}</span>
          {title !== null && `: ${title}`}
        </span>
        <RecordLink entity={event.entity} id={event.id} sourceSystem={view.scope.source_system} />
        <span className="text-xs text-muted-foreground">{BASIS_WORDS[event.basis]}</span>
      </span>
    </li>
  );
}

function Events({
  view,
  title,
  events,
  empty,
}: {
  view: AccountView;
  title: string;
  events: readonly AccountEvent[];
  empty: string;
}) {
  return (
    <div className="space-y-2">
      <h3 className="text-sm font-semibold">{title}</h3>
      {events.length === 0 ? (
        <p className="text-sm text-muted-foreground">{empty}</p>
      ) : (
        <ol aria-label={title} className="space-y-1.5">
          {events.map((event) => (
            <Event key={`${event.kind} ${event.id}`} view={view} event={event} />
          ))}
        </ol>
      )}
    </div>
  );
}

export function TimelineSection({ view }: { view: AccountView }) {
  const { timeline, scope } = view;
  const later = laterWords(view);
  return (
    <AccountSection
      view={view}
      name="timeline"
      footer={
        later !== null && (
          <p className="text-sm">
            <Words>{later}</Words>
          </p>
        )
      }
    >
      <Events
        view={view}
        title={`Up to ${scope.as_of}`}
        events={timeline.past}
        empty="No event is recorded up to this date."
      />
      <Events
        view={view}
        title={`After ${scope.as_of}`}
        events={timeline.ahead}
        empty="No date is planned or worked out after this date."
      />
    </AccountSection>
  );
}
