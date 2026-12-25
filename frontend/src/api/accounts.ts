/**
 * The customer account (spec §6.3; VS-03 plan §5). One read: the API computes the whole account on
 * every request and stores nothing. It needs a customer and a date.
 *
 * Only the account panel imports this file, so its schema is downloaded with the panel and not on
 * the first load. The query's key and its invalidation are in `queries.ts` with every other.
 */

import { queryOptions } from '@tanstack/react-query';

import { getJson, type RequestOptions } from './client';
import { queryKeys } from './queries';
import { SOURCE_SYSTEM } from './risk';
import { accountViewResponse } from './schemas/accounts';

export function fetchAccount(customerId: string, asOf: string, options: RequestOptions = {}) {
  const query = new URLSearchParams({ as_of: asOf, source_system: SOURCE_SYSTEM });
  return getJson(
    `/api/v1/accounts/${encodeURIComponent(customerId)}?${query.toString()}`,
    accountViewResponse,
    options,
  );
}

export function accountQuery(customerId: string, asOf: string) {
  return queryOptions({
    queryKey: queryKeys.account(customerId, asOf),
    queryFn: async ({ signal }) => {
      const result = await fetchAccount(customerId, asOf, { signal });
      return { data: result.data, calls: [result.call] };
    },
  });
}
