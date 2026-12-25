/**
 * The pipeline panel's tables, its at-risk customers and its breakdowns (pipeline screen plan §2).
 * A band groups deals and is always a word: this file shows no percentage.
 */

import type { ReactNode } from 'react';

import type { PipelineView } from '@/api/schemas/pipeline';
import { COPY } from '@/copy';
import { formatMoneyPadded, groupDigits } from '@/domain/money';
import {
  atRiskRows,
  bandRows,
  closeRows,
  isAssessed,
  isRiskBand,
  labelFor,
  ownerRows,
  unassessedDealCount,
  type Names,
} from '@/domain/pipeline';
import { RunAssessmentButton } from '@/hud/RunAssessmentControls';
import { cn } from '@/lib/utils';

import { Section, mono } from './BriefDetail';
import { AccountLink } from './CeoInbox';
import { BandChip, ExecutiveBadge } from './chips';
import { RecordLink } from './evidence';

export interface Column {
  label: string;
  /** Amounts and counts align right, so their digits line up. */
  numeric?: boolean;
}

export interface TableRow {
  key: string;
  /** One cell per column; the first is the row's header. */
  cells: readonly ReactNode[];
}

/**
 * A table that scrolls sideways inside its own box, so the page never does. The box takes focus,
 * because a keyboard can only scroll what is focused.
 */
export function ScrollTable({
  caption,
  columns,
  rows,
}: {
  caption: string;
  columns: readonly Column[];
  rows: readonly TableRow[];
}) {
  const align = (index: number) => (columns[index]?.numeric === true ? 'text-right' : 'text-left');
  return (
    <div
      role="region"
      aria-label={`${caption}, scrollable table`}
      // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex
      tabIndex={0}
      className="overflow-x-auto rounded-lg border"
    >
      <table className="w-full text-sm">
        <caption className="px-3 py-2 text-left font-semibold">{caption}</caption>
        <thead className="text-xs text-muted-foreground">
          <tr className="border-t">
            {columns.map((column, index) => (
              <th
                key={column.label}
                scope="col"
                className={cn('px-3 py-1.5 font-normal whitespace-nowrap', align(index))}
              >
                {column.label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.key} className="border-t align-baseline">
              {row.cells.map((cell, index) =>
                index === 0 ? (
                  <th key={index} scope="row" className="px-3 py-1.5 text-left font-normal">
                    {cell}
                  </th>
                ) : (
                  <td
                    key={index}
                    className={cn(
                      'px-3 py-1.5',
                      align(index),
                      columns[index]?.numeric === true && `${mono} whitespace-nowrap`,
                    )}
                  >
                    {cell}
                  </td>
                ),
              )}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** A name or a bucket's words, with the id or key they stand for. */
export function Labelled({ label, id }: { label: ReactNode; id: ReactNode }) {
  return (
    <>
      <span className="block min-w-32">{label}</span>
      <span className={`${mono} block text-muted-foreground`}>{id}</span>
    </>
  );
}

/**
 * A customer's name, which opens the customer's account. A bucket that is no customer and a
 * customer without a record in Layer 1 have no account to open, so they stay plain words.
 */
export function CustomerName({ id, customers }: { id: string; customers: Names }) {
  const label = labelFor(id, customers);
  return customers.has(id) ? <AccountLink customerId={id} name={label} /> : label;
}

const AMOUNTS: readonly Column[] = [
  { label: 'Open deals', numeric: true },
  { label: 'Unweighted', numeric: true },
  { label: 'Weighted', numeric: true },
];

type Bucket = PipelineView['open_pipeline'];

function amountCells({ base, deal_count: deals }: Bucket): ReactNode[] {
  return [
    deals,
    formatMoneyPadded({ amount: base.unweighted, currency: base.currency }),
    formatMoneyPadded({ amount: base.weighted, currency: base.currency }),
  ];
}

function AtRisk({ view, customers }: { view: PipelineView; customers: Names }) {
  const rows = atRiskRows(view);
  const unassessed = unassessedDealCount(view);
  return (
    <>
      {rows.length === 0 ? (
        <p className="text-sm text-muted-foreground">
          No assessed customer at WATCH or above holds an open deal.
        </p>
      ) : (
        <ScrollTable
          caption="Customers at WATCH or above"
          columns={[{ label: 'Customer' }, { label: 'Risk band' }, ...AMOUNTS]}
          rows={rows.map(({ bucket, band }) => ({
            key: bucket.key,
            cells: [
              <Labelled
                key="c"
                label={<CustomerName id={bucket.key} customers={customers} />}
                id={
                  <RecordLink
                    entity="customers"
                    id={bucket.key}
                    sourceSystem={view.scope.source_system}
                  />
                }
              />,
              <span key="b" className="flex flex-wrap gap-1">
                <BandChip band={band} />
                {bucket.executive_worthy === true && <ExecutiveBadge />}
              </span>,
              ...amountCells(bucket),
            ],
          }))}
        />
      )}
      {unassessed > 0 && (
        <p className="text-sm">
          Open deals whose customer has no assessment at this date: {unassessed}.
        </p>
      )}
      <p className="text-xs text-muted-foreground">{COPY.bandLegend}</p>
    </>
  );
}

export function AtRiskSection({ view, customers }: { view: PipelineView; customers: Names }) {
  return (
    <Section id="pipeline-at-risk" title="At-risk customers with open deals">
      {isAssessed(view) ? (
        <AtRisk view={view} customers={customers} />
      ) : (
        <>
          <p className="text-sm">{COPY.pipelineUnassessed}</p>
          <RunAssessmentButton />
        </>
      )}
    </Section>
  );
}

function BandCell({ band }: { band: string }) {
  if (isRiskBand(band)) return <BandChip band={band} />;
  return <Labelled label={labelFor(band, new Map())} id={band} />;
}

export function BreakdownsSection({ view, employees }: { view: PipelineView; employees: Names }) {
  return (
    <Section id="pipeline-breakdowns" title="Breakdowns">
      <ScrollTable
        caption="By stage"
        columns={[{ label: 'Stage' }, ...AMOUNTS]}
        rows={view.by_stage.map((bucket) => ({
          key: bucket.key,
          cells: [bucket.key, ...amountCells(bucket)],
        }))}
      />
      <ScrollTable
        caption="By expected close"
        columns={[{ label: 'Month' }, ...AMOUNTS]}
        rows={closeRows(view).map((bucket) => ({
          key: bucket.key,
          cells: [
            bucket.kind === 'MONTH' ? (
              <span key="m" className={`${mono} whitespace-nowrap`}>
                {bucket.key}
              </span>
            ) : (
              <Labelled key="m" label={labelFor(bucket.key, new Map())} id={bucket.key} />
            ),
            ...amountCells(bucket),
          ],
        }))}
      />
      <ScrollTable
        caption="By owner"
        columns={[{ label: 'Owner' }, ...AMOUNTS]}
        rows={ownerRows(view).map((bucket) => ({
          key: bucket.key,
          cells: [
            <Labelled key="o" label={labelFor(bucket.key, employees)} id={bucket.key} />,
            ...amountCells(bucket),
          ],
        }))}
      />
      <ScrollTable
        caption="By currency"
        columns={[
          { label: 'Currency' },
          { label: 'Open deals', numeric: true },
          { label: 'Original, unweighted', numeric: true },
          { label: 'Original, weighted', numeric: true },
          { label: `Rate to ${view.fx.base_currency}`, numeric: true },
          { label: `${view.fx.base_currency}, unweighted`, numeric: true },
          { label: `${view.fx.base_currency}, weighted`, numeric: true },
        ]}
        rows={view.by_currency.map((bucket) => {
          const [deals, unweighted, weighted] = amountCells(bucket);
          // One currency's bucket states one original amount.
          const original = (measure: 'unweighted' | 'weighted') =>
            bucket.native.map((amount) =>
              formatMoneyPadded({ amount: amount[measure], currency: amount.currency }),
            );
          return {
            key: bucket.key,
            cells: [
              <span key="c" className={mono}>
                {bucket.key}
              </span>,
              deals,
              original('unweighted'),
              original('weighted'),
              groupDigits(bucket.rate_to_base),
              unweighted,
              weighted,
            ],
          };
        })}
      />
      {!isAssessed(view) && <p className="text-sm">{COPY.pipelineUnassessed}</p>}
      <ScrollTable
        caption="By risk band"
        columns={[{ label: 'Risk band' }, { label: 'Customers', numeric: true }, ...AMOUNTS]}
        rows={bandRows(view).map((bucket) => ({
          key: bucket.key,
          cells: [
            <BandCell key="b" band={bucket.key} />,
            bucket.customer_count,
            ...amountCells(bucket),
          ],
        }))}
      />
    </Section>
  );
}
