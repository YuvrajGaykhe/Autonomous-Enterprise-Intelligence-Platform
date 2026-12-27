/**
 * The situations between functions (spec §6.3; VS-04 plan §5.3). The API works them out on every
 * request and stores nothing until somebody decides on one.
 *
 * Only the War Room's panel imports this file, so its schema is downloaded with the panel and not
 * on the first load. The query's key and its invalidation are in `queries.ts` with every other.
 */

import { queryOptions } from '@tanstack/react-query';

import { getJson, postJson, type RequestOptions } from './client';
import { queryKeys } from './queries';
import { SOURCE_SYSTEM } from './risk';
import {
  situationDecisionResponse,
  situationsResponse,
  type SituationDecisionRequest,
} from './schemas/situations';

export function fetchSituations(asOf: string, options: RequestOptions = {}) {
  const query = new URLSearchParams({ as_of: asOf, source_system: SOURCE_SYSTEM });
  return getJson(`/api/v1/situations?${query.toString()}`, situationsResponse, options);
}

/** Record one decision on a situation as it was shown. Never retried automatically (R-F-7). */
export function recordSituationDecision(
  request: SituationDecisionRequest,
  options: RequestOptions = {},
) {
  return postJson('/api/v1/situations/decisions', request, situationDecisionResponse, options);
}

export function situationsQuery(asOf: string) {
  return queryOptions({
    queryKey: queryKeys.situations(asOf),
    queryFn: async ({ signal }) => {
      const result = await fetchSituations(asOf, { signal });
      return { data: result.data, calls: [result.call] };
    },
  });
}
