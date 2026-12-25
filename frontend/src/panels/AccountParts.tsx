/** What the account panel's sections share (VS-03 plan §2): an absence, figures and a notice. */

import type { ReactNode } from 'react';

import type { AccountView } from '@/api/schemas/accounts';
import { ABSENCE, NONE_RECORDED, SECTION_TITLES } from '@/domain/account';

import { Section } from './BriefDetail';
import { RecordLink } from './evidence';

/**
 * One section of the page. Where the API says that nothing is recorded, the section says so in
 * words instead of its content.
 */
export function AccountSection({
  view,
  name,
  footer,
  children,
}: {
  view: AccountView;
  name: keyof typeof ABSENCE;
  /** Shown either way. */
  footer?: ReactNode;
  children: ReactNode;
}) {
  return (
    <Section id={`account-${name}`} title={SECTION_TITLES[name]}>
      {view[name].state === 'NONE_RECORDED' ? (
        <p className="text-sm text-muted-foreground">
          {NONE_RECORDED}: {ABSENCE[name]}
        </p>
      ) : (
        children
      )}
      {footer}
    </Section>
  );
}

export function Figures({ items }: { items: readonly (readonly [string, ReactNode])[] }) {
  return (
    <dl className="flex flex-wrap gap-x-8 gap-y-2">
      {items.map(([label, value]) => (
        <div key={label}>
          <dt className="text-xs text-muted-foreground">{label}</dt>
          <dd className="font-medium">{value}</dd>
        </div>
      ))}
    </dl>
  );
}

/** A sentence whose dates never break in two at a hyphen, however narrow the page. */
export function Words({ children }: { children: string }) {
  return children.split(/(\d{4}-\d{2}-\d{2})/).map((part, index) =>
    index % 2 === 0 ? (
      part
    ) : (
      <span key={index} className="whitespace-nowrap">
        {part}
      </span>
    ),
  );
}

/** Words that must be read together with the figures beside them. */
export function Notice({ children }: { children: ReactNode }) {
  return (
    <div className="space-y-1 rounded-lg border border-band-watch bg-band-watch/15 px-3 py-2 text-sm">
      {children}
    </div>
  );
}

/** A record's name, with the link that opens the record. */
export function NamedRecord({
  name,
  entity,
  id,
  sourceSystem,
}: {
  name: string;
  entity: string;
  id: string;
  sourceSystem: string;
}) {
  return (
    <p className="flex flex-wrap items-baseline gap-x-2 text-sm">
      <span className="font-medium">{name}</span>
      <RecordLink entity={entity} id={id} sourceSystem={sourceSystem} />
    </p>
  );
}
