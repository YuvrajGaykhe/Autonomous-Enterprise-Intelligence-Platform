/**
 * The customer that ACCOUNT_AGENT's panel shows (VS-03 plan §8), by source id. It is kept in the
 * URL as `customer`, so a link opens it, and the two views and a reload keep it.
 */

import { useCallback } from 'react';
import { useSearchParams } from 'react-router';

import { CUSTOMER_PARAM } from '@/domain/views';

export function useAccountCustomer(): [string | null, (customerId: string) => void] {
  const [params, setParams] = useSearchParams();
  const customer = params.get(CUSTOMER_PARAM);
  const choose = useCallback(
    (customerId: string) =>
      setParams((current) => {
        const updated = new URLSearchParams(current);
        updated.set(CUSTOMER_PARAM, customerId);
        return updated;
      }),
    [setParams],
  );
  return [customer === '' ? null : customer, choose];
}
