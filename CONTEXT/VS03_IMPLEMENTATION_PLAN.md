# VS-03 — Executive Account 360 — plan

**Version:** v1, 2026-12-24
**Status:** COMPLETE, and closed on 2026-12-25 (§7.5). The owner approved the plan on 2026-12-24, with D1 to
D4 as recommended and §6's edits, and then each milestone: M1 (§7.1), M2 (§7.2), M3 (§7.3) and M4 (§7.4).
Appendix A holds the contract.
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
  `customer_id` is the source id, such as `CUST-007`. `as_of` is required, as in VS-02, and is not before 1900-01-01: VS-01's
  signals look back from it and fail near the calendar's first day. An unknown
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
- **Document links are published as opaque objects,** as VS-01's citations are, because a security test
  refuses any published field name with "token" in it. The answer still holds A2's four keys.
- **An id that contains "/" cannot be opened by this route,** because the address ends there. No demo id does.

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
| `test_m6_boundary.py` | The same read, which this test guards too. M1 found it missing here; the owner approved it on 2026-12-24 |
| `test_m2_boundary.py` | Seven edges become eight — **only if D3 is yes** |
| `test_vs02_api.py` | Leave the account route out of the routes that answer as before while a VS-02 configuration file is refused, because it reads the same files. M2 found it missing here; the owner approved it on 2026-12-24 |
| `test_g2_secret_canary.py` | Fill in the account route's `customer_id`, so its answers are scanned for leaks too. M2 found it missing here; the owner approved it on 2026-12-24 |
| `scripts/secret_scan.py` | Allow the made-up customer id CUST-007 in the recorded account responses, as it already is in the recorded briefs. M4 found it missing here; the owner approved it on 2026-12-25 |
| `test_f1_openapi.py`, `test_i2_readme.py`, `test_g2_security_boundary.py` | Add the route, the README section and the acceptance script |

Each edit extends a list. None weakens a check. The account's note for a missing rate is
`DEAL_RATE_MISSING`, because VS-02 lets only its route state the API's `FX_RATE_MISSING`. M1 starts with a scratch run that confirms this list. If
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

### 7.1 M1 record (2026-12-24)

- **Built:** `app/accounts/`, `app/persistence/repositories/account_queries.py`, and the edge
  `project_owned_by`. There is no route yet.
- **All 50 customers** match a second calculation, `tests/integration/vs03_oracle.py`, at seven dates. It
  works from the CSV files and imports nothing from `app`. Every citation resolves, and a request writes
  nothing.
- **Gate:** 10371 tests (8489 unit, 185 contract, 1603 integration, 94 end-to-end), 0 failed, 0 skipped;
  `app/` coverage 100% over 9049 statements; ruff 69, mypy 9; secret scan 0; head `070e4968a497`.
  `make verify-vs01` and `make verify-vs02` pass, and VS-01's three payload hashes are unchanged.
- **How it was measured:** in a Linux cloud container, with the suite split over four databases. Four lines
  of two older connectors run only when a connection times out. The container's network refuses the
  connection at once, so those tests were run once more against an address that does not answer, as in VS-02.
- **A fault found and fixed:** VS-01's signals add amounts in the caller's decimal context, so a strict
  caller made the page fail. The account service now gives them the project's own context.
- **One frozen test beyond §6,** `test_m6_boundary.py`, was approved by the owner during M1.

### 7.2 M2 record (2026-12-24)

- **Built:** `GET /api/v1/accounts/{customer_id}`, its response types, its row and section in the README.
- **The API's answer equals M1's** for all 50 customers, before and after an assessment, and the hash can be
  recomputed from the answer. The request runs in one read-only snapshot and leaves every table as it was.
- **Answers:** 200; `404 CUSTOMER_NOT_FOUND`; 422 for a request that cannot be read; otherwise a plain 500.
  A missing exchange rate is a 200 without the INR amounts.
- **Found by the tests and fixed:** a date near the calendar's first day and a blank `source_system` were a
  500. The route now refuses both, and every date before 1900. VS-02's route has the second fault too; it
  is frozen, so it stays. (Amended on 2026-12-25, approved by the owner with the clean-up plan: VS-02's
  route and VS-01's assessment run now refuse both, and every date before 1900, by the same rules.)
- **Two frozen tests beyond §6,** `test_g2_secret_canary.py` and `test_vs02_api.py`, were approved by the
  owner during M2.
- **Gate:** 10993 tests (9058 unit, 185 contract, 1656 integration, 94 end-to-end), 0 failed, 0 skipped;
  `app/` coverage 100% over 9328 statements; ruff 69, mypy 9; secret scan 0; head `070e4968a497`.
  `make verify-vs01` and `make verify-vs02` pass, and VS-01's three payload hashes are unchanged. Measured
  as in §7.1.

### 7.3 M3 record (2026-12-25)

- **Built:** `scripts/vs03_acceptance.py` and `make verify-vs03`, the README section, and the mutation audit.
- **§9 items 1 to 8 pass in one run** of `make verify-vs03`: 13 passed, 0 failed, 1 skipped. The skipped
  check is the full test suite, which runs with `--with-tests`. The command takes about five minutes, most of
  it for VS-01's and VS-02's own commands, which it runs as item 8 asks. Two runs print the same report.
- **It takes no expected value from the account code.** Each one is a literal from this plan, or comes from
  VS-01's assessments, VS-02's view or the entity routes. VS-01 stores no ticket total, so that one count is
  compared with the ticket records.
- **Each live check is shown to fail:** the end-to-end tests alter one served value at a time and name every
  check that must then fail.
- **The mutation audit** made 712 deliberate faults in throwaway copies, from three lists fixed before their
  first run. No fault went unexplained, and none exposed a defect.

| Target | Faults | Caught by the tests of M1 and M2 | Caught by a new test | Proved to change nothing |
|---|---|---|---|---|
| `contract_terms.py` | 91 | 87 | 3 | 1 |
| `timeline.py` | 90 | 88 | 2 | 0 |
| `people.py` | 83 | 79 | 4 | 0 |
| `view.py` | 242 | 205 | 29 | 8 |
| `facts.py` | 64 | 58 | 5 | 1 |
| `account_queries.py` | 63 | 39 | 22 | 2 |
| `service.py` | 34 | 20 | 14 | 0 |
| The route | 40 | 35 | 5 | 0 |
| The edge `project_owned_by` | 5 | 5 | 0 | 0 |
| **All** | **712** | **616** | **84** | **12** |

- **The new tests** are `tests/unit/test_vs03_mutation_closure.py` and
  `tests/integration/test_vs03_account_closure.py`; each docstring names the faults it catches. The response
  types had their own 1284 faults in M2. The lists and tools are not in the repository. The sha256 of each list:
  contract terms, timeline and people `3d19bb39544cae0926b61f7e14b7bdec8b6d865b593d9e259be72488a81a7f55`; the view
  `d4cb78993f6fb44f05957944bab36d865641a1f5a98f22a11214fa24de93601b`; the rest
  `b9854de2b65133b67af9a922615ccfb0af47a85876b2f300f274610fb3648fe3`.
- **The 12 that change nothing:** CT021 (a wider digit pattern, which the date reader refuses); AV077, AV101,
  AV156, AV187, AV224, AV235, AV237 and AV241 (conditions and limits that no built account can reach); FA047
  (an order that no reader sees); RD014 and RD063 (a second row that a unique constraint forbids).
- **Of §6's edits, two were not needed:** `test_m1_boundary.py` and `test_g2_security_boundary.py` pass as they
  are, because the command reuses VS-02's and imports nothing from `app`.
- **The README section stands after "Frontend and demo",** because the frozen `test_vs02_readme.py` keeps VS-02
  and that section together.
- **Found in a frozen file and left alone:** the commands of VS-01 and VS-02 do not limit the length of the
  configured database's name. PostgreSQL cuts names at 63 characters, so with a name of exactly 63 they would
  recreate the configured database itself. VS-03's command refuses such a name.
- **Gate:** 11226 tests (9161 unit, 185 contract, 1690 integration, 190 end-to-end), 0 failed, 0 skipped;
  `app/` coverage 100% over 9328 statements; ruff 69, mypy 9; secret scan 0; head `070e4968a497`.
  `make verify-vs01` and `make verify-vs02` pass, and VS-01's three payload hashes are unchanged. Measured
  as in §7.1.

### 7.4 M4 record (2026-12-25)

- **Built:** the Account 360 room, `ACCOUNT_AGENT`, and its panel with the customer picker. The page opens from
  the office, the staff directory, the keyboard and Classic view, and from a customer's name in the CEO inbox
  and in the pipeline panel. The address names the customer, so a link, a reload and Back keep the page.
- **It shows §2 in order,** in both views and in every state: loading, error, empty, not assessed and unknown
  customer. All 50 customers were rendered at nine dates from the API's own answers. Every figure and date on
  the 450 pages equals the answer, and no page has a gap or a blank.
- **The tests were tested:** 117 deliberate faults were put into throwaway copies of the panel, its words and
  the office. The tests caught 113. One more is caught by an assertion added for it, one sat in code that did
  nothing and was removed, and two change nothing that a reader can see.
- **The office asks for no account.** `ACCOUNT_AGENT` works at its desk only while its panel's own request is in
  flight. The two new agents are welcomed one after the other.
- **In the CEO inbox a row now holds two links:** the customer's name opens the account, and the rest of the row
  opens the brief, as before.
- **Found and fixed:** an account opened about 3,000 pixels down its page the second time a name far down the
  pipeline panel was followed; a page that a link opens now starts at its top. A picture taken with `still=1`
  could show an agent turned away from its desk. Two browser tests visited all their pages inside a single
  30-second limit, with little to spare; each is now one test per page.
- **One frozen file beyond §6,** `scripts/secret_scan.py`, was approved by the owner during M4. It gains one
  allow-list line, for the customer id `CUST-007` in the recorded account.
- **Gate:** type, lint and format checks clean; 886 unit and component tests, with `src/api` and `src/domain` at
  100%; 123 browser tests; no serious accessibility finding; 0 failed and 0 skipped. The first load is 209.8 KB
  of 250 KB, the panel's own chunk 8.6 KB of 50 KB, and there is no new library. `app/`, `config/`, `migrations/`
  and `data/` are unchanged, and the whole backend suite passes: 11227 tests (9162 unit, 185 contract, 1690
  integration, 190 end-to-end), 0 failed, 0 skipped; ruff 69, mypy 9; secret scan 0; head `070e4968a497`.
- **Open for the owner's Mac:** the ten reference screenshots, which M4 changes again, and the office's frame
  rate. The specification's §19 holds the full record.

### 7.5 Closure (2026-12-25)

- **The owner approved M4 on 2026-12-25.** VS-03 is complete and this plan is closed. The closing commit,
  `docs: close the VS-03 plan`, changes this file and appends §21 to `CONTEXT/AI_CEO_PROJECT_CONTEXT.md`, and
  nothing else.
- **All nine items of §9 hold on the tree committed as `fb845ac`.** One run there of
  `make verify-vs03 ARGS="--with-tests"` exited 0: 14 passed, 0 failed, 0 skipped. It includes V3.14, the full
  test suite, which M3's recorded run left out. The context document's §21.2 holds the report.

| §9 item | Proved by |
|---|---|
| 1 | V3.2 and V3.3 |
| 2 | V3.4 |
| 3 | V3.5 |
| 4 | V3.6 |
| 5 | V3.7 |
| 6 | V3.8 |
| 7 | V3.9 |
| 8 | V3.11 and V3.13 |
| 9 | `frontend/tests/e2e/account.spec.ts`, in M4's browser run (§7.4) |

- **How it was measured:** in the cloud container of §7.1. It was given an address that never answers, which
  the four connector lines named there need, so this one run covers all of `app/`. The Docker image was not
  rebuilt, and `make verify-layer1` was not run.
- **Open, each for the owner:**
  - the ten macOS reference screenshots and the office's frame rate, on the owner's Mac (§7.4);
  - merging to `main`, and deployment. The hosted site serves neither VS-02's route nor this one;
  - the acceptance commands of VS-01 and VS-02 with a database name of exactly 63 characters (§7.3).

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

---

# Appendix A — the account contract, fixed at M1

`account_view(session, *, as_of, source_system, customer_id)` returns `AccountView(view, account_hash,
references, limitation_texts, citations)`. `view` is plain JSON: every key below is always present, dates
are ISO text, decimals are VS-01's `decimal_text`, and there is no float. `account_hash` is the SHA-256
of its canonical JSON. An unknown customer raises VS-01's `UnknownCustomerError`.

## A1. The view

| Key | Value |
|---|---|
| `view_version` | `1` |
| `scope` | `Scope.to_payload()` |
| `versions` | `rules_version`, `linker_version`, `rate_set_version` |
| `customer` | `id`, `name`, `segment`, `industry`, `status`, `since` |
| `glance` | One `{section, state, count}` for each of the eight sections, in the order of A2 |
| the eight sections | A2. Each has a `state` |
| `data_quality` | `{code, entity, id, fields, key}`, ordered by code, id, then key |
| `limitations` | The codes of A5, in that order |

## A2. The sections

`state` is `RECORDED` or `NONE_RECORDED`, except that `risk` is `ASSESSED` or `UNASSESSED`. `count` in
`glance` is the number of rows named in the last column. For an unassessed customer it is null.

| Section | Keys beside `state` | `count` |
|---|---|---|
| `risk` | `band` (`UNASSESSED` when there is none), `executive_worthy` (null then), `satisfied_rules`, `briefs`: `{payload_hash, policy_version, decision_status}` | satisfied rules |
| `support` | `counts`: `total`, `open`, `open_high_priority`, `high_priority_total`, `sla_breaches`, `open_high_priority_sla_breaches`; `policy_escalation`; `busiest_window`: null or `{start, end, count, first_ticket, last_ticket, span_days}`; `tickets`: `{id, subject, priority, category, state, created, resolved, assignee}` | tickets |
| `deals` | `open`: `{id, name, state, stage, amount, currency, probability, expected_close_date, owner, native_weighted, base_unweighted, base_weighted}`; `closed`: `{id, name, stage, amount, currency, expected_close_date, owner}`; `native_totals`: `{currency, unweighted, weighted}`; `base_total`: null or the same shape; `fx`: `{base_currency, rate_set_version, rate_as_of_date, standing, source_note, missing_currencies}` | open and closed deals |
| `projects` | `projects`: `{id, name, status, is_active, start_date, end_date, end_date_passed, budget, budget_currency, lead}`; `budget_currency` is always null | projects |
| `contract` | `contracts`: `{document_id, title, terms_state, effective_date, term_months, notice_days, first_renewal, next_renewal, notice_by, notice_state, quotes}`; `terms_state` is `READ` or `NOT_READ`; `notice_state` is `OPEN`, `PASSED` or null; `quotes`: `{text, start, end}` | contract documents |
| `people` | `people`: `{id, name, title, department, status, roles}`; `roles`: `{role, of, basis, carrier_field}` | people |
| `documents` | `documents`: `{id, title, type, created, updated, links}`; `links`: `{basis, matched_token, start, end}` | documents |
| `timeline` | `past`, `ahead`: `{date, kind, entity, id, basis}`; `later_records` | past and ahead events |

Rows are ordered by id in code-point order, except people and the timeline (A3, A4).

- **Support.** A ticket is on the page when it has a creation date on or before `as_of`, which is VS-01's
  rule. Its `state` is `OPEN` when it has no resolution date on or before `as_of`, otherwise `RESOLVED`.
  `resolved` is null for an open ticket. `busiest_window` is VS-01's escalation window, and `span_days`
  counts from its first ticket to its last. `first_ticket` and `last_ticket` are those two dates.
- **Deals.** Open, valued and weighted are VS-02's definitions, through its functions. An open deal
  without a stage, amount, currency or probability, or with a negative amount, is listed and is in no
  total. `base_total` is null when no open deal is valued, or when any currency has no rate. A deal without
  a rate has null base amounts too. `fx` is always stated. A closed deal is never totalled.
- **`owner`, `assignee` and `lead`** are resolved employee ids. A key that names nobody is null, with a
  note.
- **Projects.** `end_date_passed` is true from the day after the end date, and null without one.
- **Contract.** A document linked to the customer whose type is exactly `contract`.
- **Links** are VS-01's `derive_links` for this scope. A document has at most one link for each basis,
  `EXACT_NAME` before `ID_TOKEN`.

## A3. People

One row for each person. Roles, in this order: `ACCOUNT_OWNER`, `DEAL_OWNER`, `TICKET_ASSIGNEE`,
`PROJECT_LEAD`, `MANAGER`. `of` holds the ids that the role is about, ascending: the customer, the deals,
the tickets on the page, the projects, or the people managed. A manager is the direct manager of someone
who holds one of the first four roles, one level up only. People are ordered by their first role, then by
id.

## A4. Timeline and contract dates

| `kind`, in tie order | `basis` | Date |
|---|---|---|
| `CUSTOMER_SINCE` | `RECORDED` | the customer's creation date |
| `CONTRACT_EFFECTIVE` | `RECORDED` | read from the contract's words |
| `DOCUMENT_DATED` | `RECORDED` | a linked document's creation date |
| `TICKET_RAISED`, `TICKET_RESOLVED` | `RECORDED` | the ticket's dates |
| `PROJECT_START`, `PROJECT_END` | `PLANNED` | the project's dates |
| `DEAL_EXPECTED_CLOSE` | `PLANNED` | an open deal's expected close, never a closed deal's |
| `CONTRACT_NOTICE_BY`, `CONTRACT_RENEWAL` | `WORKED_OUT` | A4's rule |

Events are ordered by date, then kind in the table's order, then id. A date on or before `as_of` is
`past`; a later one is `ahead`. A `RECORDED` event after `as_of` is left out, and `later_records` counts
them. A `CONTRACT_EFFECTIVE` date after `as_of` is the exception: it is `ahead`. A renewal on `as_of` itself
is therefore in `past` while the contract still names it as next; the screen's wording must allow for that.

**Reading the terms.** They are read only when the contract has exactly one line starting "Effective
date:" and exactly one starting "Term:" (a label inside a line does not count), and each matches its pattern in full. A second line for either
label may conflict with the first, and to pick one would be a guess, so `terms_state` is then `NOT_READ`.
`quotes` holds every such line, read or not. A term over 1,200 months or a notice over 3,650 days is not read.

**Contract dates.** The first renewal is the effective date plus the term in months; where that month has
no such day, its last day. Later renewals are each twelve months after the first, counted from the
effective date. `next_renewal` is the first on or after `as_of`. `notice_by` is `next_renewal` minus the
notice days, and `notice_state` is `PASSED` once `as_of` is after it.

## A5. Limitations

| Code | Text |
|---|---|
| `RECORDS_AS_SNAPSHOT` | Records are those of the data snapshot. as_of decides which tickets and dated events are shown and whether a ticket was open; it does not rewind deals, projects, people or documents. |
| `ABSENCE_OF_RECORD` | "None recorded" means that source system {source_system} holds no such record. It does not mean that none exists. |
| `NO_ACTUAL_CLOSE_DATE` | A closed deal carries an expected close date only, so no closing is on the timeline. |
| `FX_STATED_ASSUMPTION` | {base_currency} amounts use rate set {rate_set_version}, stated for {rate_as_of_date}. The rates are an assumption, not a market quotation, and are not matched to as_of. |
| `SOURCE_STATED_PROBABILITY` | Weighted amounts multiply each amount by the probability the source system states. They are not a forecast. |
| `BUDGET_WITHOUT_CURRENCY` | A project budget is recorded without a currency, so it is neither converted nor added. |
| `CONTRACT_DATES_WORKED_OUT` | Renewal and notice dates are worked out from the contract's stated effective date, term and notice period. They are arithmetic, not legal advice, and take no account of a notice or amendment that is not on file. |
| `DOCUMENTS_NAME_THE_CUSTOMER` | A document is listed only when its text holds the customer's id or full name. |
| `DECISIONS_AS_RECORDED_NOW` | A brief's decision status is the one recorded now, not the one at as_of. |

## A6. Data-quality notes

VS-02's deal notes for this customer's deals, and:

| Code | When | `key` |
|---|---|---|
| `PERSON_KEY_MISSING` | A customer, deal, ticket or project on the page names no person. `fields` holds the empty column | null |
| `PERSON_KEY_UNRESOLVED` | It names a person that the source system does not hold | the key |
| `TICKET_UNDATED` | A ticket has no creation date, so it is not on the page | null |
| `PROJECT_DATE_MISSING` | A project has no start or no end date | null |
| `CONTRACT_TERMS_NOT_READ` | A contract's terms were not read (A4) | null |
| `DEAL_RATE_MISSING` | An open valued deal's currency has no rate | the currency |

VS-02's `OWNER_KEY_MISSING` and `OWNER_KEY_UNRESOLVED` are not repeated, because the first two codes
cover them. Its two customer-key codes cannot occur, because the page holds only deals that name this
customer. A manager key that names nobody is noted on the employee.

## A7. Citations and references

`citations` maps each section, and `customer`, to its citations in VS-01's two forms. A stored value that
the view states and that is not null is cited as a record field. A document link, and a contract quote,
is cited as its span. `timeline` repeats the citations behind its events. An empty section has an empty
list. `risk` has none of either form: `references` names the stored assessment and briefs that hold its
evidence, as `{assessment_id, briefs: [{id, payload_hash}]}`. These ids are outside the hash because they
are generated.
