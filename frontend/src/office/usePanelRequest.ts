/**
 * The request of an agent whose panel makes it, as the office sees it (spec §9.4; VS-03 and VS-04
 * plans §8). The panel asks; the office only watches the query cache under the request's key. So
 * the office requests no account and no situation, and each schema stays in its panel's own chunk.
 */

import { notifyManager, useIsFetching, useQueryClient, type QueryKey } from '@tanstack/react-query';
import { useCallback, useSyncExternalStore } from 'react';

export interface PanelRequest {
  /** The panel's request is in flight. */
  reading: boolean;
  /** Why the open panel could not be read; null when it could, or none is open. */
  error: Error | null;
}

export function usePanelRequest(queryKey: QueryKey): PanelRequest {
  const cache = useQueryClient().getQueryCache();
  const reading = useIsFetching({ queryKey }) > 0;
  const error = useSyncExternalStore(
    useCallback((onChange) => cache.subscribe(notifyManager.batchCalls(onChange)), [cache]),
    // Only an answer that a panel shows now is active: an old failure is not the agent's state.
    () => cache.findAll({ queryKey, type: 'active' })[0]?.state.error ?? null,
  );
  return { reading, error };
}
