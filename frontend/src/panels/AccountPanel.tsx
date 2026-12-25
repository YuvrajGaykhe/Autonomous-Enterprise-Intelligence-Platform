/**
 * ACCOUNT_AGENT's panel (VS-03 plan §2, §8): everything recorded about one customer at the HUD's
 * `as_of`, exactly as `GET /accounts/{customer_id}` computed it.
 *
 * The picker's list and the account are separate requests, and neither waits for the other. The
 * account renders only when its own answer is complete, and never under another choice.
 */

import { useQuery } from '@tanstack/react-query';
import { useId, type ReactNode } from 'react';

import { accountQuery } from '@/api/accounts';
import { ApiError, isApiFailure } from '@/api/client';
import { entitiesQuery } from '@/api/queries';
import { SOURCE_SYSTEM } from '@/api/risk';
import type { AccountViewResponse } from '@/api/schemas/accounts';
import { COPY, fill } from '@/copy';
import { useAccountCustomer } from '@/data/useAccountCustomer';
import { shownDate } from '@/data/useInbox';
import { NOTE_WORDS, customerOptions, type CustomerOption } from '@/domain/account';
import { useAsOf } from '@/hud/useAsOf';
import { useSession } from '@/state/session';
import { EmptyState, ErrorState, LoadingState } from '@/states/states';

import { DealsSection } from './AccountDeals';
import { ContractSection, DocumentsSection } from './AccountDocuments';
import { Words } from './AccountParts';
import {
  GlanceSection,
  PeopleSection,
  ProjectsSection,
  RiskSection,
  SupportSection,
} from './AccountSections';
import { TimelineSection } from './AccountTimeline';
import { ApiXray } from './ApiXray';
import { Facts, Section, mono } from './BriefDetail';
import { AUTO_UNRESOLVED } from './CeoInbox';
import { RecordLink } from './evidence';

function CustomerPicker({
  options,
  chosen,
  onChoose,
  isLoading,
}: {
  options: readonly CustomerOption[];
  chosen: string | null;
  onChoose: (customerId: string) => void;
  isLoading: boolean;
}) {
  const selectId = useId();
  return (
    <div className="flex flex-wrap items-center gap-2 text-sm">
      <label htmlFor={selectId} className="font-medium">
        Customer
      </label>
      <select
        id={selectId}
        className="h-8 max-w-full rounded-md border bg-card px-2"
        value={chosen ?? ''}
        onChange={(event) => onChoose(event.target.value)}
      >
        <option value="" disabled>
          Choose a customer
        </option>
        {options.map((option) => (
          <option key={option.id} value={option.id}>
            {option.label}
          </option>
        ))}
      </select>
      {isLoading && (
        <div className="w-24">
          <LoadingState label="the list of customers" lines={1} />
        </div>
      )}
    </div>
  );
}

function LimitationsSection({ response }: { response: AccountViewResponse }) {
  const { view, limitation_texts: limitations } = response;
  return (
    <Section id="account-limitations" title="What this page cannot say">
      <ul aria-label="Limitations" className="list-disc space-y-1 pl-5 text-sm">
        {limitations.map((limitation) => (
          <li key={limitation.code}>{limitation.text}</li>
        ))}
      </ul>
      <h3 className="text-sm font-semibold">Data-quality notes</h3>
      {view.data_quality.length === 0 ? (
        <p className="text-sm text-muted-foreground">The API states none for this customer.</p>
      ) : (
        <ul aria-label="Data-quality notes" className="space-y-1 text-sm">
          {view.data_quality.map((note, index) => (
            <li key={index} className="flex flex-wrap items-baseline gap-x-2">
              <RecordLink
                entity={note.entity}
                id={note.id}
                sourceSystem={view.scope.source_system}
              />
              <span>{NOTE_WORDS[note.code]}</span>
              <span className={`${mono} text-muted-foreground`}>
                {[note.code, ...note.fields].join(', ')}
              </span>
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

function TechnicalSection({ response }: { response: AccountViewResponse }) {
  const { account_hash: accountHash, references, view } = response;
  const { scope, versions } = view;
  const { fx } = view.deals;
  const code = (value: string): ReactNode => (
    <span className={mono}>
      <Words>{value}</Words>
    </span>
  );
  const hash = (value: string): ReactNode => <span className={`${mono} break-all`}>{value}</span>;
  return (
    <Section id="account-technical" title="Technical details">
      <Facts
        rows={[
          ['Account hash', hash(accountHash)],
          ['Layer 1 fingerprint', hash(scope.layer1_fingerprint)],
          ['Source system', code(scope.source_system)],
          ['Assessment', code(references.assessment_id ?? 'none stored at this date')],
          [
            'Versions',
            code(
              `view ${view.view_version}, rules ${versions.rules_version}, linker ${versions.linker_version}`,
            ),
          ],
          ['Rate set', code(`${versions.rate_set_version}, stated for ${fx.rate_as_of_date}`)],
          ['Rate source', fx.source_note],
        ]}
      />
    </Section>
  );
}

function Loaded({ response }: { response: AccountViewResponse }) {
  const { view } = response;
  return (
    <>
      <GlanceSection view={view} />
      <RiskSection response={response} />
      <SupportSection view={view} />
      <DealsSection view={view} />
      <ProjectsSection view={view} />
      <ContractSection view={view} />
      <PeopleSection view={view} />
      <DocumentsSection view={view} />
      <TimelineSection view={view} />
      <LimitationsSection response={response} />
      <TechnicalSection response={response} />
    </>
  );
}

const isUnknownCustomer = (error: unknown) =>
  error instanceof ApiError && error.code === 'CUSTOMER_NOT_FOUND';

export function AccountPanel() {
  const [asOf] = useAsOf();
  const lastRun = useSession((state) => state.lastRun);
  const date = shownDate(asOf, lastRun);
  const [customerId, choose] = useAccountCustomer();
  const customers = useQuery(entitiesQuery('customers'));
  const account = useQuery({
    ...accountQuery(customerId ?? '', date ?? ''),
    enabled: customerId !== null && date !== null,
  });

  const options = customerOptions(customers.data?.data ?? [], SOURCE_SYSTEM, customerId);
  let body: ReactNode;
  if (customerId === null) {
    // Before the first ingestion there is nobody to choose.
    const nobody = customers.isSuccess && options.length === 0;
    body = <EmptyState message={nobody ? COPY.memoryNoRecords : COPY.accountChoose} />;
  } else if (date === null) {
    body = <EmptyState message={AUTO_UNRESOLVED} />;
  } else if (isUnknownCustomer(account.error)) {
    body = <EmptyState message={fill(COPY.accountUnknown, { id: customerId })} />;
  } else if (account.isError) {
    body = <ErrorState error={account.error} onRetry={() => void account.refetch()} />;
  } else if (account.data === undefined) {
    body = <LoadingState label="the account" lines={6} />;
  } else {
    body = <Loaded key={`${customerId} ${date}`} response={account.data.data} />;
  }
  // A refused request is one of the panel's requests too.
  const calls = [account, customers].flatMap((query) =>
    isApiFailure(query.error) ? [query.error.call] : (query.data?.calls ?? []),
  );
  return (
    <div className="space-y-4">
      <CustomerPicker
        options={options}
        chosen={customerId}
        onChoose={choose}
        isLoading={customers.isPending}
      />
      {customers.isError && (
        <div className="space-y-2">
          <p className="text-sm">The list of customers could not be loaded.</p>
          <ErrorState error={customers.error} onRetry={() => void customers.refetch()} />
        </div>
      )}
      {body}
      <ApiXray calls={calls} />
    </div>
  );
}
