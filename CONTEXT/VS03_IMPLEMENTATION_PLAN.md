# VS-03 — Executive Account 360 — plan

**Version:** v1, 2026-12-24
**Status:** PROPOSED. Nothing is built. It waits for the owner's decisions in §10.
**Baseline:** `main` at `4dc5d72` (VS-02 closed, pipeline screen merged)
**Brief:** `AI_CEO_POST_LAYER1_STRATEGY.md` §10.3. Where this plan goes further, §10 asks.

## 1. Goal

VS-03 answers one question: **"What does the CEO need to know about this customer before an executive
review?"**

Pick a customer and a date, and get one page with everything the platform knows about that customer. It
adds almost no new intelligence. It proves that VS-01 (risk) and VS-02 (pipeline) fit together. It is
fully deterministic: no language model, no prediction, no score.

## 2. What the CEO sees

The right-hand column is the flagship demo customer, Meridian Textiles (CUST-007), at 2026-09-18.

| # | Section | Shows | Meridian Textiles |
|---|---|---|---|
| 1 | **At a glance** | One line for each section below, always in the same order | — |
| 2 | **Risk** | The stored VS-01 band, the rules behind it, and the brief with its decision status | CRITICAL; a brief exists |
| 3 | **Support** | Ticket counts and the tickets, by VS-01's own definitions | 5 tickets in 9 days; 4 open, 3 of them high priority |
| 4 | **Deals** | Open deals with the original amount, the INR amount and the rate notice; won deals, listed only | DEAL-001, negotiation, USD 5,361.44 (INR 455,722.40), 90% stated, expected 2027-03-05 |
| 5 | **Projects** | Status, dates, budget | **None recorded** |
| 6 | **Contract** | The terms, quoted from the contract, and the dates that follow from them (D2) | Effective 2023-03-08; 36 months, then yearly; next renewal 2027-03-08; last day for notice 2026-12-08 |
| 7 | **People** | Account owner, deal owners, ticket assignees, project leads (D3) and their managers. One row per person, with every role | 7 people: Vikram Pillai (account and deal owner), four support engineers, two managers |
| 8 | **Documents** | Each document that names the customer, and the exact words that link it | DOC-005, DOC-006, DOC-009 |
| 9 | **Timeline** | What happened up to the date, then what is dated after it | Renewal comes three days after the deal's expected close |
| 10 | **What this page cannot say** | Limitations and data-quality notes | — |

The last line of the Contract row shows why one page helps. The deal, its open tickets and the notice
deadline, 81 days away, sit in three different records today.

## 3. What the data holds

Measured from `data/demo/` for this plan. Most accounts are partly empty, so empty sections are the
normal case and not an error.

| Fact | Count | What it means here |
|---|---|---|
| Customers with no deal, project or ticket at all | 8 of 50 | The page must still work and say so |
| Customers with no ticket / no deal / no project | 15 / 22 / 34 | Each section needs a stated absence |
| Customers named in a document | 3 (CUST-007, 015, 021) | 47 pages say that no document names the customer |
| Customers with a contract on file | 2 (CUST-007, 021) | 48 say that no contract is on file, never that the customer has none |
| Customers whose deals are in more than one currency | 7 | Original amounts are never added across currencies |
| Projects in progress after their planned end date | 8 of 22 | The page states both facts and draws no conclusion |
| Project budgets | 22, none with a currency | Shown as "currency not recorded", never converted |
| Won deals | 14, with only an *expected* close date | Never placed on the timeline as a closing |
| Accounts whose project lead has no other role there | 16 of 16 with a project | Without D3, nobody running the project is named |

## 4. Honesty rules

1. **Every section either cites its records or states that nothing is recorded.** An empty section is
   never a zero, a dash or a missing heading.
2. **Not known is different from none.** Without a stored assessment, the risk section says
   `UNASSESSED`. It never says "no risk".
3. **Same numbers everywhere.** Ticket counts come from VS-01's signal function, bands from its stored
   assessments, deal amounts from VS-02's own functions. Nothing is worked out a second way.
4. **A missing exchange rate removes only the INR amounts.** The original amount stays, and a note names
   the currency. The rest of the page is unaffected.
5. **A date the platform works out is labelled as worked out,** with its rule and the quoted words.
6. **The page does not advise.** It has no new action, score or ranking. Recommendations stay in VS-01's
   brief, which the page links to.
7. **The date does not rewind records.** Only a ticket's open or resolved state follows the date. Deals,
   projects and people are as recorded now, and the page says so.

## 5. How it is built

- **One read-only route:** `GET /api/v1/accounts/{customer_id}?as_of=…&source_system=csv_demo`, where
  `customer_id` is the source id, such as `CUST-007`. `as_of` is required, as in VS-02. An unknown
  customer is `404 CUSTOMER_NOT_FOUND`, a code that already exists.
- **Calculated on every request, in one read-only snapshot.** No new table, migration, dependency,
  service or write.
- **The answer** holds the account, its `account_hash`, the limitation texts and the citations, in the
  same form as VS-02's view. The hash changes when a decision is recorded, because the page shows it.
- **New code:**

| File | Job |
|---|---|
| `app/accounts/` | `facts.py` reads; `contract_terms.py` reads the two term sentences; `timeline.py`, `people.py` and `view.py` assemble; `service.py` runs it |
| `app/persistence/repositories/account_queries.py` | The few plain reads that no existing module offers |
| `app/api/v1/accounts.py`, `accounts_schemas.py` | The route and its typed response |
| `scripts/vs03_acceptance.py` | The acceptance command |

- **Reused as they are:** `resolve_scope`, `edges_of_type`, `compute_signals`, `derive_links`,
  `read_deal_facts`, `valued_deal`, `convert`, the risk reads, and `decision_status`.
- **Document links are derived in memory,** by the same function that VS-01 stores them from. The
  Documents section therefore works before any assessment has run.
- **Contract terms are read by two fixed patterns** ("Effective date: …" and "Term: … months, renewing
  annually unless either party gives … days' written notice"). A contract that does not match is quoted
  and marked "terms not read". Nothing is guessed.
- **Personal data:** names, titles and departments only. The page leaves out email addresses.

## 6. What stays frozen, and what must change on purpose

Layer 1, VS-01 and VS-02 are frozen, with their configuration, migrations and `data/`. The strategy
document is never touched. Approving this plan authorises exactly these edits to existing files:

| File | Edit |
|---|---|
| `app/api/v1/router.py` | Register the new route |
| `app/relationships/model.py` | One new edge, `project_owned_by` — **only if D3 is yes** |
| `Makefile` | One new target, `verify-vs03` |
| `README.md` | The route, a VS-03 section, the test counts |
| `test_m1_boundary.py` | Allow `app/accounts/` and the acceptance script to use the shared foundation |
| `test_vs02_boundary.py` | Allow `app/accounts/` to use the FX and pipeline packages |
| `test_m8_boundary.py` | Allow `app/accounts/` to read a brief's decision status |
| `test_m2_boundary.py` | Seven edges become eight — **only if D3 is yes** |
| `test_f1_openapi.py`, `test_i2_readme.py`, `test_g2_security_boundary.py` | Add the route, the README section and the acceptance script |

Each edit extends a list. None weakens a check. M1 starts with a scratch run that confirms this list. If
another frozen test fails, work stops and the owner decides.

## 7. Milestones

Each is one commit and needs the owner's go.

| | Delivers | Main proof |
|---|---|---|
| **M1** | The account, calculated in Python, for any customer and date | All 50 customers build without error; every citation resolves |
| **M2** | The route, its response types and error handling | The API's answer equals M1's; the database is unchanged by a request |
| **M3** | `make verify-vs03`, the mutation audit, the README section | §9 items 1 to 8 pass in one recorded run; then the backend is closed |
| **M4** | The screen (D4) | §8 |

**The gate for M1 to M3:** the whole backend suite with 0 failed and 0 skipped; `app/` coverage at 100%;
ruff 69 and mypy 9, unchanged; the secret scan at 0; one migration head, `070e4968a497`;
`make verify-vs01` and `make verify-vs02` pass, with VS-01's three payload hashes unchanged.

## 8. The screen (M4)

- **The Account 360 room opens** and a new agent, `ACCOUNT_AGENT`, moves in. It follows the hiring
  checklist in `frontend/README.md`; the NEW HIRE welcome is already built. The War Room and the Copilot
  Desk stay locked.
- **The panel starts with a customer picker.** The page also opens from a customer's name in the CEO
  inbox and in the pipeline panel.
- **It shows §2 in order,** in the office and in Classic view, in every state: loading, error, empty,
  not assessed, unknown customer. The date comes from the top bar.
- **No new library.** The first-load JavaScript is 208 KB of its 250 KB budget, so the panel is loaded
  only when it is opened.
- **Its gate** is the pipeline screen's: type, lint and format checks, unit tests with `src/api` and
  `src/domain` at 100%, all browser tests, and no serious accessibility finding.
- **Needs the owner's Mac:** the reference screenshots, which are already waiting from the last screen.
  Doing both at once saves a round.

## 9. Done when

1. The account builds for all 50 customers, and every section cites records or states an absence.
2. CUST-007 shows exactly the values in §2, and its project section states that none is recorded.
3. The 8 customers with no records of any kind each get a complete page of stated absences.
4. Two requests for the same customer, date and data give the same bytes and the same hash.
5. Every citation resolves to a stored field or to exact words in a document.
6. For all 50 customers, support counts equal VS-01's, and deal amounts equal VS-02's view.
7. No customer's page contains another customer's record. DOC-007, the Deltaforge contract, never
   appears on Meridian's page, although the same person owns both documents.
8. A request writes nothing, and VS-01's and VS-02's acceptance commands still pass.
9. The CEO can open the page from the office, the keyboard and Classic view.

## 10. Decisions for the owner

| # | Question | Recommendation |
|---|---|---|
| **D1** | Does VS-03 get its own recommendation and approval step? VS-01's plan says VS-03 *may* reuse those parts | **No.** The strategy calls this a composition slice. The page shows VS-01's brief and its decision status, and links to it. New decisions belong to VS-04 |
| **D2** | May the page work out the next renewal and the last day for notice from the contract's words? | **Yes,** labelled as worked out, with the rule and the quote. It is the most useful fact on Meridian's page. It is arithmetic on stated terms, not legal advice. If no, the page only quotes the terms |
| **D3** | Should the people section name project leads? The strategy's list leaves them out, and it needs one added line in a frozen VS-01 file | **Yes.** In all 16 accounts with a project, the lead appears nowhere else on the page. If no, the page states that the lead is not shown |
| **D4** | Is the screen part of VS-03? VS-02's came later, as a separate plan | **Yes, as M4.** Otherwise the slice ends with nothing to look at |

Approving this plan approves D1 to D4 as recommended, authorises §6's edits, and starts M1 only.

## 11. Not in this plan

New risk signals, predictions, scores, a comparison of customers, a portfolio page, history of past
pages, export or print, editing records, document search, generated text, login and roles, and VS-04.

**Deployment is separate and needs its own approval.** The hosted site does not have VS-02 yet either.

This plan is the specification. It is short on purpose: VS-02's ran to 4,124 lines. The exact field names
and limitation texts are fixed by M1's tests and reported at its gate. A question this plan does not
answer is brought to the owner and is not settled in code.
