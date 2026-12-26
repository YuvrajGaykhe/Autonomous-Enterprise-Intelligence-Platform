/**
 * What the panels share: a titled section, a list of facts, a table that scrolls in its own box,
 * a name with its id, a link to a customer's account, a computed view's limitations with its
 * data-quality notes, and what to say when Auto has no date yet.
 */

import type { ReactNode } from 'react';
import { Link } from 'react-router';

import { useViewLinks } from '@/app/links';
import { cn } from '@/lib/utils';
import { Card, CardTitle } from '@/ui/card';

/** Under Auto, before any Auto run in this session (PROPOSED copy). */
export const AUTO_UNRESOLVED =
  'Auto takes its date from the latest support ticket when an assessment runs. Run one from the top bar, or choose a date.';

export function Section({
  id,
  title,
  children,
}: {
  id: string;
  title: string;
  children: ReactNode;
}) {
  return (
    <Card aria-labelledby={id} className="space-y-3">
      <CardTitle id={id}>{title}</CardTitle>
      {children}
    </Card>
  );
}

export function Facts({ rows }: { rows: readonly (readonly [string, ReactNode])[] }) {
  return (
    <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
      {rows.map(([label, value]) => (
        <div key={label} className="contents">
          <dt className="text-muted-foreground">{label}</dt>
          <dd className="min-w-0 break-words">{value}</dd>
        </div>
      ))}
    </dl>
  );
}

export const mono = 'font-mono text-xs';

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

/** A customer's name that opens the customer's account, in the view the reader is in. */
export function AccountLink({ customerId, name }: { customerId: string; name: string }) {
  const links = useViewLinks();
  return (
    <Link
      to={links.account(customerId)}
      aria-label={`Open the account of ${name}`}
      className="relative inline-block underline"
    >
      {name}
    </Link>
  );
}

/** What a computed view cannot say, and its data-quality notes, each written by its own panel. */
export function Limitations<Note>({
  id,
  title,
  limitations,
  notes,
  none,
  children,
}: {
  id: string;
  title: string;
  limitations: readonly { code: string; text: string }[];
  notes: readonly Note[];
  /** Said when the API states no note. */
  none: string;
  children: (note: Note) => ReactNode;
}) {
  return (
    <Section id={id} title={title}>
      <ul aria-label="Limitations" className="list-disc space-y-1 pl-5 text-sm">
        {limitations.map((limitation) => (
          <li key={limitation.code}>{limitation.text}</li>
        ))}
      </ul>
      <h3 className="text-sm font-semibold">Data-quality notes</h3>
      {notes.length === 0 ? (
        <p className="text-sm text-muted-foreground">{none}</p>
      ) : (
        <ul aria-label="Data-quality notes" className="space-y-1 text-sm">
          {notes.map((note, index) => (
            <li key={index} className="flex flex-wrap items-baseline gap-x-2">
              {children(note)}
            </li>
          ))}
        </ul>
      )}
    </Section>
  );
}
