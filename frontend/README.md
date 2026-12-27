# AI CEO HQ — frontend

This is the web frontend of the AI CEO system: a pixel-art agent office plus the CEO's inbox of
briefs, with a plain **Classic view** of the same data. It reads and writes only through the
existing FastAPI routes under `/api/v1`, and it changes no backend code.

The authority for this track is `CONTEXT/FRONTEND_SPECIFICATION.md`. This file covers the commands.

> **Status: F6 (polish).** `/` is the 3D office: every room, the agents with name tags and bulbs,
> SIGNALS_AGENT's board showing real signals, the staff directory, and the panels as drawers over
> the world. Agents not at work stroll round the Break Area. A run, or the HUD's **Replay**, sends
> them to their desks to replay the recorded results under a banner. Classic view shows the same
> data as plain pages. A three-step tour greets a first visit, and a window narrower than 768
> pixels, such as a phone's, gets Classic view.
>
> **The pipeline screen (P1 and P2) is built** (`CONTEXT/PIPELINE_SCREEN_PLAN.md`). The Pipeline Room is
> open, its wall screen shows the open pipeline's totals, and PIPELINE_AGENT's panel shows the rest.
>
> **The account screen (VS-03 M4) is built** (`CONTEXT/VS03_IMPLEMENTATION_PLAN.md` §8). The Account 360
> room is open, and ACCOUNT_AGENT's panel shows everything recorded about one customer on one page.
>
> **The War Room (VS-04 M4) is built** (`CONTEXT/VS04_IMPLEMENTATION_PLAN.md` §8). Its room is open, and
> FINANCE_AGENT's panel shows the deals on which two or more functions want different things, and takes
> the CEO's decision on each.

## Prerequisites

- **Node 24 LTS.** `.nvmrc` pins it, so run `nvm use` in this folder.
- **The backend's virtualenv.** Run `make install` in the repository root. The tooling runs
  `.venv/bin/alembic`, `.venv/bin/python` and `.venv/bin/uvicorn` from there.
- **A reachable PostgreSQL,** configured as the backend configures it (`DATABASE_URL`, or
  `POSTGRES_*` in the environment or the repository `.env`). The Docker stack's PostgreSQL works.
- **Google Chrome,** for the end-to-end tests. Playwright drives the installed Chrome
  (`channel: 'chrome'`) and downloads no browser.

## Commands

Run the `make` targets from the repository root, and the `npm` scripts from this folder.

| Make target             | npm script                   | What it does                                                                                                 |
| ----------------------- | ---------------------------- | ------------------------------------------------------------------------------------------------------------ |
| `make frontend-install` | `npm ci`                     | Install the dependencies exactly as locked                                                                   |
| `make frontend-backend` | `npm run backend`            | Recreate `<database>_frontend` from clean and serve the working-tree API on `127.0.0.1:8010`                 |
| `make frontend-dev`     | `npm run dev`                | Vite on `127.0.0.1:5173`, proxying `/api` to `127.0.0.1:8010`                                                |
| `make frontend-test`    | `npm run check`              | `tsc`, ESLint, Prettier, then every Vitest layer with coverage                                               |
| `make frontend-build`   | `npm run build`              | Build for production, then the bundle report                                                                 |
| `make frontend-e2e`     | `npm run e2e`                | Build, then the Playwright tests over `<database>_frontend_e2e`                                              |
| —                       | `npm run perf`               | Build, then measure the office's frame time and draw calls for 30 s during a replay                          |
| —                       | `npm run smoke:hosted`       | The hosted smoke test against `AICEOHQ_HOSTED_URL`: `@clean` checks only read, `@write` records one approval |
| —                       | `npm run record-fixtures`    | Re-record `tests/fixtures/` from the real API                                                                |
| —                       | `npm run generate-api-types` | Regenerate `src/api/generated/openapi.d.ts` from the recorded `openapi.json`                                 |

For local development, run `make frontend-backend` in one terminal and `make frontend-dev` in
another. Then open http://127.0.0.1:5173.

## The office

| Address                                  | Shows                                                |
| ---------------------------------------- | ---------------------------------------------------- |
| `/`                                      | The office                                           |
| `/?agent=<agent-id>`                     | The office with that agent's panel open, as a drawer |
| `/?agent=account&customer=<customer-id>` | The office with that customer's account open         |
| `/?inbox=1`                              | The office with the CEO inbox open                   |
| `/brief/<brief-id>`                      | One brief, over the office                           |

The office also reads `pixel=0` (smooth toon instead of pixel art), `still=1` (render only when
something changes, with every agent kept at its first place, for screenshots) and `perf=1` (the
frame-time overlay, with idle agents strolling without a pause). The HUD's **Office |
Classic** switch opens the same page in the other view (a Classic brief page becomes that brief
over the office), and the browser remembers the choice, as it remembers **Pixel | Smooth**. An open
panel is modal: close it to reach the HUD. When WebGL cannot start, or its context is lost twice,
the app opens the Classic twin of the address with a notice.

The view controls turn the camera in 90° steps (**Q** and **E**), zoom through three stops (**+**
and **−**), move it (the arrow keys, or a drag) and reset it (**0**). The **staff directory** lists
every agent with its state in words, and is the keyboard path to every panel. The world is a lazy
chunk: Classic view never downloads it.

Agents work only during a real request or a bannered replay. **Run assessment** lights the stages
at their desks while the request is in flight, then replays its recorded results. **Replay** in the
HUD does the same for the shown snapshot, and nothing replays on its own. In a replay each stage
works at its desk and walks its result to the next stage's agents, the analysts meet at the debate
table over a conflict, and BRIEF_WRITER carries one sheet per inbox row to the CEO's tray.
Dismissing the banner ends the replay. A healthy connector's panel offers **Run ingestion**, which
replays that run the same way. A recorded decision stamps the CEO's tray, and the corkboard gains
its note.
**PIPELINE_AGENT** works in the Pipeline Room and takes no part in a replay. Its panel,
`/?agent=pipeline`, shows the pipeline at the date in the top bar. Every total comes from the API,
and the exchange rates are illustrative. The room's wall screen shows the same totals. The agent
works at its desk only while its own request is in flight, which is usually a moment.

**ACCOUNT_AGENT** works in the Account 360 room and takes no part in a replay either. Its panel,
`/?agent=account`, starts with a customer picker. It shows that customer at the date in the top bar:
risk, support, deals, projects, contract, people, documents, a timeline, and what the page cannot
say. A section with no record says so in words. The page also opens from a customer's name in the
CEO inbox and in the pipeline panel. The office itself never asks for an account, so the agent works
at its desk only while its open panel's request is in flight.

**FINANCE_AGENT** works in the War Room and takes no part in a replay either. Its panel,
`/?agent=finance`, lists the situations at the date in the top bar: each deal on which two or more
functions propose different next steps. Undecided ones come first, in the API's order. A situation
shows every position with its reason and citations, the rule that settles it or why none does, the
customer's churn brief beside it, and its decisions. The CEO approves or rejects there. For an
undecided situation, an approval needs one of the positions chosen first. A decision belongs to the
situation as it was shown: if the facts changed meanwhile, the API refuses it and the page shows the
situation again, with the note kept. A decision here changes neither the CEO's tray nor the
corkboard, which belong to the risk brief. The office itself never asks for the situations.

The Copilot Desk stays locked until its own slice.

A new agent is welcomed once in each browser. It waits at its desk, then cheers there for a few
seconds under a **NEW HIRE!** sign, with a banner that can be closed. Several new agents take turns,
the oldest first. The welcome waits for the tour, a show and any open panel, and ends at once when
one opens. It is skipped under reduced motion and `still=1`. The browser remembers it
(`aiceohq.hired.<agent-id>`).

**Sound** in the HUD is off until switched on. Under reduced motion nobody walks: agents are placed
where they belong at once.

## Hiring an agent

When a slice ships (VS-05 is next), its agent joins the office in the slice's own frontend phase.
PIPELINE_AGENT is the worked example for every step. FINANCE_AGENT is the latest one, and the one to
copy for a panel that is loaded when opened or that writes.

1. **Data.** Add the route's Zod schema (`src/api/schemas/`), its fetch function and its query
   (`src/api/queries.ts`). For a panel that is loaded when opened, only the key goes there, and the
   rest in a file that only the panel imports, such as `src/api/situations.ts`. Reload it after
   whatever changes its answer. Record its fixtures with `npm run record-fixtures`
   (`tools/record-fixtures.ts` lists what to ask for), and add its types to the contract tests.
2. **Roster.** In `src/domain/roster.ts`, add the agent's kind and its entry in `FIXED_AGENTS`, set
   its room's `opensWith` to `null`, and add its id to `NEW_HIRES`. Its role line goes in
   `src/copy.ts` and in the specification's Appendix A, and the guard test's count goes up by one.
3. **Room.** In `src/domain/floorPlan.ts`, split the room's locked wall line so that its door is
   `inner`, give the agent a seat, and replace the crates with furniture. Keep the room's sign clear
   of the furniture. Give the room a wooden floor in place of the locked rooms' grey, in
   `src/world/kit/building.ts`. A new kind of furniture needs its parts
   (`src/world/kit/furniture.ts`) and its footprint (`src/domain/walkGrid.ts`).
4. **Look.** Give it clothes and a prop no other agent has, in `src/world/kit/characters.ts`.
5. **Panel.** Build it in its own file, in all four states, and open it from `AgentPanel.tsx`. Take
   sections, facts, tables and limitations from `src/panels/parts.tsx`, and the date from
   `src/data/shownDate.ts`. It then works in both views. Every figure comes from the API, with its
   notices beside it. If the first load is near its budget, load the panel only when it is opened,
   as `AgentPanel.tsx` does for the account panel and the War Room. Name its file `…Panel.tsx`, and
   add it to `LAZY_PANELS` in `tools/bundle-report.ts`, which gives its chunk a budget. A panel that
   writes says in its own words what each refusal means, in `src/domain/outcomes.ts`.
6. **State.** In `src/office/useOfficeModel.ts`, say which request is behind the agent. It may be
   WORKING only while that request is in flight (`ownWork`) or in a bannered replay. A request that
   the panel makes itself is watched with `usePanelRequest`, so the office does not send it. If the
   agent has no part in an assessment, leave it out of `ASSESSMENT_CAST` in `src/data/shows.ts`.
7. **Screen,** if the room has one: a `Screen` with its own painter, and its text in
   `OfficeText.tsx`, because the canvas is hidden from screen readers.
8. **Welcome.** Nothing to build: step 2's `NEW_HIRES` entry plays the ceremony.
9. **Tests and records.** `tests/unit/hired.test.ts` and `tests/component/hired.test.tsx` walk the
   whole roster. The first notices a doorway with furniture in it, a seat without a desk, an open
   room without an agent, and a lazy panel without a budget. The second notices a missing panel, and
   an agent that works for another's request or does not show that its own failed. A new query key
   is listed in the first, with what makes it stale, and a new caption in the second. Update the
   tests that count agents and locked rooms, and the browser tests of the earlier welcomes. Add the
   panel's browser tests with axe, as a project of their own in `playwright.config.ts`, after those
   whose writes its page shows. A test that writes uses a date that no other test opens. Look at the
   office from all four sides, re-record the reference screenshots, and add the phase's record to the
   specification's §19, with a pointer to it at each sentence that it supersedes.

## The tour and small screens

The first visit to either view's home opens a three-step **tour**: the agents, Run assessment, and
the CEO inbox. Each step rings the part of the page it describes. Closing it, by any means, marks
it seen in this browser (`aiceohq.tour`), and the HUD's **Tour** opens it again. A reader who
arrives on a deep link is not interrupted.

The office needs a window at least 768 pixels wide. A narrower window, on any office address, gets
that address's Classic twin with a notice, and the HUD offers Classic only. Narrowing the window
while in the office leaves it the same way. Every Classic page fits a 375-pixel phone without
sideways scrolling.

The main empty states (an inbox with no assessment or no brief, an empty decision chain, MEMORY
with no records, a page or brief that is not there) and the office's loading screen carry small
pixel-art pictures. They are drawn in code as SVG rectangles, with no image file.

## Classic view

| Address                      | Shows                                                                                                                                                                             |
| ---------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `/classic`                   | The API's health, and the agents with their roles                                                                                                                                 |
| `/classic/inbox`             | The CEO inbox: one snapshot, one row per brief, executive-worthy first                                                                                                            |
| `/classic/briefs/<brief-id>` | Every section of one brief, the decision panel and the decision chain                                                                                                             |
| `/classic/agents/<agent-id>` | One agent's real output: a connector's source name, or `memory`, `linker`, `signals`, `sales`, `support`, `reconciler`, `brief-writer`, `pipeline`, `account`, `finance` or `ceo` |

Every page keeps `as_of` in its address (`as_of=2026-09-18` or `as_of=auto`). When a date has
more than one snapshot, `snapshot=<first 12 characters of the fingerprint>` chooses one. The page
`/classic/agents/account` also keeps its customer there (`customer=CUST-007`), so a link opens that
account and a change of view keeps it. Every panel has **Show the API call**, which lists the route,
status, duration and `X-Request-ID` of each request behind it.

In an inbox row, the customer's name opens the account, and the rest of the row opens the brief.

## Isolated databases

The development database is never used (spec R-F-1). Each run of the tooling recreates its own
database from clean:

1. drop and create `<configured database>_frontend` (development) or `_frontend_e2e`
   (end-to-end tests and fixture recording);
2. `alembic upgrade head`;
3. `scripts/ingest_demo.py`;
4. serve `app.main:app`;
5. assess at `2026-09-18`.

These guarantees hold:

- **Refusals.** Any other database name is refused. A busy port is refused, never shared. An
  unreachable PostgreSQL exits with status 2, with no fallback.
- **No leaks.** Nothing prints a connection URL or a credential. Nothing touches Docker.
- **No overlap.** The end-to-end tests and the fixture recorder share `_frontend_e2e`, so never run
  them at the same time.

## Tests

| Layer      | Where              | Gate                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| ---------- | ------------------ | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Unit       | `tests/unit/`      | `src/api/**` and `src/domain/**` at 100% of lines, branches, functions and statements                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| Component  | `tests/component/` | Every surface in all four states (loading, empty, error, success); MSW answers from the recorded fixtures only                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              |
| Contract   | `tests/contract/`  | Every fixture parses strictly. The briefs carry the specification's payload hashes and fingerprint. CUST-007's narrative equals `tests/golden/vs01_cust007_brief.txt` byte for byte. The pipeline view hashes to its own view hash, and each account to its own account hash. The situation at 2026-09-18 carries the hash that the backend's acceptance test pins. The generated types are current, and every Zod type is assignable to its OpenAPI type                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| Guards     | `tests/guards/`    | Covers no fake data, no score, percentages in one file only, notices, the Appendix A copy, and the secret-scanner naming rule                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| Tooling    | `tests/tools/`     | Covers the isolation guard, the settings precedence, and exit status 2 without PostgreSQL                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| End-to-end | `tests/e2e/`       | Runs against the real API over the isolated database. The office: its states, its board, panels opened from the directory, a tag and a click in the world, the brief overlay, the view switch, the WebGL fallback and a lost context. Classic: the inbox, a brief, approve, reject with supersede, both 409 families, unknown outcomes, Auto and an API that is down. Life: the Break Area, a run and its replay into the CEO's tray, approving from the office, Replay, reduced motion and Run ingestion. Polish: the tour's three steps over the office, a phone sent to Classic view without the world chunk, every Classic page at 375 pixels with no sideways scroll, and the 768-pixel edge. Pipeline: the panel in both views against the API's own answer, its notices, a phone, the wall screen, the working state, the new hire's welcome, and a date before and after its assessment. Account: every way into the page, five customers' pages against the API's own answer, both welcomes in turn, light and dark, a phone, an unknown customer, a lost connection, and a date before and after its assessment. War Room: every way into the page, four dates' pages against the API's own answer, the churn brief and its link, approving, rejecting and superseding, an undecided situation, another reader first, a situation that changed or is gone, a lost connection before and after the API, the working and failed states, the welcomes, light and dark, and a phone. Axe runs on every Classic page, every office panel and the tour. The office and polish run first, because Classic's scenario writes decisions. Life runs after it, then pipeline and account, because each assesses one more date. The War Room runs last: it records decisions on situations. Every page opens as a returning reader's, who has seen the tour and met every agent, unless a test says otherwise |
| Visual     | `tests/e2e/`       | Screenshots on the clean database: Classic pages within 1% of pixels (and the inbox on a phone), the office at `?still=1` within 5% plus a check that the canvas is not blank. After a Chrome update, review the difference, then re-record the baselines with `npx playwright test --update-snapshots`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     |
| Bundle     | `npm run build`    | Initial JavaScript (all Classic view loads, but for the account panel and the War Room) ≤ 250 KB gzip; the account panel and the War Room, each loaded when either view opens it, ≤ 50 KB gzip each, a chunk that the two share counted in both; the lazy world chunk ≤ 900 KB gzip; world assets ≤ 5 MB                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    |

## Rules worth knowing

- **Fixtures.** They come only from the real API, via `npm run record-fixtures`, and are never edited
  by hand. `PROVENANCE.json` records where they came from. Nothing under `src/` may import from
  `tests/` or `tools/`. Every recorded brief lives in `briefs.json` and every recorded account in
  `accounts.json`, the two fixture files the repository secret scanner's allow-list names.
  `situations.json` holds the situations at four dates, before anyone has decided on one.
  `decision-flow.json` and `situation-flow.json` are recorded after writes, so MSW serves them only
  to tests that ask for them.
- **Naming.** No name the frontend chooses may contain `password`, `secret`, `token`, `api_key` or
  their variants. The repository secret scanner reads every tracked file. Design variables are
  called **theme variables**. The only exemption is a key the backend itself defines, listed in
  `tests/guards/guards.test.ts`.
- **Retries.** A POST is never retried automatically. After an unknown outcome, the app re-reads
  before it offers a retry.
- **No score.** Risk is shown only as its band word, with no numbers. A percentage appears only for a
  share of pipeline and a deal's stated probability, and only `src/domain/share.ts` formats one.
