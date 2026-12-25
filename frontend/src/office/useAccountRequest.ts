/**
 * ACCOUNT_AGENT's request as the office sees it (spec §9.4, VS-03 plan §8). Its panel asks for the
 * account; the office only watches the query cache. So the office requests no account, and the
 * account's schema stays in the panel's own chunk.
 */

import { notifyManager, useIsFetching, useQueryClient } from '@tanstack/react-query';
import { useCallback, useSyncExternalStore } from 'react';

import { queryKeys } from '@/api/queries';

export interface AccountRequest {
  /** An account is being read. */
  reading: boolean;
  /** Why the open panel's account could not be read; null when it could, or none is open. */
  error: Error | null;
}

export function useAccountRequest(): AccountRequest {
  const cache = useQueryClient().getQueryCache();
  const reading = useIsFetching({ queryKey: queryKeys.accounts }) > 0;
  const error = useSyncExternalStore(
    useCallback((onChange) => cache.subscribe(notifyManager.batchCalls(onChange)), [cache]),
    // Only an account that a panel shows now is active: an old failure is not the agent's state.
    () => cache.findAll({ queryKey: queryKeys.accounts, type: 'active' })[0]?.state.error ?? null,
  );
  return { reading, error };
}
