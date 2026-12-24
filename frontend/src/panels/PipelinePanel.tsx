/**
 * PIPELINE_AGENT's panel (pipeline screen plan §2, §3): the open pipeline at the HUD's `as_of`,
 * exactly as `GET /pipeline/view` computed it.
 *
 * It renders only when the view and both name lists have loaded: partially loaded data is never
 * rendered. The exchange-rate notice always stands under the headline.
 */

import { useQuery } from '@tanstack/react-query';
import type { ReactNode } from 'react';

import { ApiError, isApiFailure } from '@/api/client';
import { entitiesQuery, pipelineQuery } from '@/api/queries';
import type { PipelineView, PipelineViewResponse } from '@/api/schemas/pipeline';
import { COPY, fill } from '@/copy';
import { shownDate } from '@/data/useInbox';
import { formatMoney, formatMoneyPadded } from '@/domain/money';
import { missingRates, namesBySourceId, type Names } from '@/domain/pipeline';
import { useAsOf } from '@/hud/useAsOf';
import { useSession } from '@/state/session';
import { EmptyState, ErrorState, LoadingState } from '@/states/states';

import { ApiXray } from './ApiXray';
import { Facts, Section, mono } from './BriefDetail';
import { AUTO_UNRESOLVED } from './CeoInbox';
import { RecordLink } from './evidence';
import { ConcentrationSection, OpenDealsSection } from './PipelineShares';
import { AtRiskSection, BreakdownsSection } from './PipelineTables';

function Figure({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <dt className="text-xs text-muted-foreground">{label}</dt>
      <dd className="font-mono text-lg font-semibold break-words">{value}</dd>
    </div>
  );
}

function Headline({ view }: { view: PipelineView }) {
  const { fx, deal_counts: counts } = view;
  const { base } = view.open_pipeline;
  return (
    <Section id="pipeline-headline" title="Open pipeline">
      <dl className="flex flex-wrap gap-x-8 gap-y-2">
        <Figure
          label="Unweighted"
          value={formatMoneyPadded({ amount: base.unweighted, currency: base.currency })}
        />
        <Figure
          label="Weighted"
          value={formatMoneyPadded({ amount: base.weighted, currency: base.currency })}
        />
        <Figure label="Open deals" value={`${counts.open} of ${counts.total}`} />
        <Figure label="as_of" value={view.scope.as_of} />
      </dl>
      {counts.open_unvalued > 0 && (
        <p className="text-sm font-medium">
          Open deals with no value, left out of these totals: {counts.open_unvalued}.
        </p>
      )}
      <div className="space-y-1 rounded-lg border border-band-watch bg-band-watch/15 px-3 py-2 text-sm">
        <p>{fill(COPY.pipelineRates, { currency: fx.base_currency, date: fx.rate_as_of_date })}</p>
        <p>{COPY.pipelineWeighted}</p>
      </div>
    </Section>
  );
}

function Limitations({ response }: { response: PipelineViewResponse }) {
  const { view, limitation_texts: limitations } = response;
  return (
    <Section id="pipeline-limitations" title="What this view cannot say">
      <ul aria-label="Limitations" className="list-disc space-y-1 pl-5 text-sm">
        {limitations.map((limitation) => (
          <li key={limitation.code}>{limitation.text}</li>
        ))}
      </ul>
      <h3 className="text-sm font-semibold">Data-quality notes</h3>
      {view.data_quality.length === 0 ? (
        <p className="text-sm text-muted-foreground">The API states none for this view.</p>
      ) : (
        <ul aria-label="Data-quality notes" className="space-y-1 text-sm">
          {view.data_quality.map((note, index) => (
            <li key={index} className="flex flex-wrap items-baseline gap-x-2">
              <span className={`${mono} break-all`}>{note.code}</span>
              {note.id === null ? (
                <span>the whole view</span>
              ) : (
                <RecordLink entity="deals" id={note.id} sourceSystem={view.scope.source_system} />
              )}
              {note.fields.length > 0 && (
                <span className={`${mono} text-muted-foreground`}>{note.fields.join(', ')}</span>
              )}
              {note.key !== null && (
                <span className={`${mono} text-muted-foreground`}>key {note.key}</span>
              )}
            </li>
          ))}
        </ul>
      )}
    </Section>
  );
}

function Technical({ response }: { response: PipelineViewResponse }) {
  const { view, view_hash: viewHash } = response;
  const { fx, scope, versions, concentration } = view;
  const code = (value: string): ReactNode => <span className={`${mono} break-all`}>{value}</span>;
  const hhi = (block: { hhi: string | null }) => code(block.hhi ?? 'none, the total is zero');
  return (
    <Section id="pipeline-technical" title="Technical details">
      <Facts
        rows={[
          ['View hash', code(viewHash)],
          ['Layer 1 fingerprint', code(scope.layer1_fingerprint)],
          ['Source system', code(scope.source_system)],
          ['Rate set', code(`${fx.rate_set_version}, stated for ${fx.rate_as_of_date}`)],
          ['Rate set digest', code(fx.rate_set_digest)],
          [
            'Rates',
            <ul key="r" className={mono}>
              {fx.rates.map((rate) => (
                <li key={rate.currency}>
                  1 {rate.currency} ={' '}
                  {formatMoney({ amount: rate.rate_to_base, currency: fx.base_currency })}
                </li>
              ))}
            </ul>,
          ],
          ['Rate source', fx.source_note],
          [
            'Versions',
            code(
              `view ${view.view_version}, pipeline ${versions.pipeline_version}, rules ${versions.rules_version}, linker ${versions.linker_version}`,
            ),
          ],
          ['HHI, customers, unweighted', hhi(concentration.by_customer.unweighted)],
          ['HHI, customers, weighted', hhi(concentration.by_customer.weighted)],
          ['HHI, owners, unweighted', hhi(concentration.by_owner.unweighted)],
          ['HHI, owners, weighted', hhi(concentration.by_owner.weighted)],
        ]}
      />
      <p className="text-xs text-muted-foreground">
        HHI is the sum of the squared shares: 1 when one holder has everything, and near 0 when many
        hold a little each.
      </p>
    </Section>
  );
}

function Loaded({
  response,
  customers,
  employees,
}: {
  response: PipelineViewResponse;
  customers: Names;
  employees: Names;
}) {
  const { view } = response;
  if (view.deal_counts.open === 0) {
    return (
      <>
        <EmptyState message={COPY.pipelineNoOpenDeals} />
        <p className="text-sm">
          Closed deals at {view.scope.as_of}: {view.deal_counts.closed}.
        </p>
        <Limitations response={response} />
        <Technical response={response} />
      </>
    );
  }
  return (
    <>
      <Headline view={view} />
      <AtRiskSection view={view} customers={customers} />
      <ConcentrationSection view={view} customers={customers} employees={employees} />
      <BreakdownsSection view={view} employees={employees} />
      <OpenDealsSection view={view} customers={customers} employees={employees} />
      <Limitations response={response} />
      <Technical response={response} />
    </>
  );
}

/** A failure. A currency without a rate is named; no figure is ever shown with it. */
function Failed({ error, onRetry }: { error: unknown; onRetry: () => void }) {
  const missing =
    error instanceof ApiError && error.code === 'FX_RATE_MISSING'
      ? missingRates(error.details)
      : null;
  return (
    <>
      {missing !== null && (
        <p role="status" className="text-sm font-medium">
          {fill(COPY.pipelineRateMissing, { ...missing })}
        </p>
      )}
      <ErrorState error={error} onRetry={onRetry} />
    </>
  );
}

export function PipelinePanel() {
  const [asOf] = useAsOf();
  const lastRun = useSession((state) => state.lastRun);
  const date = shownDate(asOf, lastRun);
  const pipeline = useQuery({ ...pipelineQuery(date ?? ''), enabled: date !== null });
  const customers = useQuery(entitiesQuery('customers'));
  const employees = useQuery(entitiesQuery('employees'));

  const queries = [pipeline, customers, employees];
  const failed = queries.filter((query) => query.isError);
  let body: ReactNode;
  if (date === null) {
    body = <EmptyState message={AUTO_UNRESOLVED} />;
  } else if (failed.length > 0) {
    body = (
      <Failed
        error={failed[0]?.error}
        onRetry={() => failed.forEach((query) => void query.refetch())}
      />
    );
  } else if (
    pipeline.data === undefined ||
    customers.data === undefined ||
    employees.data === undefined
  ) {
    body = <LoadingState label="the open pipeline" lines={6} />;
  } else {
    const response = pipeline.data.data;
    const source = response.view.scope.source_system;
    body = (
      <Loaded
        response={response}
        customers={namesBySourceId(customers.data.data, source)}
        employees={namesBySourceId(employees.data.data, source)}
      />
    );
  }
  // A refused request is one of the panel's requests too.
  const calls = queries.flatMap((query) =>
    isApiFailure(query.error) ? [query.error.call] : (query.data?.calls ?? []),
  );
  return (
    <div className="space-y-4">
      {body}
      <ApiXray calls={calls} />
    </div>
  );
}
