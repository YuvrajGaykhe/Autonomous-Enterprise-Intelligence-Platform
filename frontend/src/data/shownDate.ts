/** The date every panel and the office show: the chosen one, or the one Auto resolved to. */

import type { AsOf } from '@/domain/asOf';
import { useAsOf } from '@/hud/useAsOf';
import { useSession, type LastRun } from '@/state/session';

/** The date the inbox shows: the chosen one, or the one this session's Auto run resolved to. */
export function shownDate(asOf: AsOf, lastRun: LastRun | null): string | null {
  if (asOf.kind === 'date') return asOf.date;
  return lastRun?.requested.kind === 'auto' ? lastRun.asOf : null;
}

/** `shownDate` for the page now; null under Auto until a run of this session resolves a date. */
export function useShownDate(): string | null {
  const [asOf] = useAsOf();
  return shownDate(
    asOf,
    useSession((state) => state.lastRun),
  );
}
