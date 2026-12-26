# Clean-up milestone before VS-04

Date: 2026-12-25. Status: built, merged to `main` (`77727ab`) and live since 2026-12-26. The owner approved the plan on 2026-12-25 with every recommended answer, and the merge separately on 2026-12-26, because every push to `main` publishes the live site. The five read-only checks of the hosted site pass on the new version.

The plan below is the approved one. What was built, measured and done differently is under *Results*, at the end.

## What it does

It closes the faults and removes the obstacles found in the architecture review, so that VS-04 can start on clean ground.

**Kept in every step**

- VS-01's three recorded brief hashes stay the same.
- No check gets weaker. Where a rule moves, it is moved whole.
- One commit per step, each with its tests passing.

## Decisions this plan rests on

Settled before the plan:

1. Frozen files may change, approved once per candidate from the lists below.
2. The clean-up comes before VS-04. Candidates 1 and 5 are part of VS-04. Candidates 4 and 6 come just before its screen.
3. The CEO approves or rejects a VS-04 recommendation.
4. VS-04 opens the War Room as its last milestone.

Settled with the plan:

| | Question | Answer |
|---|---|---|
| Q5 | Which function joins Support and Sales? (VS-04) | Finance |
| Q6 | What does VS-04 do when no rule covers a conflict? | Shows it as undecided; the CEO chooses |
| Q7 | What about 5, 6 and 7 May 2026, where an assessment ends in a server error? | Still stop, but name the customer and the deal |
| Q8 | Where do you approve a new write, error code or migration? | On one page, `scripts/product_facts.toml` |
| Q9 | How does a new slice state what it imports? | One entry in one table |
| Q10 | Does the pipeline refuse dates before 1900? | Yes, like the customer page |
| Q11 | May the rule for reading rules files change to "safe loader, checked for repeated settings first"? | Yes |
| Q12 | How much of candidate 9 do we do? | Only the three fixes to VS-01's command |
| Q13 | Does the "Show the API call" fix move into this milestone? | Yes |

Q5 and Q6 change nothing in this milestone.

## Steps, in order

The order matters: several steps edit the same files.

### 1. Close the import holes (candidate 3, first part)

One new test bans the import forms that some of the twelve readers miss.

- New: `tests/unit/test_import_forms.py`

### 2. Fix VS-01's acceptance command (candidate 9)

- Settings it cannot use end in one line and exit status 2. Today they end in an error trace that can show the database password.
- Its refusal no longer repeats the database name.
- Its test client ignores proxy settings, as VS-02's does.

The shared run module waits for VS-04, its first user. VS-02's and VS-03's commands do not change in this step.

- Changed: `scripts/vs01_acceptance.py`, `tests/unit/test_vs01_acceptance.py`

### 3. One page for writes, error codes and migrations (candidate 2)

- An unapproved addition is refused with a message that names the page.
- A later migration no longer breaks VS-01's and VS-02's commands. VS-01's command checks instead that its own five tables are unchanged.
- **The one thing given up:** those commands, run on their own, no longer stop at a later migration that nobody approved. The test suite still does.
- The search for hidden writes sees more than today, and the read-only test reaches every read route.

- New: `scripts/product_facts.toml`, `scripts/product_facts.py`, `tests/unit/test_product_facts.py`, `tests/integration/test_product_migrations.py`
- Changed: `scripts/vs01_acceptance.py`, `scripts/vs02_acceptance.py`, `tests/unit/test_vs01_acceptance.py`, `tests/unit/test_vs02_boundary.py`, `tests/unit/test_f1_openapi.py`, `tests/unit/test_m8_api_schemas.py`, `tests/integration/test_h4_api_contract.py`, `tests/integration/test_h3_migrations.py`, `tests/integration/test_m8_migration.py`

### 4. One set of rules for valid requests (candidate 7)

- A blank name, a null character or a date before 1900 gets a clear refusal on every route that takes one.
- A mistyped year such as 1026 no longer stores a set of assessments.
- Normal requests keep their answers.

- New: `app/api/v1/stated.py`, `tests/unit/test_stated.py`
- Changed: `app/api/v1/accounts.py`, `app/api/v1/pipeline.py`, `app/api/v1/schemas.py`, `app/api/v1/entities.py`, `app/api/v1/ingestion.py`, `tests/unit/test_vs02_boundary.py`, `tests/unit/test_vs03_boundary.py`, `tests/integration/test_vs02_api.py`, `tests/integration/test_m8_api.py`, `tests/integration/test_f1_runs.py`, `tests/integration/test_f2_entities.py`
- Plans: `CONTEXT/VS01_IMPLEMENTATION_PLAN.md` (§A23), `CONTEXT/VS02_IMPLEMENTATION_PLAN.md` (the date and source rules), `CONTEXT/VS03_IMPLEMENTATION_PLAN.md` (§7.2)

### 5. Name the conflict instead of a server error (Q7)

This list comes from reading the code. It is the only step without a prototype.

- The assessment still stops and stores nothing. The answer names the customer and the deal, under a new error code.
- The office shows that sentence and no longer offers to run it again.
- **A recorded ruling changes:** VS-01's plan (§0.7.9) lets the route give clear answers for five named errors. This makes it six.

- Changed: `app/decisions/conflicts.py`, `app/decisions/reconciler.py`, `app/api/errors.py`, `app/api/v1/risk.py`, `app/api/v1/schemas.py`, `scripts/product_facts.toml`
- Tests: `tests/unit/test_m8_boundary.py`, `tests/unit/test_m6_reconciler.py`, `tests/integration/test_m8_api.py`, `tests/integration/test_m8_api_contract.py`
- Office: `frontend/src/domain/outcomes.ts`, `frontend/src/hud/RunAssessmentControls.tsx`, `frontend/tests/unit/decisions.test.ts`, `frontend/tests/component/run.test.tsx`
- Plan: `CONTEXT/VS01_IMPLEMENTATION_PLAN.md` (§0.7.9)

### 6. One reader for the rules files (candidate 8)

- A setting written twice, a bad date or an unreadable file is refused with a message that names the cause.
- One short test checks all 13 configuration files for repeated settings.

- New: `app/intelligence/rules_file.py`, `tests/unit/test_rules_file.py`, `tests/unit/test_config_repeats.py`
- Changed: `app/intelligence/config.py`, `app/decisions/policy.py`, `app/fx/rates.py`, `app/pipeline/config.py`, `tests/unit/test_vs02_boundary.py`
- Plans: `CONTEXT/VS01_IMPLEMENTATION_PLAN.md` (§0.5.12), `CONTEXT/VS02_IMPLEMENTATION_PLAN.md` (§A7.3)

### 7. List failed requests in the panels (candidate 6, the fault only)

- "Show the API call" also lists a request that failed, with its status and request id.

- New: `frontend/tests/component/refused.test.tsx`
- Changed: `frontend/src/api/queries.ts`, `frontend/src/data/useInbox.ts`, `frontend/src/panels/AgentPanel.tsx`, `frontend/src/panels/BriefDetail.tsx`, `frontend/src/panels/PipelinePanel.tsx`, `frontend/src/panels/AccountPanel.tsx`
- Record: `CONTEXT/FRONTEND_SPECIFICATION.md` (§19)

### 8. One table for a new slice's imports (candidate 3, second part)

It comes after the steps that add files under `app/`, because it records which files exist.

- New: `tests/unit/slice_grants.py`, `tests/unit/test_slice_grants.py`
- Changed: `tests/unit/test_m1_boundary.py`, `test_m6_boundary.py`, `test_m7_boundary.py`, `test_m8_boundary.py`, `test_vs02_boundary.py`, `test_vs03_boundary.py` (all in `tests/unit/`)

### 9. Finish

- `README.md`: test counts (also updated after each step that adds tests), the new error code, the date rule and the sentence about "exactly three writes".
- `frontend/tests/fixtures/`: all 17 recorded files, recorded again once, and `frontend/src/api/generated/openapi.d.ts`.
- New: `CONTEXT/CLEANUP_PLAN.md`, this plan with its results.
- The full gate: every backend test, the three acceptance commands with their tests, and every frontend test, browser tests included.

If a step turns out to need a file that is not listed here, I stop and ask.

## What people will notice after a later deployment

- Clear refusals instead of server errors for the cases in steps 4 and 5.
- Failed requests listed in the older panels.
- Nothing else.

## Not in this milestone

- **Candidate 1, any number of functions:** VS-04's first milestone. VS-01's three hashes stayed the same with a third function running beside it.
- **Candidate 5, recording VS-04's decisions:** inside VS-04, in tables of its own, sharing VS-01's approval rules.
- **Candidate 4, hiring an agent:** a few tests just before the War Room screen. No single definition.
- **Candidate 6, shared pieces of the panels:** move them to files named after what they hold, just before that screen. No shared frame.

These questions belong to the VS-04 plan, and I will ask them there:

- Which position wins on DEAL-001.
- Whether a churn decision and a VS-04 decision on the same customer both stand.
- How the database protects VS-04's decisions from later edits.

## Results

One commit for each step, in this order: 1, 2, 7, 4, 6, 3, 5, 8, 9. Steps 4, 6 and 7 do not depend on the ones they overtook.

| Step | Commit | What it changed for a reader or a user |
|---|---|---|
| 1 | `46db433` | Two forms of import that several boundary tests could not see are refused |
| 2 | `053379f` | A setting VS-01's command cannot use ends in one line and exit status 2, and never shows the password |
| 3 | `7bb3261` | One page, `scripts/product_facts.toml`, holds every approved write, error code and migration |
| 4 | `4805a8e` | A blank name, a null character and a date before 1900 are `422 INVALID_REQUEST` wherever a request can state one |
| 5 | `7dee7e1` | An assessment run for 5, 6 or 7 May 2026 answers `409 CONFLICT_UNRESOLVED`, which names CUST-046 and DEAL-002 |
| 6 | `c086d96` | A setting written twice in a rules file is refused with its line number |
| 7 | `ac7d57f` | "Show the API call" lists a request that failed, in every panel |
| 8 | `caa15db` | A new slice states its imports once, in `tests/unit/slice_grants.py` |

### Proved by planting faults in throwaway copies

- **Step 3.** A migration nobody approved fails one test, whose message names the page. VS-01's and VS-02's commands still pass. An unapproved write is refused the same way, and VS-01's command refuses it too. So is an error code.
- **Step 8.** An invented slice of five files, with its one entry, meets one objection: the two lists in `test_g2_security_boundary.py` that name every script which may start a program or call the network. Those stay a separate approval on purpose. Without the entry, 52 tests fail. With one import left out of the entry, the table's own test fails.
- **Step 9.** The frontend's recorded answers were recorded again. Apart from ids, times and the API's description, no answer changed.

### Different from the plan

- **README in step 3.** The sentence about writes was changed with the step that made it untrue, not in step 9.
- **`tests/unit/test_m8_api_schemas.py` in step 5.** The plan names this file under step 3 only. Its exact list of answers gained `409`.
- **Four new cases in step 4 have a test of their own.** They were first added to VS-02's named test 24, whose number of cases VS-02's command checks. That command did not change.
- **Step 8 also covers the new reader of step 6,** so a later slice's rules file needs no second edit.
- **One check removed after step 6** (`ea11db1`). In `app/decisions/policy.py` it could no longer be reached, which the coverage run showed.

### Given up, or left as it was

- VS-01's and VS-02's commands, run on their own, no longer stop at a later migration that nobody approved. The test suite does.
- Where an approved migration says that it changes one of VS-01's five tables, VS-01's command no longer checks that table's shape.
- A wrongly tagged value (`!!bool maybe`) and nesting thousands of levels deep still end in a raw error in a rules file, as before.
- A decision whose `actor` is only spaces is still stored.

### The gate, 2026-12-25

Measured on Linux at `ed37fe3`.

| Check | Result |
|---|---|
| Whole backend suite | 11,531 passed, 0 failed, 0 skipped: 9,436 unit, 185 contract, 1,720 integration, 190 end-to-end. `app/` coverage 100% over 9,320 statements |
| `verify-vs01 --with-tests` | 11 passed, 0 failed, 0 skipped, 1 operator step |
| `verify-vs02 --with-tests` | 17 passed, 0 failed, 0 skipped |
| `verify-vs03 --with-tests` | 14 passed, 0 failed, 0 skipped |
| VS-01's three brief hashes, and the golden brief | Unchanged |
| ruff, mypy, secret scan | 69 and 9, both unchanged; 0 findings |
| Frontend types, lint, format | 0 errors, 0 warnings |
| Frontend unit, component and contract tests | 907 passed, 0 failed, after the edit below. `src/api/**` and `src/domain/**` are at 100% |
| Browser tests | 123 passed. The ten Linux reference pictures, made from the code before the clean-up, all match |
| First load | 209.9 KB of 250 KB; account panel 8.5 KB of 50 KB; office 253.9 KB of 900 KB |

- **One edit outside the plan's lists,** allowed by the owner on 2026-12-26. A test in `frontend/tests/unit/account.test.ts` stated a brief's id from the previous recording, so it failed after the new one. It now reads the id from the recorded briefs, and still fails when the wrong brief is chosen.
- **The network.** Two connector tests need an address that never answers. This machine's network refuses it at once, so a local stand-in swallowed the traffic to that one address during the three commands.
