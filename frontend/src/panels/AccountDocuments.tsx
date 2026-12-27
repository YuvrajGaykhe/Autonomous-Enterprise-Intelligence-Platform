/**
 * The account panel's sections that rest on a document's own words (VS-03 plan §2, §4): the
 * contract, and the documents that name the customer. Each quote opens the document at its span.
 */

import type { AccountView } from '@/api/schemas/accounts';
import { COPY } from '@/copy';
import { counted } from '@/domain/counted';
import {
  documentWords,
  isRead,
  linkWords,
  noticeWords,
  renewalWords,
  type AccountContract,
  type ReadContract,
} from '@/domain/account';

import { AccountSection, NamedRecord, Words } from './AccountParts';
import { Facts } from './parts';
import { DocumentSpanLink } from './evidence';

/** The words as the API quoted them. They are part of the account, so nothing more is loaded. */
function Quotes({ contract, sourceSystem }: { contract: AccountContract; sourceSystem: string }) {
  return (
    <ul className="space-y-2">
      {contract.quotes.map((quote) => (
        <li key={quote.start} className="space-y-0.5">
          <blockquote className="border-l-4 border-band-watch pl-3 text-sm">
            &ldquo;{quote.text}&rdquo;
          </blockquote>
          <DocumentSpanLink
            documentId={contract.document_id}
            start={quote.start}
            end={quote.end}
            sourceSystem={sourceSystem}
          />
        </li>
      ))}
    </ul>
  );
}

function ReadTerms({ contract, asOf }: { contract: ReadContract; asOf: string }) {
  return (
    <>
      <Facts
        rows={[
          ['Effective date', contract.effective_date],
          ['Term', counted(contract.term_months, 'month')],
          ['Notice period', counted(contract.notice_days, 'day')],
        ]}
      />
      <h3 className="text-sm font-semibold">Dates worked out from these words</h3>
      <Facts
        rows={[
          ['First renewal', contract.first_renewal],
          ['Next renewal', renewalWords(contract, asOf)],
          ['Last day for notice', noticeWords(contract)],
        ]}
      />
      <p className="text-xs text-muted-foreground">{COPY.accountWorkedOut}</p>
    </>
  );
}

export function ContractSection({ view }: { view: AccountView }) {
  const { as_of: asOf, source_system: source } = view.scope;
  return (
    <AccountSection view={view} name="contract">
      <ul className="space-y-2">
        {view.contract.contracts.map((contract) => (
          <li key={contract.document_id} className="space-y-3 rounded-lg border p-3">
            <NamedRecord
              name={contract.title ?? 'No title stated'}
              entity="documents"
              id={contract.document_id}
              sourceSystem={source}
            />
            <Quotes contract={contract} sourceSystem={source} />
            {isRead(contract) ? (
              <ReadTerms contract={contract} asOf={asOf} />
            ) : (
              <p className="text-sm">
                The terms of this contract were not read, so no date is worked out. Its words do not
                have the one form this platform reads.
              </p>
            )}
          </li>
        ))}
      </ul>
    </AccountSection>
  );
}

export function DocumentsSection({ view }: { view: AccountView }) {
  const source = view.scope.source_system;
  return (
    <AccountSection view={view} name="documents">
      <ul className="space-y-2">
        {view.documents.documents.map((document) => (
          <li key={document.id} className="space-y-1 rounded-lg border p-3 text-sm">
            <NamedRecord
              name={document.title ?? 'No title stated'}
              entity="documents"
              id={document.id}
              sourceSystem={source}
            />
            <p className="text-muted-foreground">
              <Words>{documentWords(document)}</Words>
            </p>
            <ul>
              {document.links.map((link) => (
                <li key={link.basis} className="flex flex-wrap items-baseline gap-x-2">
                  <span>
                    Names the customer {linkWords(link)}: &ldquo;{link.matched_token}&rdquo;
                  </span>
                  <DocumentSpanLink
                    documentId={document.id}
                    start={link.start}
                    end={link.end}
                    sourceSystem={source}
                  />
                </li>
              ))}
            </ul>
          </li>
        ))}
      </ul>
    </AccountSection>
  );
}
