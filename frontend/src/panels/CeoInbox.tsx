/**
 * The CEO inbox (spec §7.2, D-F-3): one snapshot, one row per brief, in the API's ranking order
 * with executive-worthy briefs pinned first. Inbox items are briefs, never "tickets".
 */

import { useId } from 'react';
import { Link } from 'react-router';

import { useViewLinks } from '@/app/links';
import { COPY } from '@/copy';
import { useInbox, useSnapshotParam, type InboxState } from '@/data/useInbox';
import { bandCounts, describeBandCounts } from '@/domain/bands';
import { pendingCount, shortFingerprint, type InboxRow, type Snapshot } from '@/domain/inbox';
import { RunAssessmentButton } from '@/hud/RunAssessmentControls';
import { useAsOf } from '@/hud/useAsOf';
import { useSession } from '@/state/session';
import { EmptyState, ErrorState, LoadingState } from '@/states/states';

import { ApiXray } from './ApiXray';
import { BandChip, BandLegend, DecisionStatusChip, ExecutiveBadge } from './chips';

/** Under Auto, before any Auto run in this session (PROPOSED copy). */
export const AUTO_UNRESOLVED =
  'Auto takes its date from the latest support ticket when an assessment runs. Run one from the top bar, or choose a date.';

function snapshotLabel(snapshot: Snapshot): string {
  const { key } = snapshot;
  return `${shortFingerprint(key.layer1_fingerprint)} · rules ${key.rules_version} · linker ${key.linker_version}`;
}

function SnapshotHeader({
  asOf,
  snapshots,
  snapshot,
}: {
  asOf: string;
  snapshots: readonly Snapshot[];
  snapshot: Snapshot;
}) {
  const [, setSnapshotParam] = useSnapshotParam();
  const selectId = useId();
  return (
    <div className="space-y-2 text-sm">
      <p className="flex flex-wrap gap-x-4 gap-y-1">
        <span>
          <span className="text-muted-foreground">as_of</span>{' '}
          <span className="font-mono">{asOf}</span>
        </span>
        <span>
          <span className="text-muted-foreground">snapshot</span>{' '}
          <span className="font-mono" title={snapshot.key.layer1_fingerprint}>
            {snapshotLabel(snapshot)}
          </span>
        </span>
        <span>
          <span className="text-muted-foreground">customers</span>{' '}
          {describeBandCounts(bandCounts(snapshot.items))}
        </span>
      </p>
      {snapshots.length > 1 && (
        <div className="flex items-center gap-2">
          <label htmlFor={selectId} className="text-muted-foreground">
            Snapshot at this date
          </label>
          <select
            id={selectId}
            className="h-8 rounded-md border bg-card px-2 font-mono text-xs"
            value={snapshot.id}
            onChange={(event) => {
              const chosen = snapshots.find((item) => item.id === event.target.value);
              if (chosen) setSnapshotParam(shortFingerprint(chosen.key.layer1_fingerprint));
            }}
          >
            {snapshots.map((item) => (
              <option key={item.id} value={item.id}>
                {snapshotLabel(item)}
              </option>
            ))}
          </select>
        </div>
      )}
      <BandLegend />
    </div>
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

/**
 * One brief. The row holds two links side by side, because links cannot nest: the brief's covers
 * the whole row, and the customer's name lies on top of it.
 */
function Row({ row }: { row: InboxRow }) {
  const selectBrief = useSession((state) => state.selectBrief);
  const links = useViewLinks();
  const rowId = useId();
  const name = row.customerName ?? row.customerId ?? 'Unnamed customer';
  const id = row.customerId ?? 'no customer id';
  return (
    <li
      className="relative grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-3 gap-y-1.5 rounded-lg border bg-card px-3 py-2 hover:bg-muted"
      data-testid="inbox-row"
    >
      <Link
        to={links.brief(row.briefId)}
        onClick={() => selectBrief(row.briefId)}
        aria-label={`Open the brief on ${name}, ${id}`}
        aria-describedby={`${rowId}-risk ${rowId}-status`}
        className="absolute -inset-px rounded-lg"
      />
      <span id={`${rowId}-risk`} className="flex items-center gap-1.5">
        <BandChip band={row.band} />
        {row.executiveWorthy && (
          <>
            <span aria-hidden="true">·</span>
            <ExecutiveBadge />
          </>
        )}
      </span>
      {/* The name keeps to a line of its own, so the middle of the row always opens the brief. */}
      <span className="col-start-1">
        <span className="font-medium">
          {row.customerId === null ? name : <AccountLink customerId={row.customerId} name={name} />}
        </span>{' '}
        <span className="font-mono text-xs text-muted-foreground">{id}</span>
        {row.versions !== null && (
          <span className="ml-2 font-mono text-xs text-muted-foreground">
            policy {row.versions.policy} · template {row.versions.template}
          </span>
        )}
      </span>
      <span id={`${rowId}-status`} className="col-start-2 row-span-2 row-start-1">
        <DecisionStatusChip status={row.decisionStatus} />
      </span>
    </li>
  );
}

function InboxBody({ state }: { state: InboxState }) {
  switch (state.status) {
    case 'auto-unresolved':
      return <EmptyState message={AUTO_UNRESOLVED} />;
    case 'loading':
      return <LoadingState label="the CEO inbox" lines={4} />;
    case 'error':
      return <ErrorState error={state.error} onRetry={state.retry} />;
    case 'ready': {
      if (state.snapshot === null) {
        return (
          <div className="space-y-3">
            <EmptyState message={COPY.inboxNoAssessment} art="tray" />
            <RunAssessmentButton />
          </div>
        );
      }
      return (
        <div className="space-y-3">
          <SnapshotHeader asOf={state.asOf} snapshots={state.snapshots} snapshot={state.snapshot} />
          {state.rows.length === 0 ? (
            <EmptyState message={COPY.inboxNoBrief} art="tray" />
          ) : (
            <>
              <p className="text-sm text-muted-foreground">
                {state.rows.length} {state.rows.length === 1 ? 'brief' : 'briefs'},{' '}
                {pendingCount(state.rows)} awaiting your decision.
              </p>
              <ol aria-label="Briefs, executive-worthy first" className="space-y-2">
                {state.rows.map((row) => (
                  <Row key={row.briefId} row={row} />
                ))}
              </ol>
            </>
          )}
        </div>
      );
    }
  }
}

/**
 * The inbox at the HUD's `as_of`, with its requests. Its links keep the page's query, so `as_of`
 * and the snapshot travel with them, and stay in the view the reader is in.
 */
export function CeoInbox() {
  const [asOf] = useAsOf();
  const [snapshotParam] = useSnapshotParam();
  const state = useInbox(asOf, snapshotParam);
  return (
    <div className="space-y-4">
      <InboxBody state={state} />
      <ApiXray calls={state.calls} />
    </div>
  );
}
