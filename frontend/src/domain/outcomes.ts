/**
 * What a failed write means, and what the page does next (spec §7.6, R-F-7; DERIVED from
 * `app/decisions/approval.py`, `app/api/errors.py` and `app/api/v1/risk.py`).
 *
 * Every POST owns one transaction and rolls back on failure, so an API error means nothing was
 * written. Only a request that never produced an API answer has an unknown outcome, and the page
 * re-reads before it offers a retry. No POST is ever retried automatically.
 *
 * A brief's decision and a situation's (VS-04) fail in the same ways. Each has its own words.
 */

import { ApiError, NetworkError, isApiFailure, type ApiFailure } from '@/api/client';
import { COPY } from '@/copy';

/** The fixed messages of §7.6's table. */
export const OUTCOME_MESSAGES = {
  staleHead: 'Someone recorded a decision on this brief meanwhile.',
  defect:
    'The API refused this decision because this page sent an inconsistent request. Nothing was written.',
  briefChanged: 'This brief changed since you opened it.',
  payloadMismatch:
    "This brief's stored payload no longer matches its hash, so decisions on it are refused.",
  scopeUnresolved: 'No support ticket exists to resolve the date from. Choose an explicit date.',
  conflictUnresolved:
    "The policy has no rule for {customer}'s conflict over {object} at {date}, so nothing was written and another date is needed.",
  nothingWritten: 'Nothing was written.',
  invalid: 'The API refused the request as invalid. Nothing was written.',
} as const;

/** What the War Room says of a decision on a situation (VS-04 plan §8). None speaks of a brief. */
export const SITUATION_MESSAGES = {
  noDecisions: 'No decisions recorded for this situation yet.',
  staleHead: 'Someone recorded a decision on this situation meanwhile.',
  changed: 'This situation changed since it was shown. Nothing was recorded.',
  choiceCleared: 'The situation changed, so your choice was cleared. Your note is kept.',
  gone: 'No two functions disagree on this deal at this date any more. Nothing was written.',
  payloadMismatch:
    'The stored copy of this situation no longer matches its hash, so decisions on it are refused.',
  unreadable: "The API's answer could not be read, so the result is unknown.",
  recorded: 'It was recorded. The history includes it.',
  notRecorded: 'It was not recorded, so you can send it again.',
  cannotTell:
    'The situation changed before the result could be checked, so this page cannot tell whether your decision was recorded.',
  checkFailed: 'The check did not succeed, so the result is still unknown.',
} as const;

const STALE_HEAD_REASONS = new Set([
  'SUPERSEDES_REQUIRED',
  'PREDECESSOR_NOT_HEAD',
  'CONCURRENT_DECISION',
]);

export interface UnresolvedConflict {
  /** The customer's source id. */
  customer: string;
  /** What Support and Sales disagree over: a deal's source id. */
  object: string;
}

export type WriteFailure =
  /** 409 DECISION_CONFLICT, the chain moved: reload it and keep the form. */
  | { kind: 'stale-head'; error: ApiError }
  /** 409 DECISION_CONFLICT PREDECESSOR_NOT_ON_BRIEF: a defect; reload the chain. */
  | { kind: 'defect'; error: ApiError }
  /** 409 PAYLOAD_HASH_CONFLICT REQUEST_HASH_MISMATCH: reload the brief; keep the note. */
  | { kind: 'brief-changed'; error: ApiError }
  /** 409 PAYLOAD_HASH_CONFLICT STORED_PAYLOAD_MISMATCH: decisions on this brief are refused. */
  | { kind: 'payload-mismatch'; error: ApiError }
  /** 422 SCOPE_UNRESOLVED: Auto found no ticket to take the date from. */
  | { kind: 'scope-unresolved'; error: ApiError }
  /** 409 CONFLICT_UNRESOLVED: the same date would stop at the same conflict, so no retry. */
  | ({ kind: 'conflict-unresolved'; error: ApiError } & UnresolvedConflict)
  /** 422 INVALID_REQUEST: the field messages. */
  | { kind: 'invalid'; error: ApiError; fields: string[] }
  /** 404: the brief or the assessment does not exist. */
  | { kind: 'not-found'; error: ApiError }
  /** Any other API error: nothing was written; a retry may be offered. */
  | { kind: 'nothing-written'; error: ApiError }
  /** No API answer: re-read before offering a retry. */
  | { kind: 'unknown'; error: NetworkError }
  /** The API answered in a shape this frontend cannot read, or the page failed. */
  | { kind: 'unreadable'; error: unknown };

/** `loc: message` for each entry of a validation error's details. */
export function fieldMessages(error: ApiError): string[] {
  const details = error.details;
  if (!Array.isArray(details)) return [];
  return details.map((detail) => {
    const location = Array.isArray(detail.loc) ? detail.loc.map(String).join('.') : '';
    const message = typeof detail.message === 'string' ? detail.message : 'invalid';
    return location === '' ? message : `${location}: ${message}`;
  });
}

/** What `409 CONFLICT_UNRESOLVED` names, or null when its details are not in the documented form. */
function unresolvedConflict(details: unknown): UnresolvedConflict | null {
  const { customer_source_id: customer, object_ref: object } = Object(details) as Record<
    string,
    unknown
  >;
  if (typeof customer !== 'string' || typeof object !== 'string') return null;
  return { customer, object };
}

function classifyApiError(error: ApiError): WriteFailure {
  if (error.code === 'DECISION_CONFLICT') {
    return STALE_HEAD_REASONS.has(error.reason ?? '')
      ? { kind: 'stale-head', error }
      : { kind: 'defect', error };
  }
  if (error.code === 'PAYLOAD_HASH_CONFLICT') {
    return error.reason === 'STORED_PAYLOAD_MISMATCH'
      ? { kind: 'payload-mismatch', error }
      : { kind: 'brief-changed', error };
  }
  if (error.code === 'SCOPE_UNRESOLVED') return { kind: 'scope-unresolved', error };
  if (error.code === 'CONFLICT_UNRESOLVED') {
    const conflict = unresolvedConflict(error.details);
    if (conflict !== null) return { kind: 'conflict-unresolved', error, ...conflict };
  }
  if (error.code === 'INVALID_REQUEST')
    return { kind: 'invalid', error, fields: fieldMessages(error) };
  if (error.status === 404) return { kind: 'not-found', error };
  return { kind: 'nothing-written', error };
}

/** Classify what a POST's failure means (§7.6). */
export function classifyWriteFailure(error: unknown): WriteFailure {
  if (!isApiFailure(error)) return { kind: 'unreadable', error };
  const failure: ApiFailure = error;
  if (failure instanceof ApiError) return classifyApiError(failure);
  if (failure instanceof NetworkError) return { kind: 'unknown', error: failure };
  return { kind: 'unreadable', error: failure };
}

/** What a failed decision on a situation means, in the situation's words. */
export function situationFailureMessage(failure: WriteFailure): string {
  switch (failure.kind) {
    case 'stale-head':
      return SITUATION_MESSAGES.staleHead;
    case 'defect':
      return OUTCOME_MESSAGES.defect;
    case 'brief-changed':
      return SITUATION_MESSAGES.changed;
    case 'payload-mismatch':
      return SITUATION_MESSAGES.payloadMismatch;
    // A refused action names its reason and no field: the page sent one that does not fit.
    case 'invalid':
      return failure.fields.length === 0 ? OUTCOME_MESSAGES.defect : OUTCOME_MESSAGES.invalid;
    // A 404 of any other code, such as an API without this route, says nothing about the deal.
    case 'not-found':
      return failure.error.code === 'SITUATION_NOT_FOUND'
        ? SITUATION_MESSAGES.gone
        : OUTCOME_MESSAGES.nothingWritten;
    case 'unknown':
      return COPY.unknownOutcome;
    case 'unreadable':
      return SITUATION_MESSAGES.unreadable;
    // The last two are refusals of an assessment, which this route cannot answer.
    case 'nothing-written':
    case 'scope-unresolved':
    case 'conflict-unresolved':
      return OUTCOME_MESSAGES.nothingWritten;
  }
}

/** The request id to show with a failure, when one arrived. */
export function failureRequestId(failure: WriteFailure): string | null {
  const error = failure.error;
  return isApiFailure(error) ? error.requestId : null;
}
