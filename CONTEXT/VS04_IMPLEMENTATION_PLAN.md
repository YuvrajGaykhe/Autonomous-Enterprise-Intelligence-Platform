# VS-04 — Cross-Functional CEO Decision — plan

**Version:** v1, 2026-12-26
**Status:** PROPOSED. Nothing is built. §10 holds the questions for the owner.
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
cited. Finance's date is the most useful of the three: it tells the CEO how long a pause can last.

Moving the date shows every kind of case. This was measured on the demo data, for every day from 2026-01-01 to
2027-03-31:

| Dates | What the room shows |
|---|---|
| Until 2026-03-08 | Nothing: no two functions disagree |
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
| **D2** | Which wins when only Sales and Finance disagree? | **Finance's: renew first.** Until 8 December the customer can end the contract that the extra seats would be added to |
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

# Appendix A — the contract, to be fixed at M1 and M2

```python
def situations_at(session, *, as_of: date, source_system: str) -> SituationsView
def decide(session, *, as_of, source_system, object_ref, payload_hash, actor,
           decision, action, note, supersedes_id, decided_at) -> SituationDecision

def settle(positions, rulebook, *, band, open_sla_breach_high_count) -> tuple[Outcome, ...]

DecisionBook(kind, find, decisions, insert)            # in app/decisions/approval.py
append_decision(session, book, *, brief_id, payload_hash, …) -> DecisionRecord
history_of(session, book, brief_id) -> tuple[DecisionRecord, …]
```

**What a caller must know.** The caller owns the session and its transaction. `situations_at` writes nothing. The order
is undecided first, then by risk band, then by deal id; no amount is ever part of it. `decide` reads no clock.

**One situation's payload,** which the hash covers: `situation_version`, `scope` (source system, date, data fingerprint),
`rules` (both rule files' versions, by name), `customer`, `object_ref`, `positions` in VS-01's form, and `outcome`:

- decided: `state`, `rule`, `recommended_action`, `rationale`, `evidence`
- undecided: `state`, and `why`: each condition that does not hold with the value found, or that no rule names these actions

**Beside it, and outside the hash:** the decisions, the churn brief's id and status, the limitation texts, and what was
looked at.

| `decide` answers | When |
|---|---|
| `201` | Recorded, with `approved_action`, or null for a rejection |
| `404 SITUATION_NOT_FOUND` | No two functions disagree on that deal at that date |
| `409 PAYLOAD_HASH_CONFLICT` | The situation is no longer the one that was shown |
| `409 DECISION_CONFLICT` | The decision does not follow the latest one, or somebody else was first |
| `422 INVALID_REQUEST` | An action that nobody proposed, none for an undecided situation, or one with a rejection |
