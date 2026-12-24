# Pipeline screen — short plan

**Version:** v1, 2026-12-24
**Status:** APPROVED by the owner on 2026-12-24, with D1–D3 as recommended. P1 is built;
its record is in `FRONTEND_SPECIFICATION.md` §19. P2 needs the owner's go.
**Baseline:** `main` at `19484c5` (VS-02 closed and merged)
**Extends:** `FRONTEND_SPECIFICATION.md` (§9.1, §9.13, D-F-4) and settles U-5 of `VS02_IMPLEMENTATION_PLAN.md`

## 1. Goal

VS-02 calculates the sales pipeline, but only the API shows it. This plan gives it a screen: the
**Pipeline Room**, which today is locked and reads "Opens with VS-02", opens with a new agent,
`PIPELINE_AGENT`. Clicking the agent opens the pipeline panel. Classic view shows the same panel as a
page.

The screen only reads. It uses one existing route, `GET /api/v1/pipeline/view`, plus the customer and
employee lists the app already loads for names. **No backend file changes.**

## 2. What the CEO sees

The panel, top to bottom. The figures are the demo data's at 2026-09-18, to show the scale; the screen
takes every one from the API.

| # | Section | Shows |
|---|---|---|
| 1 | **Headline** | Open pipeline INR 73,442,577.10, or INR 32,375,999.45 weighted by the source's stated probabilities. 30 open deals of 44. Directly below, the exchange-rate notice of §3 |
| 2 | **At-risk customers with open deals** | Each customer that has a risk band of WATCH or above and an open deal, with the band and the amount: CUST-007 CRITICAL, INR 455,722.40; CUST-036 WATCH, INR 499,000.00 |
| 3 | **Concentration** | The top five customers and the owners, each with amount and share, as labelled bars. An unweighted/weighted switch, because the leader differs: CUST-042 unweighted, CUST-015 weighted |
| 4 | **Breakdowns** | By stage, expected close month, owner, currency and risk band. Currency rows show the original amount and the INR amount. Months without deals are kept, so gaps are visible |
| 5 | **Open deals** | All 30: customer, owner, stage, amount, probability, INR amount, expected close, in the API's order. Each deal links to its record |
| 6 | **What this view cannot say** | The API's nine limitation texts, word for word, and any data-quality notes |
| 7 | **Technical details** | View hash, data fingerprint, rate set, versions, the HHI figures, and "Show the API call" |

The panel follows the date in the top bar. Customer and owner names come from the entity lists, as in
the inbox.

**When there is no normal answer:**

| Situation | The panel shows |
|---|---|
| Risk has not been assessed for this date | Every figure as usual. The risk sections say so, and point to "Run assessment". After a run, the panel reloads |
| The date is Auto and nothing has run yet | The existing "choose a date or run an assessment" message, because this route needs a date |
| A currency has no rate (`409 FX_RATE_MISSING`) | Which currencies have no rate, and in which rate set. No partial total |
| No open deals | An empty state, with the closed-deal count |
| Loading, or any other error | The same states as every other panel, with the request id and Retry |

## 3. Honesty rules

- **The rates are illustrative** (USD 85, EUR 100, INR 1; stated for 2026-10-01). A fixed notice sits
  under the headline, not only in the limitations.
- **Weighted is not a forecast,** and the word "forecast" is never used for it. There is no win rate.
- **A risk band never changes an amount.** Bands only group deals.
- **The frontend calculates no money.** It shows the API's totals. Amounts stay text and are padded to
  two decimals, never rounded (no amount in the view has more than two).

## 4. In the office

- The Pipeline Room's door opens, the crates go, and a desk with a wall screen comes in. The other three
  rooms stay locked.
- `PIPELINE_AGENT` shows as working only while its request is really in flight. It takes no part in the
  risk assessment's replay, because it has no part in that run.
- **"NEW HIRE!"** plays once per browser, as D-F-4 directs. It was never built, so it is built here. It
  is skipped under reduced motion, and never covers a panel.

## 5. Work, in two phases

Each phase is one commit, and needs the owner's go.

**P1 — The screen works, in both views**
- The response schema, the query, and its reload after an assessment or an ingestion.
- The panel (its own file, not more of `AgentPanel.tsx`), the pure logic in `src/domain/pipeline.ts`,
  the roster entry, the open room and a plain desk.
- Recorded API responses: the view before an assessment, the view after it, and the 422 for a missing
  date. The 409 cannot occur with the demo data, so its test uses a hand-written body in the API's
  error format, and says so.
- The fixed copy added to the specification's Appendix A, and a dated section there that records this
  plan's decisions.

**P2 — The office welcomes it**
- The room's furniture and wall screen, the NEW HIRE ceremony, and the working state.
- The hiring checklist for VS-03 onward, in `frontend/README.md`. The office plan promised it, and it is
  not there.

**Tests that change on purpose:** the three that fail once the room opens (`roster.test.ts`,
`labels.test.tsx`, `office.spec.ts`), the type and fixture lists, the Appendix A count, and, if D2 is
approved, the percentage guard. VS-02's plan counted four; the fourth, `domain.test.ts`, only checks the
sign's wording and still passes.

**No new library.** The bars are plain HTML. Classic view's JavaScript is 201 KB of its 250 KB budget.

## 6. The gate, for each phase

- `npm run check` and `npm run build` pass, with `src/api` and `src/domain` at 100% coverage.
- `npm run e2e` passes, with new scenarios for the panel in both views, before and after an assessment,
  and the accessibility scan on the panel. **The browser tests have not run since before VS02-M4,** so P1
  starts with a baseline run on today's `main`.
- The panel's headline, shares and view hash equal the API's own answer in the browser test.
- The backend diff is empty, the four repository-scan tests pass, and the secret scan reports 0.

**What needs the owner's Mac:** the reference screenshots are macOS-only. The new agent appears in the
office and in Classic view's agent list, so most of the ten will change. They are re-recorded on the Mac,
after looking at the difference. The office frame rate (§9.10) is also measured there.

## 7. Not in this plan

Editing deals or rates, live rates, a forecast, history or trends, charts over time, filters and export,
sorting the deals table, the pipeline inside CEO briefs, and VS-03.

**Deployment is separate, and needs its own approval.** The hosted site does not have the VS-02 backend
yet, so the frontend and the backend must go out together.

## 8. Decisions for the owner

| # | Question | Recommendation |
|---|---|---|
| **D1** | Does this wait for F7 (login and roles)? | **No.** The screen only reads, over the synthetic demo data, and the hosted demo has no login today |
| **D2** | May this screen show percentages? D-F-2 says "no percentage anywhere", and a test enforces it. The rule exists so that risk never looks like a score | **Yes, for two things only:** a share of pipeline (25.56%) and a deal's stated probability (90%). Risk stays a word. The test keeps banning `%` everywhere but the one file that formats these. If not, they show as 0.2556 and 90 |
| **D3** | Build the NEW HIRE ceremony now? | **Yes, in P2.** D-F-4 directs it, and VS-03 to VS-05 will reuse it. P1 is useful without it |

Approving this plan approves D1 to D3 as recommended, and starts P1 only.

## 9. Done when

1. The Pipeline Room is open, and `PIPELINE_AGENT` opens the panel from the office, the staff directory,
   the keyboard and Classic view.
2. Every figure on the panel comes from the API's response for the date shown.
3. The rate notice is always visible with the headline, and all nine limitations are on the page.
4. Every situation in §2's second table has a test.
5. Risk is still shown only as a word, and the other three rooms are still locked.
6. Both phases passed §6's gate, and the backend is unchanged.
