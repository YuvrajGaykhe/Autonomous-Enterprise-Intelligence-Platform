# VS-04 — Cross-Functional CEO Decision — plan

**Version:** v1, 2026-12-26
**Status:** APPROVED by the owner on 2026-12-26, with D1 to D6 as recommended, §6's edits and all four milestones.
All four are built: M1 (§7.1), M2 (§7.2 and §7.4), M3 (§7.5) and M4 (§7.3 and §7.6). The owner reviewed and
approved M1 to M4 on 2026-12-27. Merging and deployment need their own approval.
**Baseline:** `main` at `77727ab` (VS-03 closed, clean-up merged)
**Brief:** `AI_CEO_POST_LAYER1_STRATEGY.md` §10.4. Where this plan differs from it, §10 asks.

## 1. Goal

VS-04 answers one question: **"What should the organization do when functions disagree about the same
situation?"**

Finance joins Support and Sales. Where two or more of them want different things for the same deal, the
platform shows every position with its evidence. It names the rule that settles the disagreement, keeps the
overruled positions, and records the CEO's decision. Where no rule settles it, it says so and the CEO chooses.

It is fully deterministic: no language model (D5), no prediction, no score.

## 2. What the CEO sees

A **situation** is one deal on which two or more functions propose different next steps, on one date.

The demo data's main case is Meridian Textiles (CUST-007) and DEAL-001, a sale of more seats, on 2026-09-18:

| Function | Wants | Because |
|---|---|---|
| **Sales** | Close the deal faster | It is in negotiation at 90% |
| **Support** | Pause the deal until the tickets are resolved | 3 high-priority tickets are open past their target |
| **Finance** (new) | Renew the contract before pursuing the deal | The customer can give notice until 2026-12-08. The deal is expected to close on 2027-03-05, almost three months later |

The rule recommends **pausing the deal** (D1). Sales's and Finance's positions stay on the page, whole and
cited. Finance's date is the most useful of the three: it tells the CEO until when the customer can give notice.

Moving the date shows every kind of case. This was measured on the demo data, for every day from 2026-01-01 to
2027-03-31:

| Dates | What the room shows |
|---|---|
| From 2025-12-09 to 2026-03-08 | Nothing: no two functions disagree |
| From 2026-03-09 | DEAL-001: Sales against Finance. Renew first (D2) |
| 5 to 7 May 2026 | Also DEAL-002 (Keystone Motors): Sales against Support, **undecided**. The CEO chooses. VS-01 cannot assess these three days at all |
| From 2026-08-24 | DEAL-001: all three functions. Pause |
| From 2026-12-09 | DEAL-001: the last day for notice has passed, so Finance is silent. VS-01's own rule applies: pause |

**This is one customer on most dates.** On 2026-09-18, Sales has a position on 8 of the 30 open deals, and Support
and Finance on one each, the same one. The room says what it looked at, so a short list never looks like a fault.
More cases need more data, and any new row in the demo data would change VS-01's three recorded hashes.

## 3. Honesty rules

1. **Every position is shown whole,** with its evidence, whether it prevailed, was overruled or is undecided.
2. **Undecided is never dressed as a recommendation.** The page names the rule that was tried and the condition
   that does not hold, or says that no rule covers these positions together.
3. **No disagreement is dropped silently.** Today, two actions that no rule names together both stand and nobody
   is told. In VS-04 they are an undecided situation.
4. **Finance says what the contract allows, not what the customer will do.** "Can give notice until", never "may leave".
5. **An empty room states what was checked:** how many open deals, and on how many each function has a position.
6. **Nothing is carried out.** An approval is a record. The person's name is as typed, not verified.
7. **The date does not rewind records.** Only tickets and the contract's dates follow it. Deals are as recorded now.
8. **A decision belongs to the situation as it was shown,** and so to its date.

## 4. Words

| Word | Meaning |
|---|---|
| **Position** | What one function wants for one deal, with its reason and citations. VS-01's term, unchanged |
| **Situation** | One deal with positions from two or more functions that propose different actions |
| **Outcome** | How a situation stands: *decided* by one named rule, or *undecided* with the reason |
| **Rulebook** | VS-01's conflict rules as they are, and VS-04's own |

## 5. How it is built

### 5.1 The modules

One new package, `app/situations/`. Callers learn two functions, and everything else is behind them.

| Module | Its interface | What it hides |
|---|---|---|
| `service.py`, **the seam that the route, the acceptance command and the tests cross** | `situations_at(session, as_of, source_system)` and `decide(session, …)` | Which records are read, who is asked, how it is settled, hashing, what is stored and when |
| `settle.py` | `settle(positions, rulebook, …)`: one outcome per situation | Finding situations, choosing the rule, its conditions, the overruled positions. Pure: no database, clock or order dependence |
| `finance.py` | A third `Analyst`, at the seam that Support and Sales already use | Reading the contract's terms, and comparing the last day for notice with the expected close |
| `rules.py` | `load_rulebook()` | Reading `situation_rules.yaml` on top of VS-01's rules, and refusing two rules for the same positions |
| `app/decisions/approval.py` (exists) | Gains a `DecisionBook`: where one kind of decided thing is stored | The order of checks, the hash check, one history per item, two people deciding at once. VS-01's risk briefs and VS-04's situations are its two adapters |

### 5.2 How a disagreement is settled

- **A situation is found without any rule:** one deal, two or more functions, different actions.
- **One rule settles it, or none does.** A rule names the whole set of actions it settles. It applies when exactly
  those are present and its conditions hold. Otherwise the situation is undecided.
- **Rules are never chained,** so three rules that form a circle cannot trap it. The data holds no circle, so a test
  with invented rules proves this.
- **Three rules cover every case in §2's table except the undecided one.** One is VS-01's:

| Rule | Positions together | Recommends | When | Cites |
|---|---|---|---|---|
| `CONF-001`, VS-01's, read and not copied | Sales, Support | Pause the deal | Risk at least ELEVATED, and an overdue high-priority ticket | DOC-003, DOC-009 |
| `SIT-001` | Sales, Finance | Renew first | Always: Finance speaks only when the dates cross | DOC-006 |
| `SIT-002` | Sales, Support, Finance | Pause the deal | As CONF-001 | DOC-003, DOC-009 |

Support with Finance alone has no rule, because no such case exists. If one appears, it is undecided.

### 5.3 The routes, and what is stored

- **`GET /api/v1/situations?as_of=…&source_system=csv_demo`** works everything out for each request, in one read-only
  snapshot, like VS-02 and VS-03. There is no "run" step, and the room is never empty because somebody forgot one.
- **`POST /api/v1/situations/decisions`** is the only new write. It works the situation out again and compares it with
  what the person saw. If a fact changed in between, the answer is `409` and nothing is recorded. Otherwise it stores
  the situation as shown, once, and the decision on it.
- **Approving** a decided situation approves its recommendation. Approving an undecided one must name one of the
  positions. **Rejecting** approves none of them. A later decision supersedes the earlier one, as in VS-01.
- **Two new tables,** `situations` and `situation_decisions`, in one migration that changes no existing table.
- **VS-01's churn brief for the same customer is shown beside the situation** with its decision status. It is no part of
  the hash, so neither decision can disturb the other (D3).

### 5.4 What was proved, in a throwaway copy of `77727ab`

- VS-01's three hashes are unchanged with Finance running beside it: `e93c29cf`, `08c99ced`, `a6240ac1`.
- Every row of §2's date table, for all 455 days. On 2026-09-18 the answer's hash is the same before and after VS-01's
  assessment is run.
- An approval of a changed situation, of an action nobody proposed, and of an undecided situation without a choice are
  each refused. Of four approvals sent at once, one is stored.
- The migration goes down and up again with decisions stored. The version that is live today answers as before with the
  two new tables present.
- One request takes about half a second and 356 database queries on this machine. M1 reads in bulk and sets a limit on
  the number of queries, because the live site's database is reached over a network.

### 5.5 Shapes compared and not chosen

| Question | Not chosen | Why |
|---|---|---|
| Where do three functions get settled? | Widening VS-01's reconciler, as the exploration proposed | It edits several more of VS-01's frozen files. Pairs that no rule names would still pass silently, so its loader must demand a rule for cases that do not exist |
| How is a three-way settled? | One pair after another | When three rules form a circle, the order in which the pairs are taken picks the winner, and no rule says so |
| When is a situation stored? | On a separate run, before anyone decides, as VS-01 does | Two writes in place of one, and a situation that has since changed could still be approved |
| Where is a situation stored? | As a second risk brief, in VS-01's tables | Tried: it changes VS-03's hash for that customer, because an account view lists its risk briefs |

## 6. What stays frozen, and what must change on purpose

Layer 1 and VS-01 to VS-03 are frozen, with their configuration, migrations and `data/`. The strategy document is never
touched. The throwaway copy held what M1 and M2 need, and the whole backend test suite was run against it. The only tests
that objected are named below, or read `README.md`. The rows for M3 and M4 are expected, not measured. Approving this plan
authorises exactly these edits to existing files:

| File | Edit | In |
|---|---|---|
| `app/intelligence/contract.py` | One function, `FINANCE`, and one action, `RENEW_CONTRACT_BEFORE_DEAL` | M1 |
| `config/intelligence/action_catalogue.yaml` | That action's entry. The policy version stays 1, because no VS-01 result can change | M1 |
| `tests/unit/test_m6_policy.py` | The action's row, and `FINANCE` in the list of functions | M1 |
| `tests/unit/test_config_repeats.py` | 13 configuration files become 14 | M1 |
| `tests/unit/slice_grants.py` | VS-04's one entry: its files and what they import | M1, M2 |
| `app/decisions/approval.py` | The `DecisionBook`. `record_decision` and `decision_history` keep their interface | M2 |
| `tests/unit/test_m8_boundary.py` | The second append-only trigger by name (D4). "Writes only through its repositories" now checks the book, and must catch the same planted faults | M2 |
| `app/persistence/models/__init__.py`, `app/api/v1/router.py` | The two tables and the two routes | M2 |
| `app/api/errors.py` | One code, `SITUATION_NOT_FOUND` | M2 |
| `scripts/product_facts.toml` | One write, one error code, one migration | M2 |
| `tests/unit/test_f1_openapi.py` | The two routes in its lists | M2 |
| `tests/integration/test_vs02_api.py` | Gives the new route its date, so it is checked like the others | M2 |
| `Makefile` | One target, `verify-vs04` | M3 |
| `tests/unit/test_g2_security_boundary.py` | The new acceptance script, if it starts a program or makes a web request | M3 |
| `README.md` | The routes, "three writes" becomes four, a VS-04 section, the test counts, and the newest migration's name in the recorded runs | M1 to M3 |
| `frontend/` | §8. Its own record goes in the specification's §19 | M4 |

Each edit extends a list or moves a check whole. None weakens one. If another frozen file needs a change, work stops and
the owner decides.

## 7. Milestones

Each needs the owner's go.

| | Delivers | Main proof |
|---|---|---|
| **M1** | Finance, the rulebook and `situations_at`, in Python. Nothing is stored | §2's date table, checked by a second calculation from the CSV files that imports nothing from `app`; every citation resolves |
| **M2** | The two routes, the two tables, `decide` | The API's answer equals M1's; the refusals and the four-at-once case of §5.4; the migration goes up and down with decisions stored |
| **M3** | `make verify-vs04`, on the shared run module that the clean-up left for its first user; the mutation audit; the README section | §9 items 1 to 8 pass in one recorded run; then the backend is closed |
| **M4** | The War Room | §8 |

**The gate for M1 to M3:** the whole backend suite with 0 failed and 0 skipped; `app/` coverage at 100%; ruff 69 and
mypy 9, unchanged; the secret scan at 0; one migration head; `make verify-vs01`, `verify-vs02` and `verify-vs03` pass,
with VS-01's three hashes unchanged.

### 7.1 M1 record (2026-12-26)

- **Built:** `app/situations/`, `app/persistence/repositories/situation_queries.py` and
  `config/intelligence/situation_rules.yaml`. There is no route yet, and nothing is stored.
- **§2's date table holds** in a second calculation, `tests/integration/vs04_oracle.py`, which works from the CSV files
  and imports nothing from `app`. The two agree on all 455 days of the table, and on 304 answers over randomly changed
  data sets, a run that is not part of the suite.
- **Every task was reviewed by a second author,** who planted faults in a copy. The reviews found real gaps, all
  closed: the second calculation did not compare what each position cites; no test would have noticed the reading
  service recording a decision, or the churn assessment being looked up for the wrong date's data.
- **Finance's wording was corrected.** The plan said that the customer can end the contract until 8 December. Notice by
  then stops the renewal of 2027-03-08, three days after the deal's expected close. §2 and D2 now say so.
- **Before 2025-12-09 the room is not always empty:** the notice of the first renewal was then still open, so Finance
  also speaks on DEAL-001. §2's first row now starts on that date.
- **One request takes 212 database queries** in place of 356, and a test refuses more than 215. Most of them are VS-01's
  own reading of the 13 customers with a deal in negotiation.
- **A known limit, stated in the answer:** a rule gives the same reason and cites the same documents for every deal, and
  some of those are Meridian's own. On another customer's deal they would not be that customer's. The demo data has no
  such case, and VS-01's `CONF-001` has the same limit.
- **Gate:** 11811 tests (9630 unit, 185 contract, 1806 integration, 190 end-to-end), 0 failed, 0 skipped; `app/` coverage
  100% over 9718 statements; ruff 69, mypy 9; secret scan 0; head `070e4968a497`. `make verify-vs01`, `verify-vs02` and
  `verify-vs03` pass, and VS-01's three payload hashes are unchanged. Measured as in §7.1 of VS-03's plan.

### 7.2 M2, first half (2026-12-26)

The first of two waves. The second half is in §7.4.

- **`DecisionBook` in `app/decisions/approval.py`:** VS-01's order of checks now serves any kind of decided thing. For
  risk briefs nothing changed: the old and the new module gave the same records, errors, messages and log lines on
  60,000 generated histories. A situation's decision emits its own event, so `append_decision` emits none.
- **Two tables and one migration,** `5d39d5ba6828`, with the append-only trigger of D4 on both. The database also refuses
  a decision that is neither an approval with its action nor a rejection without one.
- **Tried on PostgreSQL:** of four first decisions at once one is stored, in 200 rounds; the migration goes down and up
  with decisions stored, and removing it leaves the schema as it was before.
- **The version that is live today** (`main` at `77727ab`) answers its GET routes as before with the two tables present.
- **For the deployment:** once the live database is upgraded, a checkout without this migration can no longer run any
  migration command there. Taking the tables away again deletes the decisions, and must be done from a checkout that has
  the migration. Going back to the earlier version of the site needs neither.
- **One frozen test beyond §6,** `test_vs02_readme.py`, was approved by the owner on 2026-12-26. It demanded the older
  migration's name in the README, where VS-02's own scenario demands what its command prints now. Two lines of it now
  ask for the current migration, which must build on VS-02's. VS-01's example in the README keeps the older name, as
  its own frozen test asks, and says so.
- **Gate:** 11881 tests (9670 unit, 185 contract, 1836 integration, 190 end-to-end), 0 failed, 0 skipped; `app/` coverage
  100% over 9804 statements; ruff 69, mypy 9; secret scan 0; head `5d39d5ba6828`. The three acceptance commands pass, and
  VS-01's three payload hashes are unchanged. Two tests failed in the full run on a line of the README. It was put back,
  and those tests and every other test that reads the README then passed.

### 7.3 M4's two preparations (2026-12-26)

- **A new agent is hired completely:** `hired.test.ts` and `hired.test.tsx` walk the whole roster. `FINANCE_AGENT` was
  hired in a copy and one step at a time left out, to see that each is noticed.
- **The panels' shared pieces** are in `src/panels/parts.tsx` and `src/data/shownDate.ts`. 28 Classic pages gave the same
  HTML before and after, apart from request times.
- **The recorded API answers were recorded again,** because the backend changed. Only ids, times and durations differ. A
  test helper that failed for one recording in sixteen was corrected.
- **No test notices these yet, so the War Room needs its own:** a room opened with no agent in it; an agent without a
  desk, or furniture in the doorway; a panel without its error state; a lazily loaded panel whose file name does not end
  in `Panel`; an agent that works for another agent's request, or never shows that its own failed; a schema missing from
  the contract tests; a wall screen without its text.
- **Gate:** type, lint and format checks clean; 928 unit, component and contract tests pass, with `src/api` and `src/domain`
  at their 100% limit; all 123 browser tests pass, without the picture comparison, because the reference pictures are
  the owner's Mac's; first load 209.9 of 250 KB.

### 7.4 M2, second half (2026-12-26)

- **Built:** `decide`; the two routes, `app/api/v1/situations.py`, with response types that describe the whole payload;
  the error code; the README's rows and its section on the routes. M2 is complete.
- **What is stored is what was shown.** A test commits a change to the data before every single statement of `decide`, for
  five kinds of change. Each time the decision is refused with no row, or recorded with exactly the shown payload.
- **Two people at once:** of several first decisions, or several successors, one is stored. The others get
  `409 DECISION_CONFLICT`: `SUPERSEDES_REQUIRED` for a first decision, `CONCURRENT_DECISION` for a successor. Both mean that
  somebody was first, and the War Room must say so in its own words, because the inbox's text speaks of a brief.
- **No secret and no typed text comes back:** a test plants a marker in seven stored columns, in the request and in the
  database password, and searches the answers, their headers and the log.
- **Queries:** reading the decisions costs one more for each situation, and two more once it is decided. On 2026-09-18 a
  request now takes 213, or 215 with its situation decided, which is the limit that the test sets for that date.
- **Every task was reviewed by a second author,** who planted 48 faults in copies. Seven were caught only
  after the reviewers added tests, among them a GET that ignores `source_system`, a person's name in the log, and a
  reading function that writes through the decision book.
- **Gate:** 12,039 tests pass (9,728 unit, 185 contract, 1,936 integration, 190 end to end), none failed or skipped. The
  three earlier acceptance commands pass, VS-01's brief hash is unchanged, there is one migration head, `5d39d5ba6828`,
  and the linter, type and secret counts are the baseline's (69, 9, 0).
- **Frontend:** only its recorded answers and its generated types changed, and in the types only the two routes were
  added. No screen uses them yet; that is M4.

### 7.5 M3 record (2026-12-26)

- **Built:** `scripts/acceptance_run.py`, the run that this and later acceptance commands share; `scripts/vs04_acceptance.py`
  and `make verify-vs04`; the end-to-end scenario; the README section; and the mutation audit. `app/` did not change.
- **§9 items 1 to 8 pass in one run** of `make verify-vs04`: 14 passed, 0 failed, 1 skipped. The skipped check is the full
  test suite, which runs with `--with-tests`. The command takes about four minutes, most of it for VS-03's command, which
  runs VS-01's and VS-02's in turn. Every run printed the same report.
- **It takes no expected value from the code it checks.** Each is a literal from this plan or its documents, or is read from
  an entity route or VS-01's assessment. A test pins the first eight characters of DEAL-001's hash, `1824f202`.
- **Each live check is shown to fail:** the scenario alters one served value at a time and names every check that must then
  fail. The command's reviewer also broke the application in 41 ways, which closed five gaps in the command.
- **The mutation audit** made 780 deliberate faults in throwaway copies: 664 from two lists fixed before their first run, and
  116 that the reviewers added where the lists had gaps. None exposed a defect.

| Target | Faults | Caught before | Caught by a new test | Change nothing | Left uncaught |
|---|---|---|---|---|---|
| `settle.py` | 57 | 56 | 1 | 0 | 0 |
| `rules.py` | 109 | 90 | 16 | 2 | 1 |
| `finance.py` | 34 | 34 | 0 | 0 | 0 |
| `view.py` | 86 | 60 | 26 | 0 | 0 |
| The rules file and the new action | 30 | 30 | 0 | 0 | 0 |
| `service.py` | 100 | 95 | 4 | 1 | 0 |
| `facts.py` | 29 | 22 | 4 | 3 | 0 |
| The two repositories | 54 | 45 | 6 | 3 | 0 |
| The routes and their types | 95 | 81 | 14 | 0 | 0 |
| The decision book | 25 | 23 | 2 | 0 | 0 |
| The migration and the tables | 45 | 45 | 0 | 0 | 0 |
| The reviewers' own, first half | 41 | 17 | 14 | 4 | 6 |
| The reviewers' own, second half | 75 | 45 | 28 | 2 | 0 |
| **All** | **780** | **643** | **115** | **15** | **7** |

- **The new tests** are `tests/unit/test_vs04_mutation_closure.py` and `tests/integration/test_vs04_closure.py`. The lists
  and tools are not in the repository. The sha256 of each list: first half
  `5e1a655884f5561b9ee187a4cb716c0ad17245fcbaf2775b0c54f31cd19feb4a`, second half
  `20d6a223698379e268533c1cea2f49f71b3c1c9a897d523f24d29a30433dcff1`, and the reviewers' two
  `4db2261d3d6124b867c12a419cacccb12ad96881c8388462c40a5397203da8fc` and
  `e9fec337c75561c4ad8b39dfdac736791dfff3a7a4b8dbb3630ce8006088bfb7`.
- **Left uncaught on purpose:** RL057 (a rule id keeps the spaces around it, as VS-01's does) and six far-fetched ones, such
  as a limit of 50 positions. Two faults in the word order of a refusal at start-up (RL034, RL054) are caught in most runs
  and not in all, because the order depends on the process.
- **What the command cannot see:** an existing row that a read changes in place, because it counts rows. A test of the
  read-only snapshot covers the transaction that builds the answer. Two refusals, `CONCURRENT_DECISION` and
  `STORED_PAYLOAD_MISMATCH`, are proved by M2's tests only.
- **Small gaps left in the scenario:** five conditions of the command can be switched off without a test noticing, such as
  an extra key in the body of a refusal.
- **While Sales and Support are undecided there is no churn brief.** On 2026-05-05 to 2026-05-07 VS-01's assessment run
  answers `409 CONFLICT_UNRESOLVED`. The War Room must show the situation without one.
- **Found in frozen files and left alone:** by their code, the commands of VS-02 and VS-03 would use the database named by a
  `?dbname=` in `DATABASE_URL` instead of their own. VS-04's refuses such an address.
- **Of §6's edits, one was not needed:** `test_g2_security_boundary.py` passes as it is.
- **Gate:** 12,261 tests pass (9,850 unit, 185 contract, 1,972 integration, 254 end to end), none failed or skipped;
  `app/` coverage is 100%; the linter, type and secret counts are the baseline's (69, 9, 0); there is one migration head,
  `5d39d5ba6828`; the four acceptance commands pass, and VS-01's three hashes are unchanged.

### 7.6 M4 record (2026-12-27)

- **Built:** the War Room, with `FINANCE_AGENT` in it, in the office and in Classic view. The panel lists the date's
  situations, and the CEO decides on each of them there. `CONTEXT/FRONTEND_SPECIFICATION.md` §19 "War Room — VS-04 M4"
  holds the full record, with what it supersedes and the choices made.
- **§9 item 9 is proved by the browser tests.** The room is opened from the office, the staff directory, the keyboard, a
  link and Classic view. A decision made there is then shown in both views and equals the API's own answer.
- **An approval cannot be carried over to facts nobody has read.** A choice belongs to the payload hash it was made on.
  When the situation changes, the choice is cleared, the note is kept, and the page says so.
- **Found in the panel's review and fixed before the first commit:** after a lost connection, Retry could have replaced
  the person's own decision, recorded late; and a click could replace somebody else's decision, which had arrived
  meanwhile, without a word. Each fix has a test that failed before it.
- **The band beside "not assessed".** A situation works out its own risk band, also at a date that VS-01 has not
  assessed. The page now says that this band is not an assessment.
- **Found in an older room and fixed:** the Analyst Bullpen's whiteboard had blocked the door from the Data Dock since the
  office was built. Agents walked round it. It now stands beside the door.
- **Each gap that §7.3 lists has a test now,** over the whole roster where it applies. The wall screen is the exception:
  the War Room has none.
- **Review:** each of the four tasks was reviewed by a second author, who planted faults in copies: 30 in the data
  layer, 40 in the room, 71 in the panel and 30 for the browser tests. Two were left uncaught, and neither changes
  anything a reader can see.
- **Known and left alone:** the CEO inbox's form for a brief is built as the War Room's was before the first fix above. By
  its code, its Retry can also replace a decision that was recorded late. It belongs to VS-01's screen and awaits the
  owner's word.
- **Gate:** type, lint and format checks clean; 1,083 unit, component and contract tests pass, with `src/api` and
  `src/domain` at their 100% limit; all 160 browser tests pass, 35 of them this screen's, without the picture
  comparison; no serious or critical accessibility finding; first load 213.1 of 250 KB. The backend's code did not
  change, and its 12,261 tests pass again.

## 8. The War Room (M4)

- **First, two small preparations** from the architecture review, in commits of their own: tests that a new agent is
  hired completely (candidate 4), and the shared pieces of the panels moved to files named after what they hold
  (candidate 6). Nothing looks different after them.
- **The room opens and `FINANCE_AGENT` moves in** (D6), by the hiring checklist in `frontend/README.md`. The Copilot Desk
  stays locked.
- **The panel lists the date's situations,** undecided ones first. A situation shows each function's position side by
  side, the rule and its documents or the reason it is undecided, the churn brief beside it, and the decision's history.
- **Deciding works as in the CEO inbox:** approve or reject with a note and a name. For an undecided situation, the CEO
  first picks one of the positions. After a `409` the page shows the situation again as it now is.
- **It works in the office and in Classic view,** in every state: loading, error, nothing to decide, decided, undecided.
- **Its gate** is VS-03's: type, lint and format checks, unit tests with `src/api` and `src/domain` at 100%, all browser
  tests, no serious accessibility finding, and the first load within its 250 KB.
- **Needs the owner's Mac:** the reference screenshots and the frame rate, both still waiting from earlier screens.

## 9. Done when

1. On 2026-09-18, DEAL-001 shows three positions, each with citations that resolve, and names the rule that settled it.
2. §2's date table holds, and the undecided case names the condition that does not hold.
3. A reader can reach the recommendation from the positions, the rule and the documents alone.
4. Two requests for the same date and data give the same bytes and the same hashes.
5. Rules that form a circle settle nothing by accident: the situation has one named rule or is undecided.
6. Finance sees no ticket, stage, probability or amount. Support and Sales see no contract dates. A test enforces it.
7. Reading writes nothing. A decision on a changed situation is refused, and a stored one cannot be edited or deleted.
8. VS-01's, VS-02's and VS-03's acceptance commands still pass, and VS-01's three hashes are unchanged.
9. The CEO can open the room from the office, the keyboard and Classic view, decide, and see the decision recorded.

## 10. Decisions for the owner

**Settled earlier:** the CEO approves or rejects; Finance is the third function; a conflict that no rule covers is shown
as undecided, and the CEO chooses; the War Room opens as the last milestone.

| # | Question | Recommendation |
|---|---|---|
| **D1** | Which position wins when all three disagree on DEAL-001? | **Support's: pause the deal.** The customer tied the deal to the tickets (DOC-009), and no document ranks the renewal above them. It also agrees with VS-01's brief on the same deal. Finance's date stays in view |
| **D2** | Which wins when only Sales and Finance disagree? | **Finance's: renew first.** Until 8 December the customer can give notice, which stops the contract that the extra seats would be added to from renewing |
| **D3** | If the churn brief is already decided and VS-04 recommends something else, do both decisions stand? | **Yes, both.** They answer different questions. The page shows the churn decision beside the situation |
| **D4** | May the database itself refuse to edit or delete a VS-04 decision? It needs raw SQL in one migration, which was allowed once, for VS-01 | **Yes,** for one named trigger. Otherwise VS-04's record is weaker than VS-01's |
| **D5** | The strategy puts the first generated text in VS-04: a language model that explains the decision, never makes it. Build it now? | **Not now.** The rules and positions already explain it. It would send customer data to an outside provider, and the live site has no login, so any visitor could spend its budget. It can follow later as a step of its own |
| **D6** | Who moves into the War Room? | **`FINANCE_AGENT`.** It is the only new responsibility in this slice |

Approving this plan approves D1 to D6 as recommended, authorises §6's edits, and starts M1 only.

## 11. Not in this plan

Generated text (D5); a fourth function; new demo data; Finance's view of unpaid invoices, which the data does not hold;
carrying a decision over to another date; a list of past decisions across dates; carrying out a decision; login and
roles; and VS-05.

**Deployment is separate and needs its own approval.** For the first time since October it also needs a change to the
live database: the two new tables must be there *before* the new version is published. The version that is live today
works with them present. Adding them needs the database's own credential, which only the owner has.

A question this plan does not answer is brought to the owner and is not settled in code.

---

# Appendix A — the contract, fixed at M1 and M2

```python
def situations_at(session, *, as_of: date, source_system: str) -> SituationsView
def decide(session, *, as_of, source_system, object_ref, payload_hash, actor,
           decision, action, note, supersedes_id, decided_at) -> SituationDecision

def settle(positions, rulebook, *, band, open_sla_breach_high_count) -> tuple[Outcome, ...]

DecisionBook(kind, find, decisions, insert)            # in app/decisions/approval.py
append_decision(session, book, *, brief_id, payload_hash, …) -> DecisionRecord
history_of(session, book, brief_id) -> tuple[DecisionRecord, …]
```

**What a caller must know.** The caller owns the session and its transaction, and an error that `decide` raises must end
that transaction, because the situation may already have been stored in it. `situations_at` writes nothing. The order
is undecided first, then the highest risk band, then the deal id by code point; no amount is ever part of it. The answer
of `situations_at` is one consistent state only inside one snapshot, which the route provides. `decide` runs in an
ordinary READ COMMITTED transaction and relies on the hash instead. It reads no clock.

**One situation's payload,** which the hash covers. Every key is always present:

| Key | Holds |
|---|---|
| `situation_version`, `rules` | 1, and both rule files' versions by name |
| `scope` | VS-01's scope whole: source system, date and how it was given, data fingerprint, record counts |
| `customer`, `risk_band` | The entity, id and name, and VS-01's band |
| `object_ref`, `object_name` | The deal |
| `positions` | In VS-01's form, one per function |
| `outcome` | `state`, `rule`, `recommended_action`, `rationale`, `evidence`, `conditions`, `why` |

In a *decided* outcome `why` is empty. In an *undecided* one the recommendation and the rationale are null, `rule` is the
rule that was tried or null, and `why` says in sentences what does not hold. `conditions` lists every condition of the
rule with what it requires, what was found and whether it holds.

**Beside it, and outside the hash:** the decisions and `decision_status`; `churn`, with the id of the stored assessment at exactly this scope or
null, and each of its briefs with its hash, policy version and decision status; the limitation texts; and what was looked
at. The fingerprint covers the whole source system, so a change to any of its records changes every situation's hash.

| `decide` answers | When |
|---|---|
| `201` | Recorded, with `approved_action`, or null for a rejection |
| `404 SITUATION_NOT_FOUND` | No two functions disagree on that deal at that date |
| `409 PAYLOAD_HASH_CONFLICT` | The situation is no longer the one that was shown, or a stored one no longer matches its hash |
| `409 DECISION_CONFLICT` | The decision does not follow the latest one, or somebody else was first |
| `422 INVALID_REQUEST` | An action that nobody proposed, none for an undecided situation, one with a rejection, or another than the recommendation for a decided one. Also a request that cannot be read |
