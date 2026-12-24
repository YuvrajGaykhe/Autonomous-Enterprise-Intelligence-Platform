/**
 * The pipeline panel's pure logic (pipeline screen plan §2), over the recorded views. A case the
 * demo data does not hold is made by changing a copy of the recorded view.
 */

import { describe, expect, it } from 'vitest';

import type { PipelineView, PipelineViewResponse } from '@/api/schemas/pipeline';
import { formatMoneyPadded, groupPadded } from '@/domain/money';
import {
  atRiskRows,
  bandRows,
  closeRows,
  dealCustomer,
  dealOwner,
  isAssessed,
  isRiskBand,
  labelFor,
  missingRates,
  namesBySourceId,
  ownerRows,
  statedAmount,
  unassessedDealCount,
  type OpenDeal,
} from '@/domain/pipeline';

import { recordedBody } from '../support/fixtures';

/** A fresh copy of the recorded view at a date. */
function viewAt(date: string): PipelineView {
  return recordedBody<PipelineViewResponse>(
    'pipeline.json',
    'GET',
    `/api/v1/pipeline/view?as_of=${date}&source_system=csv_demo`,
  ).view;
}
const assessed = () => viewAt('2026-09-18');
const unassessed = () => viewAt('2026-09-19');

function bucketOf<T extends { key: string }>(buckets: readonly T[], key: string): T {
  const found = buckets.find((bucket) => bucket.key === key);
  if (found === undefined) throw new Error(`no bucket ${key}`);
  return found;
}

const keys = (buckets: readonly { key: string }[]) => buckets.map((bucket) => bucket.key);
const firstDeal = () => assessed().open_deals[0] as OpenDeal;

describe('padded amounts', () => {
  it.each([
    ['73442577.1', 'INR 73,442,577.10'],
    ['32375999.45', 'INR 32,375,999.45'],
    ['499000', 'INR 499,000.00'],
    ['0', 'INR 0.00'],
    ['-12.5', 'INR -12.50'],
    ['1234.5678', 'INR 1,234.5678'],
  ])('%s reads %s', (amount, text) => {
    expect(formatMoneyPadded({ amount, currency: 'INR' })).toBe(text);
  });

  it('groups without a currency too', () => {
    expect(groupPadded('5361.4')).toBe('5,361.40');
  });
});

describe('names', () => {
  it('reads only the records of the view’s own source system', () => {
    const names = namesBySourceId(
      [
        { source_system: 'csv_demo', source_id: 'A', name: 'Ours' },
        { source_system: 'other', source_id: 'A', name: 'Theirs' },
      ],
      'csv_demo',
    );
    expect([...names]).toEqual([['A', 'Ours']]);
  });

  it('labels a record by its name, and a special key by its meaning', () => {
    const names = new Map([['A', 'Ours']]);
    expect(labelFor('A', names)).toBe('Ours');
    expect(labelFor('B', names)).toBe('Name not in Layer 1');
    expect(labelFor('UNASSIGNED', names)).toBe('No owner stated');
  });

  it('has words for every special key the recorded partitions hold', () => {
    const view = assessed();
    const special = [
      ...view.by_owner.filter((bucket) => bucket.kind !== 'EMPLOYEE'),
      ...view.by_expected_close.filter((bucket) => bucket.kind !== 'MONTH'),
      ...view.by_customer.filter((bucket) => bucket.kind !== 'CUSTOMER'),
      ...view.by_risk_band.filter((bucket) => !isRiskBand(bucket.key)),
    ];
    expect(new Set(keys(special)).size).toBe(7);
    for (const key of keys(special)) {
      expect(labelFor(key, new Map())).not.toBe('Name not in Layer 1');
    }
  });
});

describe('a deal', () => {
  it('names its customer and owner', () => {
    const deal = firstDeal();
    expect(dealCustomer(deal, new Map([['CUST-007', 'Meridian Textiles']]))).toEqual({
      id: 'CUST-007',
      label: 'Meridian Textiles',
    });
    expect(dealOwner(deal, new Map([['EMP-007', 'Vikram Pillai']]))).toEqual({
      id: 'EMP-007',
      label: 'Vikram Pillai',
    });
  });

  it('tells a key that names nobody from no key at all', () => {
    const deal = { ...firstDeal(), customer: null, owner: null, owner_source_id: null };
    expect(dealCustomer(deal, new Map())).toEqual({ id: 'CUST-007', label: 'Not in Layer 1' });
    expect(dealOwner(deal, new Map())).toEqual({ id: null, label: 'None stated' });
  });

  it('states its own amount, or what is missing from it', () => {
    expect(statedAmount({ amount: '96633.33', currency: 'EUR' })).toBe('EUR 96,633.33');
    expect(statedAmount({ amount: '5', currency: null })).toBe('5.00, no currency stated');
    expect(statedAmount({ amount: null, currency: 'EUR' })).toBe('No amount stated');
  });
});

describe('risk', () => {
  it('only the four band words are bands', () => {
    expect(['CRITICAL', 'ELEVATED', 'WATCH', 'NONE'].every(isRiskBand)).toBe(true);
    expect([null, 'UNASSESSED', 'UNLINKED'].some(isRiskBand)).toBe(false);
  });

  it('joins each at-risk customer to its bucket, in the API’s order', () => {
    const rows = atRiskRows(assessed()).map(({ bucket, band }) => [
      bucket.key,
      band,
      bucket.base.unweighted,
    ]);
    expect(rows).toEqual([
      ['CUST-007', 'CRITICAL', '455722.4'],
      ['CUST-036', 'WATCH', '499000'],
    ]);
    expect(atRiskRows(unassessed())).toEqual([]);
  });

  it('refuses an at-risk customer without a bucket, or without a band', () => {
    const missing = assessed();
    missing.risk_coincidence.push('nobody');
    expect(() => atRiskRows(missing)).toThrow('at-risk customer nobody');

    const unbanded = assessed();
    bucketOf(unbanded.by_customer, 'CUST-007').band = 'UNASSESSED';
    expect(() => atRiskRows(unbanded)).toThrow('at-risk customer CUST-007');
  });

  it('tells whether the date is assessed, and counts the deals left out', () => {
    expect(isAssessed(assessed())).toBe(true);
    expect(isAssessed(unassessed())).toBe(false);
    expect(unassessedDealCount(assessed())).toBe(0);
    expect(unassessedDealCount(unassessed())).toBe(30);
  });
});

describe('the rows of a breakdown', () => {
  it('keeps every month, and hides an empty special row', () => {
    expect(keys(closeRows(assessed()))).toEqual([
      ...['2026-09', '2026-10', '2026-11', '2026-12', '2027-01', '2027-02'],
      ...['2027-03', '2027-04', '2027-05', '2027-06', '2027-07', '2027-08'],
    ]);
    expect(keys(ownerRows(assessed()))).toEqual(['EMP-007', 'EMP-008', 'EMP-009', 'EMP-010']);
  });

  it('shows a special row that holds a deal', () => {
    const view = assessed();
    bucketOf(view.by_expected_close, 'OVERDUE').deal_count = 1;
    bucketOf(view.by_owner, 'UNASSIGNED').deal_count = 1;
    expect(keys(closeRows(view))[0]).toBe('OVERDUE');
    expect(keys(ownerRows(view)).at(-1)).toBe('UNASSIGNED');
  });

  it('shows the four bands once assessed, and no empty band before', () => {
    expect(keys(bandRows(assessed()))).toEqual(['CRITICAL', 'ELEVATED', 'WATCH', 'NONE']);
    expect(keys(bandRows(unassessed()))).toEqual(['UNASSESSED']);
  });
});

describe('a missing rate', () => {
  it('names the currencies and the rate set', () => {
    expect(missingRates({ currencies: ['CHF', 'JPY'], rate_set_version: '1' })).toEqual({
      currencies: 'CHF, JPY',
      version: '1',
    });
  });

  it.each([null, [], { currencies: 'CHF', rate_set_version: '1' }, { currencies: ['CHF'] }])(
    'reads nothing from %j',
    (details) => {
      expect(missingRates(details)).toBeNull();
    },
  );
});
