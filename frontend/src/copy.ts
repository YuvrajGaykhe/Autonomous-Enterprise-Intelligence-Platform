/**
 * Fixed copy (spec Appendix A; D-F-1, D-F-2, D-F-7, D-F-13).
 *
 * Every Appendix A string lives here exactly once, and every surface renders it from here. A
 * guard test reads Appendix A from the specification and checks both. `{name}` marks a value
 * the surface fills in; `fill` substitutes it.
 */

export const COPY = {
  productName: 'AI CEO HQ',
  decisionDisclaimer: 'Identity is recorded, not authenticated. Nothing is executed.',
  aboutAgents:
    "These agents are the system's rule-based components. In VS-01, no language model, embedding or prompt produces any part of a brief.",
  bandLegend: 'A band is a policy artefact, not a probability.',
  replayBanner: 'Replay of recorded results · as_of {date}',
  alreadyAssessedBanner: 'Already assessed: replaying recorded results',
  unknownOutcome: 'The result is unknown. Checking what was recorded…',
  emptyDecisionChain: 'No decisions recorded for this brief yet.',
  inboxNoBrief: 'No customer is at WATCH or above on this date.',
  inboxNoAssessment: 'No assessment exists for this date yet. Run one from the top bar.',
  memoryNoRecords: 'No records yet: run an ingestion first.',
  unsupportedBrief: 'This brief uses payload version {n}, which this frontend does not support.',
  webglFallback:
    'The 3D office could not start on this device, so you are in Classic view. Every panel works the same.',
  mockSourceHostedOnly: 'This mock source runs in local mode only.',
  lockedRoom: 'Opens with VS-0{n}',
  pipelineRates:
    '{currency} figures use illustrative exchange rates stated for {date}. They are not market rates.',
  pipelineWeighted:
    'Weighted amounts multiply each deal by the probability its source states. They are not a forecast.',
  pipelineUnassessed:
    'Risk has not been assessed for this date, so no deal is in a risk band. Run an assessment from the top bar.',
  pipelineRateMissing: 'No figure can be shown: rate set {version} holds no rate for {currencies}.',
  pipelineNoOpenDeals: 'This snapshot holds no open deal.',
  newHire: 'NEW HIRE!',
  accountChoose: 'Choose a customer to see everything recorded about it on one page.',
  accountUnknown: 'This source system holds no customer {id}.',
  accountUnassessed:
    'Risk has not been assessed for this customer at this date. Not assessed does not mean no risk. Run an assessment from the top bar.',
  accountRateMissing:
    'Deals in {currencies} have no {currency} amount, and there is no {currency} total: rate set {version} holds no rate for {currencies}. The original amounts stay.',
  accountWorkedOut:
    "The platform worked these dates out from the contract's own words. This is arithmetic, not legal advice.",
  situationNone: 'No two functions want different things for the same deal at {date}.',
  situationUndecided:
    'No rule settles this disagreement, so nothing is recommended. The choice is yours.',
  situationUnassessed:
    "This customer's churn risk has not been assessed for exactly this date, so there is no churn brief to show. Not assessed does not mean no risk. The risk band above was worked out for this situation only, by the same rules. It is not an assessment.",
  situationNoBrief:
    "This customer's churn risk was assessed for this date, and the assessment called for no brief.",
  situationMovedOn:
    'The decision stands on the situation as it was shown when it was sent. The situation has changed since.',
} as const;

/** Agent role lines for panel headers (Appendix A). */
export const ROLE_LINES = {
  connector: 'Fetches records from one configured source into Layer 1.',
  memory: 'Holds the canonical Layer 1 records every agent reads.',
  linker: 'Links documents to customers by exact id and exact name.',
  signals: "Computes each customer's signals and risk band.",
  sales: 'States the commercial position on each customer.',
  support: 'States the support position on each customer.',
  reconciler: 'Resolves conflicting positions by a named policy, and keeps the dissent.',
  briefWriter: 'Writes the cited brief the CEO decides on.',
  pipeline: 'Adds up the open pipeline, and shows which customers and owners it depends on.',
  account: 'Gathers everything recorded about one customer on one page.',
  finance: 'States what a contract still allows, and shows where the functions disagree.',
  ceo: 'You decide. The system recommends; nothing is executed.',
} as const;

/** Substitute `{name}` markers. A marker without a value is left as it is. */
export function fill(template: string, values: Readonly<Record<string, string | number>>): string {
  return template.replace(/\{(\w+)\}/g, (marker, name: string) =>
    name in values ? String(values[name]) : marker,
  );
}
