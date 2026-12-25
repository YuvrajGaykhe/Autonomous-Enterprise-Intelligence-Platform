/**
 * The account panel's deals (VS-03 plan §2, §4). This is its one section that shows a percentage,
 * the probability a deal's source states, so nothing here speaks of risk.
 */

import type { AccountView } from '@/api/schemas/accounts';
import {
  baseAmount,
  dealNotices,
  partyOf,
  stated,
  totalRows,
  unvaluedCount,
} from '@/domain/account';
import { statedAmount } from '@/domain/pipeline';
import { formatProbability } from '@/domain/share';

import { AccountSection, Notice, Words } from './AccountParts';
import { RecordLink } from './evidence';
import { Labelled, ScrollTable } from './PipelineTables';

type Deal = AccountView['deals']['closed'][number];

function DealCell({ deal, sourceSystem }: { deal: Deal; sourceSystem: string }) {
  return (
    <Labelled
      label={deal.name}
      id={<RecordLink entity="deals" id={deal.id} sourceSystem={sourceSystem} />}
    />
  );
}

function OwnerCell({ view, deal }: { view: AccountView; deal: Deal }) {
  return <Labelled {...partyOf(view, 'deals', deal.id, deal.owner)} />;
}

function OpenDeals({ view }: { view: AccountView }) {
  const { deals, scope } = view;
  const base = deals.fx.base_currency;
  const unvalued = unvaluedCount(deals.open);
  const totals = totalRows(deals);
  return (
    <>
      <ScrollTable
        caption="Open deals"
        columns={[
          { label: 'Deal' },
          { label: 'Amount', numeric: true },
          { label: `Amount in ${base}`, numeric: true },
          { label: 'Stated probability', numeric: true },
          { label: 'Stage' },
          { label: 'Expected close', numeric: true },
          { label: 'Owner' },
        ]}
        rows={deals.open.map((deal) => ({
          key: deal.id,
          cells: [
            <DealCell key="d" deal={deal} sourceSystem={scope.source_system} />,
            statedAmount(deal),
            baseAmount(deal, base),
            deal.probability === null ? 'None stated' : formatProbability(deal.probability),
            stated(deal.stage),
            stated(deal.expected_close_date),
            <OwnerCell key="o" view={view} deal={deal} />,
          ],
        }))}
      />
      {unvalued > 0 && (
        <p className="text-sm">
          Open deals with no value: {unvalued}. They are listed here and are in no total.
        </p>
      )}
      {totals.length > 0 && (
        <ScrollTable
          caption="Totals of the open deals"
          columns={[
            { label: 'Currency' },
            { label: 'Unweighted', numeric: true },
            { label: 'Weighted', numeric: true },
          ]}
          rows={totals.map((row) => ({
            key: row.label,
            cells: [row.label, row.unweighted, row.weighted],
          }))}
        />
      )}
    </>
  );
}

function ClosedDeals({ view }: { view: AccountView }) {
  return (
    <>
      <ScrollTable
        caption="Closed deals"
        columns={[
          { label: 'Deal' },
          { label: 'Amount', numeric: true },
          { label: 'Stage' },
          { label: 'Expected close', numeric: true },
          { label: 'Owner' },
        ]}
        rows={view.deals.closed.map((deal) => ({
          key: deal.id,
          cells: [
            <DealCell key="d" deal={deal} sourceSystem={view.scope.source_system} />,
            statedAmount(deal),
            stated(deal.stage),
            stated(deal.expected_close_date),
            <OwnerCell key="o" view={view} deal={deal} />,
          ],
        }))}
      />
      <p className="text-xs text-muted-foreground">
        Closed deals are in no total. Their source states when each was expected to close, not when
        it did.
      </p>
    </>
  );
}

export function DealsSection({ view }: { view: AccountView }) {
  const { deals } = view;
  const notices = dealNotices(deals);
  return (
    <AccountSection view={view} name="deals">
      {deals.open.length === 0 ? (
        <p className="text-sm">No deal is open.</p>
      ) : (
        <OpenDeals view={view} />
      )}
      {notices.length > 0 && (
        <Notice>
          {notices.map((notice) => (
            <p key={notice}>
              <Words>{notice}</Words>
            </p>
          ))}
        </Notice>
      )}
      {deals.closed.length > 0 && <ClosedDeals view={view} />}
    </AccountSection>
  );
}
