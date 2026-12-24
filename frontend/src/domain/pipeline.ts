/**
 * What the pipeline panel shows of the pipeline view (pipeline screen plan §2).
 *
 * The API computed every figure. This module only joins names, picks the rows worth showing and
 * words the buckets that are no customer, employee or month. It adds, converts and ranks nothing,
 * and every order is the API's.
 */

import type { RiskBand } from '@/api/schemas/briefPayloadV1';
import type { PipelineView } from '@/api/schemas/pipeline';

import { BANDS } from './bands';
import { formatMoneyPadded, groupPadded } from './money';

export type Names = ReadonlyMap<string, string>;
export type OpenDeal = PipelineView['open_deals'][number];
export type CustomerBucket = PipelineView['by_customer'][number];
export type Measure = 'unweighted' | 'weighted';

/** Names by source id. The view covers one source system, so only its records are read. */
export function namesBySourceId(
  records: readonly { source_system: string; source_id: string; name: string }[],
  sourceSystem: string,
): Map<string, string> {
  return new Map(
    records
      .filter((record) => record.source_system === sourceSystem)
      .map((record) => [record.source_id, record.name]),
  );
}

/** The API's reserved bucket keys, in words. No record can have one of these as its id. */
const SPECIAL_KEYS: Names = new Map([
  ['UNASSIGNED', 'No owner stated'],
  ['UNRESOLVED', 'Stated owner is not in Layer 1'],
  ['UNLINKED', 'No customer in Layer 1'],
  ['UNASSESSED', 'Risk not assessed'],
  ['OVERDUE', 'Expected before this date'],
  ['LATER', 'Later than these months'],
  ['UNDATED', 'No expected close date'],
]);

const NO_NAME = 'Name not in Layer 1';

/** A bucket's or holder's words: a special key's meaning, else the record's name. */
export function labelFor(key: string, names: Names): string {
  return SPECIAL_KEYS.get(key) ?? names.get(key) ?? NO_NAME;
}

export interface Party {
  /** The id the deal states; null when it states none. */
  id: string | null;
  label: string;
}

function party(resolved: string | null, stated: string | null, names: Names): Party {
  if (resolved !== null) return { id: resolved, label: labelFor(resolved, names) };
  return { id: stated, label: stated === null ? 'None stated' : 'Not in Layer 1' };
}

export function dealCustomer(deal: OpenDeal, customers: Names): Party {
  return party(deal.customer, deal.customer_source_id, customers);
}

export function dealOwner(deal: OpenDeal, employees: Names): Party {
  return party(deal.owner, deal.owner_source_id, employees);
}

/** A deal's own amount in its own currency, or what is missing from it. */
export function statedAmount(deal: Pick<OpenDeal, 'amount' | 'currency'>): string {
  if (deal.amount === null) return 'No amount stated';
  if (deal.currency === null) return `${groupPadded(deal.amount)}, no currency stated`;
  return formatMoneyPadded({ amount: deal.amount, currency: deal.currency });
}

export function isRiskBand(key: string | null): key is RiskBand {
  return (BANDS as readonly (string | null)[]).includes(key);
}

/** Whether any assessment is stored for the view's date and snapshot. */
export function isAssessed(view: PipelineView): boolean {
  return !view.data_quality.some((note) => note.code === 'NO_ASSESSMENT_FOR_SCOPE');
}

export interface AtRiskRow {
  bucket: CustomerBucket;
  band: RiskBand;
}

/** The customers at WATCH or above with an open deal, in the API's order, with their bucket. */
export function atRiskRows(view: PipelineView): AtRiskRow[] {
  const byKey = new Map(view.by_customer.map((bucket) => [bucket.key, bucket]));
  return view.risk_coincidence.map((customerId) => {
    const bucket = byKey.get(customerId);
    if (bucket === undefined || !isRiskBand(bucket.band)) {
      throw new Error(`at-risk customer ${customerId} has no banded bucket`);
    }
    return { bucket, band: bucket.band };
  });
}

/** Open deals whose customer has no assessment, in a view where others have one. */
export function unassessedDealCount(view: PipelineView): number {
  return view.by_customer
    .filter((bucket) => bucket.band === 'UNASSESSED')
    .flatMap((bucket) => bucket.deal_ids).length;
}

const holdsDeals = (bucket: { deal_count: number }) => bucket.deal_count > 0;

/** The owners holding a deal, with the two ownerless buckets only when they hold one. */
export function ownerRows(view: PipelineView) {
  return view.by_owner.filter(holdsDeals);
}

/** Every month, so that a gap shows, and the other periods only when they hold a deal. */
export function closeRows(view: PipelineView) {
  return view.by_expected_close.filter((bucket) => bucket.kind === 'MONTH' || holdsDeals(bucket));
}

/**
 * The four bands once anything is assessed, and UNASSESSED and UNLINKED only when they hold a
 * deal. Before an assessment an empty band would read as "nobody is at risk", so none is shown.
 */
export function bandRows(view: PipelineView) {
  const assessed = isAssessed(view);
  return view.by_risk_band.filter(
    (bucket) => (assessed && isRiskBand(bucket.key)) || holdsDeals(bucket),
  );
}

export interface MissingRates {
  currencies: string;
  version: string;
}

/** What `409 FX_RATE_MISSING` names, or null when its details are not in the documented form. */
export function missingRates(details: unknown): MissingRates | null {
  const { currencies, rate_set_version: version } = Object(details) as Record<string, unknown>;
  if (!Array.isArray(currencies) || typeof version !== 'string') return null;
  return { currencies: currencies.join(', '), version };
}
