/**
 * The pipeline panel's two sections that state a percentage (pipeline screen plan §2, §8 D2): each
 * holder's share of the open pipeline, and each deal's stated probability. No risk is shown here,
 * so a percentage never stands beside one.
 */

import { useState, type ReactNode } from 'react';

import type { PipelineView } from '@/api/schemas/pipeline';
import { formatMoneyPadded } from '@/domain/money';
import {
  dealCustomer,
  dealOwner,
  labelFor,
  statedAmount,
  type Measure,
  type Names,
  type OpenDeal,
  type Party,
} from '@/domain/pipeline';
import { formatProbability, formatShare, shareWidth } from '@/domain/share';

import { Section, mono } from './BriefDetail';
import { RecordLink } from './evidence';
import { CustomerName, Labelled, ScrollTable } from './PipelineTables';

const segment =
  'rounded px-2.5 py-0.5 text-sm font-medium hover:bg-muted aria-pressed:bg-primary aria-pressed:text-primary-foreground';

const MEASURES: readonly { measure: Measure; label: string }[] = [
  { measure: 'unweighted', label: 'Unweighted' },
  { measure: 'weighted', label: 'Weighted' },
];

type Block = PipelineView['concentration']['by_customer'][Measure];

function Holders({
  title,
  block,
  nameOf,
}: {
  title: string;
  block: Block;
  nameOf: (key: string) => ReactNode;
}) {
  return (
    <div className="space-y-2">
      <h3 className="text-sm font-semibold">{title}</h3>
      {block.reason === 'NO_OPEN_EXPOSURE' ? (
        <p className="text-sm text-muted-foreground">
          The total is zero, so nobody has a share of it.
        </p>
      ) : (
        <>
          {block.holder_count > block.top.length && (
            <p className="text-xs text-muted-foreground">
              The largest {block.top.length} of {block.holder_count}.
            </p>
          )}
          <ol aria-label={title} className="space-y-3">
            {block.top.map((holder) => (
              <li key={holder.key} className="space-y-1 text-sm">
                <p className="flex flex-wrap items-baseline justify-between gap-x-3">
                  <span className="min-w-0">
                    {nameOf(holder.key)}{' '}
                    <span className={`${mono} text-muted-foreground`}>{holder.key}</span>
                  </span>
                  <span className={mono}>
                    {formatMoneyPadded({ amount: holder.amount, currency: block.currency })}{' '}
                    <span className="font-semibold">{formatShare(holder.share)}</span>
                  </span>
                </p>
                {/* The bar repeats the share beside it; its track is the whole open pipeline. */}
                <div aria-hidden="true" className="h-2 overflow-hidden rounded-full bg-muted">
                  <div
                    className="h-full rounded-full bg-primary"
                    style={shareWidth(holder.share)}
                    data-testid="share-bar"
                  />
                </div>
              </li>
            ))}
          </ol>
        </>
      )}
    </div>
  );
}

export function ConcentrationSection({
  view,
  customers,
  employees,
}: {
  view: PipelineView;
  customers: Names;
  employees: Names;
}) {
  const [measure, setMeasure] = useState<Measure>('unweighted');
  const { by_customer: byCustomer, by_owner: byOwner } = view.concentration;
  return (
    <Section id="pipeline-concentration" title="Concentration">
      <div
        role="group"
        aria-label="Amounts used for the shares"
        className="flex w-fit rounded-md border bg-card p-0.5"
      >
        {MEASURES.map((item) => (
          <button
            key={item.measure}
            type="button"
            aria-pressed={measure === item.measure}
            onClick={() => setMeasure(item.measure)}
            className={segment}
          >
            {item.label}
          </button>
        ))}
      </div>
      <Holders
        title="By customer"
        block={byCustomer[measure]}
        nameOf={(key) => <CustomerName id={key} customers={customers} />}
      />
      <Holders
        title="By owner"
        block={byOwner[measure]}
        nameOf={(key) => labelFor(key, employees)}
      />
    </Section>
  );
}

function PartyCell({ party }: { party: Party }) {
  return <Labelled label={party.label} id={party.id} />;
}

/** The customer a deal is for. The name of one that is in Layer 1 opens its account. */
function CustomerCell({ deal, customers }: { deal: OpenDeal; customers: Names }) {
  const { id, label } = dealCustomer(deal, customers);
  const name =
    deal.customer === null ? label : <CustomerName id={deal.customer} customers={customers} />;
  return <Labelled label={name} id={id} />;
}

function baseAmount(deal: OpenDeal, currency: string): string {
  // Only a valued deal has a base amount.
  return deal.base_unweighted === null
    ? 'No value'
    : formatMoneyPadded({ amount: deal.base_unweighted, currency });
}

export function OpenDealsSection({
  view,
  customers,
  employees,
}: {
  view: PipelineView;
  customers: Names;
  employees: Names;
}) {
  const base = view.fx.base_currency;
  const { open_unvalued: unvalued } = view.deal_counts;
  return (
    <Section id="pipeline-deals" title="Open deals">
      {unvalued > 0 && (
        <p className="text-sm">
          Open deals with no value: {unvalued}. They are listed here and are in no total.
        </p>
      )}
      <ScrollTable
        caption={`${view.deal_counts.open} open deals`}
        columns={[
          { label: 'Deal' },
          { label: 'Customer' },
          { label: 'Owner' },
          { label: 'Stage' },
          { label: 'Amount', numeric: true },
          { label: 'Stated probability', numeric: true },
          { label: `Amount in ${base}`, numeric: true },
          { label: 'Expected close', numeric: true },
        ]}
        rows={view.open_deals.map((deal) => ({
          key: deal.id,
          cells: [
            <span key="d" className="whitespace-nowrap">
              <RecordLink entity="deals" id={deal.id} sourceSystem={view.scope.source_system} />
            </span>,
            <CustomerCell key="c" deal={deal} customers={customers} />,
            <PartyCell key="o" party={dealOwner(deal, employees)} />,
            deal.stage ?? 'None stated',
            statedAmount(deal),
            deal.probability === null ? 'None stated' : formatProbability(deal.probability),
            baseAmount(deal, base),
            deal.expected_close_date ?? 'None stated',
          ],
        }))}
      />
    </Section>
  );
}
