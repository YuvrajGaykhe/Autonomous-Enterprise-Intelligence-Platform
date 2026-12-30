/**
 * FINANCE_AGENT's panel, the War Room (VS-04 plan §2, §3, §8), from the recorded situations at
 * 2026-09-18 (settled by SIT-002), 2026-05-06 (one undecided, one settled by SIT-001), 2026-12-09
 * (settled by CONF-001) and 2026-01-15 (nobody disagrees), and the recorded decisions on them.
 *
 * Where the demo data cannot make the API say something, a copy of a recorded answer is changed in
 * the test that needs it.
 */

import { act, fireEvent, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { describe, expect, it, vi } from 'vitest';

import type {
  SituationDecision,
  SituationDecisionRequest,
  SituationsResponse,
} from '@/api/schemas/situations';
import { queryKeys } from '@/api/queries';
import { COPY } from '@/copy';
import { OUTCOME_MESSAGES, SITUATION_MESSAGES } from '@/domain/outcomes';
import { STORAGE_KEYS } from '@/lib/storage';
import { AUTO_UNRESOLVED } from '@/panels/parts';
import { useDirector } from '@/state/director';
import { useSession } from '@/state/session';

import { answer, briefId, drop, hang, refuse } from '../support/api';
import { recordedSituations, situationFlow, type RecordedExchange } from '../support/fixtures';
import { renderRoute } from '../support/render';
import { server } from '../support/server';

// jsdom has no WebGL; the drawer over the office is the same panel without its world.
vi.mock('@/lib/webgl', () => ({ canCreateWebGL: () => true }));
vi.mock('@/world/Office', () => ({ default: () => null }));

const SETTLED = '2026-09-18';
const UNDECIDED = '2026-05-06';
const NOBODY = '2026-01-15';
const ROUTE = '*/api/v1/situations';
const PAUSE = 'Pause the deal until the tickets are resolved';
const RENEW = 'Renew the contract before pursuing the deal';
const CLOSE = 'Close the deal faster';
const MERIDIAN = 'Meridian Textiles - Seat Expansion';
const KEYSTONE = 'Keystone Motors - Data Migration';
const OTHER_HASH = 'a'.repeat(64);

const at = (date: string) => recordedSituations<SituationsResponse>(date);

/** The one that must be there. */
function one<T>(item: T | undefined): T {
  if (item === undefined) throw new Error('nothing there');
  return item;
}

const posts = situationFlow().filter((item) => item.method === 'POST');
const recordedPost = (test: (sent: SituationDecisionRequest, item: RecordedExchange) => boolean) =>
  one(posts.find((item) => test(item.request_body as SituationDecisionRequest, item)));
/** Meridian's deal: approved first, then rejected. */
const approval = recordedPost((sent, item) => sent.as_of === SETTLED && item.status === 201);
const rejection = recordedPost((sent, item) => sent.decision === 'REJECTED' && item.status === 201);
/** Keystone's undecided deal: approved with a chosen position. */
const chosenApproval = recordedPost(
  (sent, item) => sent.as_of === UNDECIDED && item.status === 201,
);
const recordedRefusal = (reason: string) =>
  recordedPost((_, item) => {
    const { error } = item.body as {
      error?: { code: string; details: { reason?: string } | null };
    };
    return error !== undefined && (error.details?.reason === reason || error.code === reason);
  });
const decisionOf = (exchange: RecordedExchange) => exchange.body as SituationDecision;

type Answer = () => Response | Promise<Response>;
const says =
  (exchange: RecordedExchange): Answer =>
  () =>
    answer(exchange, 'rid-post');

interface Api {
  /** What GET answers now, by date. The test changes it as the database would. */
  lists: Record<string, SituationsResponse>;
  /** When set, GET answers with this instead. */
  broken: Answer | null;
  sent: SituationDecisionRequest[];
  reads: number;
}

/** Put a decision into the list the API serves, as recording it does. */
function record(api: Api, decision: SituationDecision) {
  for (const situation of Object.values(api.lists).flatMap((list) => list.situations)) {
    if (situation.payload_hash !== decision.payload_hash) continue;
    situation.decisions.push(decision);
    situation.decision_status = decision.decision;
  }
}

/** The recorded situations, and `answers` for each POST in turn. A 201 is then in the history. */
function serve(...answers: Answer[]): Api {
  const api: Api = {
    lists: Object.fromEntries([SETTLED, UNDECIDED, NOBODY].map((date) => [date, at(date)])),
    broken: null,
    sent: [],
    reads: 0,
  };
  server.use(
    http.get(ROUTE, ({ request }) => {
      api.reads += 1;
      if (api.broken !== null) return api.broken();
      const date = new URL(request.url).searchParams.get('as_of') ?? '';
      return HttpResponse.json(api.lists[date], { headers: { 'X-Request-ID': 'rid-get' } });
    }),
    http.post(`${ROUTE}/decisions`, async ({ request }) => {
      api.sent.push((await request.json()) as SituationDecisionRequest);
      const response = await one(answers[api.sent.length - 1])();
      if (response.status === 201) {
        record(api, (await response.clone().json()) as SituationDecision);
      }
      return response;
    }),
  );
  return api;
}

/** Serve one date's recorded answer with a change. */
function serveChanged(date: string, change: (response: SituationsResponse) => void): Api {
  const api = serve();
  change(one(api.lists[date]));
  return api;
}

/** An answer that waits until the test lets it go. */
function held(respond: Answer): { answer: Answer; release: () => void } {
  let release = () => {};
  const waiting = new Promise<void>((resolve) => {
    release = resolve;
  });
  return {
    answer: async () => {
      await waiting;
      return respond();
    },
    release: () => release(),
  };
}

/** A fact changed: the same deals under another hash, with no decision on them. */
function changeFacts(api: Api, date: string) {
  for (const situation of one(api.lists[date]).situations) {
    situation.payload_hash = OTHER_HASH;
    situation.decisions = [];
    situation.decision_status = 'PENDING';
  }
}

type View = ReturnType<typeof renderRoute>;

/** What the page does after an assessment, an ingestion or a decision elsewhere. */
const reload = ({ client }: View) =>
  act(async () => {
    await client.invalidateQueries({ queryKey: queryKeys.situationLists });
    // The page hears of the new answer one tick later.
    await new Promise((resolve) => setTimeout(resolve));
  });

const article = (name: string) => screen.getByRole('article', { name });
const findForm = (name: string) =>
  screen.findByRole('form', { name: `Record a decision on ${name}` });

async function open(date: string, name: string): Promise<View> {
  const view = renderRoute(`/classic/agents/finance?as_of=${date}`);
  await findForm(name);
  return view;
}

/** The parts of one deal's form. It is looked up each time, because a reload may replace it. */
function formOf(name: string) {
  const form = screen.getByRole('form', { name: `Record a decision on ${name}` });
  const inside = within(form);
  return {
    form,
    inside,
    choice: (label: string) => inside.getByRole('radio', { name: label }),
    note: () => inside.getByRole('textbox', { name: /^Note/ }),
    actor: () => inside.getByRole('textbox', { name: 'Your name' }),
    button: () => inside.getByRole('button', { name: /^Record(?: decision|ing…)$/ }),
  };
}

async function fill(name: string, choices: string[], note = 'my note', actor = 'Owner') {
  const form = formOf(name);
  for (const label of choices) await userEvent.click(form.choice(label));
  await userEvent.clear(form.note());
  if (note !== '') await userEvent.type(form.note(), note);
  await userEvent.clear(form.actor());
  await userEvent.type(form.actor(), actor);
}

const press = (name: string) => userEvent.click(formOf(name).button());
const pickDate = (date: string) =>
  fireEvent.change(screen.getByLabelText('as_of date'), { target: { value: date } });

const textsOf = (list: HTMLElement) =>
  [...list.children].map((item) => item.textContent.replace(/\s+/g, ' ').trim());
/** The headings from the agent's own on, each with its level. */
function headings() {
  const all = screen
    .getAllByRole('heading')
    .map((item) => [item.tagName, item.textContent.trim()] as const);
  return all.slice(all.findIndex(([level]) => level === 'H1'));
}

describe('what the room shows', () => {
  it('a settled situation: the recommendation, every position, the rule and its documents', async () => {
    await open(SETTLED, MERIDIAN);
    const room = within(article(MERIDIAN));

    expect(room.getByText(/recommends:/)).toHaveTextContent(`Rule SIT-002 recommends: ${PAUSE}.`);
    expect(
      room.getByRole('link', { name: 'Open the account of Meridian Textiles' }),
    ).toHaveAttribute('href', `/classic/agents/account?as_of=${SETTLED}&customer=CUST-007`);
    expect(room.getByRole('button', { name: 'DEAL-001' })).toBeInTheDocument();
    expect(room.getByRole('button', { name: 'CUST-007' })).toBeInTheDocument();
    expect(room.getByText('CRITICAL')).toBeInTheDocument();

    const { positions, outcome } = one(at(SETTLED).situations[0]).payload;
    const cards = [...room.getByRole('list', { name: 'Positions' }).children] as HTMLElement[];
    const expected = [
      ['Finance', 'Overruled', RENEW, null],
      ['Sales', 'Overruled', CLOSE, null],
      ['Support', 'Prevailed', PAUSE, 'All 10 citations'],
    ] as const;
    expect(cards).toHaveLength(expected.length);
    expected.forEach(([who, standing, wants, folded], index) => {
      const card = within(one(cards[index]));
      expect(cards[index]).toHaveTextContent(`${who}${standing}${wants}`);
      expect(cards[index]).toHaveTextContent(one(positions[index]).rationale);
      expect(card.getAllByRole('button', { hidden: true })).toHaveLength(
        one(positions[index]).evidence.length,
      );
      if (folded === null) expect(card.queryByRole('group')).toBeNull();
      else expect(card.getByRole('group')).toHaveTextContent(folded);
    });

    expect(room.getByText(one(outcome.rationale ?? undefined))).toBeInTheDocument();
    expect(textsOf(room.getByRole('list', { name: 'Conditions' }))).toEqual([
      'Risk band at least ELEVATED. Found: CRITICAL. Holds.',
      'High-priority tickets open past their target, at least 1. Found: 3. Holds.',
    ]);
    expect(room.getByRole('button', { name: 'documents DOC-003 body_text' })).toBeInTheDocument();
    expect(room.getByRole('button', { name: 'documents DOC-009 body_text' })).toBeInTheDocument();
    expect(room.queryByText(COPY.situationUndecided)).toBeNull();
  });

  it('an undecided situation: no recommendation, the reason, and the condition that fails', async () => {
    await open(UNDECIDED, KEYSTONE);
    const element = article(KEYSTONE);
    const room = within(element);

    expect(room.getByText(COPY.situationUndecided)).toBeInTheDocument();
    expect(
      room.getByText('CONF-001 needs the risk band to be at least ELEVATED, and it is WATCH.'),
    ).toBeInTheDocument();
    expect(element).not.toHaveTextContent(/recommends|recommendation|Prevailed|Overruled/);
    expect(room.getAllByText('Undecided')).toHaveLength(2);
    expect(room.getByRole('heading', { name: 'The rule that was tried' })).toBeInTheDocument();
    expect(textsOf(room.getByRole('list', { name: 'Conditions' }))).toEqual([
      'Risk band at least ELEVATED. Found: WATCH. Does not hold.',
      'High-priority tickets open past their target, at least 1. Found: 1. Holds.',
    ]);
  });

  it.each([SETTLED, UNDECIDED, '2026-12-09'])(
    "%s, as recorded: every situation in the API's order, under its own headings",
    async (date) => {
      const { situations, limitation_texts: limitations } = at(date);
      await open(date, one(situations[0]).payload.object_name);

      const articles = screen.getAllByRole('article');
      expect(articles).toHaveLength(situations.length);
      situations.forEach(({ payload }, index) => {
        expect(articles[index]).toHaveAccessibleName(payload.object_name);
        expect(articles[index]).toHaveTextContent(payload.outcome.rule ?? 'none');
        for (const position of payload.positions) {
          expect(articles[index]).toHaveTextContent(position.rationale);
        }
      });
      expect(headings()).toEqual([
        ['H1', 'War Room FINANCE_AGENT'],
        ...situations.flatMap(({ payload }) => [
          ['H2', payload.object_name],
          ['H3', 'What each function wants'],
          [
            'H3',
            payload.outcome.state === 'DECIDED'
              ? 'The rule that settles it'
              : 'The rule that was tried',
          ],
          ['H3', "The customer's churn brief"],
          ['H3', 'Decisions on this situation'],
          ['H3', 'Decide'],
        ]),
        ['H2', 'What was looked at'],
        ['H2', 'What this view cannot say'],
      ]);
      expect(textsOf(screen.getByRole('list', { name: 'Limitations' }))).toEqual(
        limitations.map((item) => item.text),
      );
    },
  );

  it("keeps the API's order, whatever it is", async () => {
    serveChanged(UNDECIDED, ({ situations }) => situations.reverse());
    await open(UNDECIDED, KEYSTONE);
    expect(screen.getAllByRole('article')[0]).toHaveAccessibleName(MERIDIAN);
  });

  it('a rule without a condition says so', async () => {
    await open(UNDECIDED, MERIDIAN);
    const room = within(article(MERIDIAN));
    expect(room.getByText(/recommends:/)).toHaveTextContent(`Rule SIT-001 recommends: ${RENEW}.`);
    expect(room.getByText('The rule states no condition.')).toBeInTheDocument();
  });

  it('nobody disagrees: says so, and what was looked at', async () => {
    renderRoute(`/classic/agents/finance?as_of=${NOBODY}`);
    expect(
      await screen.findByText(
        `No two functions want different things for the same deal at ${NOBODY}.`,
      ),
    ).toBeInTheDocument();
    expect(screen.getByRole('region', { name: 'What was looked at' })).toHaveTextContent(
      'Looked at 30 open deals. Finance has a position on 0. Sales has a position on 8. Support has a position on 0.',
    );
    expect(screen.queryByRole('article')).toBeNull();
    expect(screen.queryByRole('form')).toBeNull();
  });

  it('positions that no rule names together: says that, and states no condition', async () => {
    serveChanged(UNDECIDED, ({ situations }) => {
      const { outcome } = one(situations[0]).payload;
      outcome.rule = null;
      outcome.conditions = [];
      outcome.why = ['No rule covers these positions together.', 'And a second reason.'];
    });
    await open(UNDECIDED, KEYSTONE);
    const element = article(KEYSTONE);
    expect(element).toHaveTextContent('No rule names these positions together.');
    expect(element).toHaveTextContent('No rule covers these positions together.');
    expect(element).toHaveTextContent('And a second reason.');
    expect(element).not.toHaveTextContent('The rule states no condition.');
  });

  it('the technical details: the hash, the fingerprint, the rule files and each stance', async () => {
    const api = serveChanged(SETTLED, ({ situations }) => {
      one(situations[0]).payload.rules = { conflict_policy: 1, situation_rules: 2 };
    });
    await open(SETTLED, MERIDIAN);
    const { payload, payload_hash: hash } = one(one(api.lists[SETTLED]).situations[0]);
    const details = one(
      screen
        .getAllByRole('group')
        .find((group) => group.textContent.startsWith('Technical details')),
    );
    for (const words of [
      hash,
      payload.scope.layer1_fingerprint,
      'conflict_policy 1, situation_rules 2',
      ...payload.positions.map((item) => `${item.function} ${item.stance} ${item.proposed_action}`),
    ]) {
      expect(details).toHaveTextContent(words);
    }
  });

  it('a condition this page does not know is shown under its own name', async () => {
    serveChanged(SETTLED, ({ situations }) => {
      one(situations[0]).payload.outcome.conditions = [
        { name: 'days_since_contact', required: 30, found: 12, holds: true },
      ];
    });
    await open(SETTLED, MERIDIAN);
    expect(screen.getByRole('list', { name: 'Conditions' })).toHaveTextContent(
      'days_since_contact: 30. Found: 12. Holds.',
    );
  });

  it('an action this page does not know: an error, and no half-shown situation', async () => {
    serveChanged(SETTLED, ({ situations }) => {
      const [position] = one(situations[0]).payload.positions;
      Object.assign(one(position), { proposed_action: 'SELL_THE_COMPANY' });
    });
    renderRoute(`/classic/agents/finance?as_of=${SETTLED}`);
    expect(await screen.findByRole('alert')).toHaveTextContent('CONTRACT_ERROR');
    expect(screen.queryByRole('article')).toBeNull();
  });
});

describe('the churn brief beside it', () => {
  it('links to the brief in the view the reader is in, with its decision status', async () => {
    await open(SETTLED, MERIDIAN);
    const briefs = screen.getByRole('list', { name: 'Churn briefs' });
    expect(briefs).toHaveTextContent('PENDING');
    expect(within(briefs).getByRole('link', { name: 'Open the churn brief' })).toHaveAttribute(
      'href',
      `/classic/briefs/${briefId()}?as_of=${SETTLED}`,
    );
  });

  it('several briefs: each with its own status, link and hash', async () => {
    const second = {
      id: '00000000-0000-4000-8000-000000000001',
      payload_hash: OTHER_HASH,
      policy_version: 2,
      decision_status: 'REJECTED' as const,
    };
    serveChanged(SETTLED, ({ situations }) => one(situations[0]).churn.briefs.push(second));
    await open(SETTLED, MERIDIAN);
    const briefs = screen.getByRole('list', { name: 'Churn briefs' });
    expect(textsOf(briefs)).toEqual([
      expect.stringMatching(/^PENDINGOpen the churn briefpolicy 1, hash e93c29cf/),
      expect.stringMatching(/^REJECTEDOpen the churn briefpolicy 2, hash aaaaaaaa/),
    ]);
    expect(
      within(briefs)
        .getAllByRole('link')
        .map((link) => link.getAttribute('href')),
    ).toEqual([briefId(), second.id].map((id) => `/classic/briefs/${id}?as_of=${SETTLED}`));
  });

  it('no assessment at this date: says so, and that this is not "no risk"', async () => {
    await open(UNDECIDED, KEYSTONE);
    expect(within(article(KEYSTONE)).getByText(COPY.situationUnassessed)).toBeInTheDocument();
    expect(screen.queryByText(COPY.situationNoBrief)).toBeNull();
  });

  it('assessed without a brief: says that instead', async () => {
    serveChanged(SETTLED, ({ situations }) => {
      one(situations[0]).churn.briefs = [];
    });
    await open(SETTLED, MERIDIAN);
    expect(screen.getByText(COPY.situationNoBrief)).toBeInTheDocument();
    expect(screen.queryByText(COPY.situationUnassessed)).toBeNull();
  });
});

describe('the other states', () => {
  it('loads', async () => {
    server.use(http.get(ROUTE, hang));
    renderRoute(`/classic/agents/finance?as_of=${SETTLED}`);
    expect(await screen.findByText('Loading the situations…')).toBeInTheDocument();
  });

  it('a refused request: the error, its request behind the panel, and a retry', async () => {
    const api = serve();
    api.broken = () => refuse(422, 'INVALID_REQUEST', null, 'rid-behind');
    renderRoute(`/classic/agents/finance?as_of=${SETTLED}`);
    expect(await screen.findByRole('alert')).toHaveTextContent('INVALID_REQUEST');
    await userEvent.click(screen.getByText('Show the API call'));
    expect(screen.getByRole('table', { name: 'Requests behind this panel' })).toHaveTextContent(
      'rid-behind',
    );

    api.broken = null;
    await userEvent.click(screen.getByRole('button', { name: 'Retry' }));
    expect(await screen.findByRole('article', { name: MERIDIAN })).toBeInTheDocument();
  });

  it('Auto: asks for nothing until a run has resolved the date, then shows that date', async () => {
    const api = serve();
    renderRoute('/classic/agents/finance?as_of=auto');
    expect(await screen.findByText(AUTO_UNRESOLVED)).toBeInTheDocument();
    expect(api.reads).toBe(0);
    act(() =>
      useSession.getState().setLastRun({
        requested: { kind: 'auto' },
        asOf: UNDECIDED,
        status: 200,
        assessmentIds: [],
        briefCount: 0,
        createdCount: 0,
      }),
    );
    expect(await screen.findByRole('article', { name: KEYSTONE })).toBeInTheDocument();
  });
});

describe('deciding', () => {
  it('approves a recommendation: sends what is shown, once, and shows it in the history', async () => {
    const api = serve(says(approval));
    await open(SETTLED, MERIDIAN);
    const form = formOf(MERIDIAN);
    expect(form.form).toHaveTextContent(`To approve is to approve the recommendation: ${PAUSE}.`);
    expect(form.inside.getByText(COPY.decisionDisclaimer)).toBeInTheDocument();
    expect(article(MERIDIAN)).toHaveTextContent(SITUATION_MESSAGES.noDecisions);

    await fill(MERIDIAN, ['Approve'], '  Recorded by the fixture tool. ', ' Fixture Recorder ');
    await press(MERIDIAN);

    expect(await screen.findByText(/^Recorded:/)).toHaveTextContent(
      `Recorded: APPROVED by Fixture Recorder. Approved: ${PAUSE}.`,
    );
    expect(api.sent).toEqual([
      {
        ...(approval.request_body as SituationDecisionRequest),
        action: 'PAUSE_DEAL_PUSH_UNTIL_TICKETS_RESOLVED',
      },
    ]);
    const history = await screen.findByRole('list', { name: 'Decision chain, first to head' });
    expect(history).toHaveTextContent(`Approved: ${PAUSE}.Recorded by the fixture tool.`);
    // The deal's own status, not the churn brief's below it, which stays as it was.
    expect(article(MERIDIAN)).toHaveTextContent('DecisionAPPROVED');
    expect(screen.getByRole('list', { name: 'Churn briefs' })).toHaveTextContent('PENDING');
    // The form is ready for a later decision, and the focus has not been lost on the way.
    expect(formOf(MERIDIAN).note()).toHaveValue('');
    expect(formOf(MERIDIAN).choice('Approve')).not.toBeChecked();
    expect(formOf(MERIDIAN).button()).toHaveFocus();
    expect(window.localStorage.getItem(STORAGE_KEYS.actorName)).toBe('Fixture Recorder');
    // The stamp belongs to the risk brief.
    expect(useDirector.getState().stamp).toBeNull();
  });

  it('rejects: supersedes the latest decision and approves nothing', async () => {
    const api = serve(says(rejection));
    record(api, decisionOf(approval));
    await open(SETTLED, MERIDIAN);
    await fill(MERIDIAN, ['Reject'], 'Superseded by the fixture tool.', 'Fixture Recorder');
    await press(MERIDIAN);

    expect(await screen.findByText(/^Recorded:/)).toHaveTextContent(
      'Recorded: REJECTED by Fixture Recorder. Approved: nothing.',
    );
    expect(api.sent).toEqual([rejection.request_body]);
    await waitFor(() =>
      expect(
        screen.getByRole('list', { name: 'Decision chain, first to head' }).children,
      ).toHaveLength(2),
    );
    expect(screen.getByRole('link', { name: 'supersedes ①' })).toBeInTheDocument();
  });

  it('undecided: an approval needs a position first, and sends that one', async () => {
    const api = serve(says(chosenApproval));
    await open(UNDECIDED, KEYSTONE);
    const form = formOf(KEYSTONE);
    expect(form.inside.getAllByRole('radio').map((radio) => radio.getAttribute('value'))).toEqual([
      'ACCELERATE_DEAL_CLOSE',
      'PAUSE_DEAL_PUSH_UNTIL_TICKETS_RESOLVED',
      'APPROVED',
      'REJECTED',
    ]);

    await fill(KEYSTONE, ['Approve'], 'Recorded by the fixture tool.', 'Fixture Recorder');
    expect(form.inside.getByText('Choose the position to approve.')).toBeInTheDocument();
    await press(KEYSTONE);
    expect(api.sent).toEqual([]);

    await userEvent.click(form.choice(`Support: ${PAUSE}`));
    await press(KEYSTONE);
    expect(await screen.findByText(/^Recorded:/)).toHaveTextContent(`Approved: ${PAUSE}.`);
    expect(api.sent).toEqual([chosenApproval.request_body]);
  });

  it('undecided: a rejection closes the positions, and sends none', async () => {
    const api = serve(hang);
    await open(UNDECIDED, KEYSTONE);
    await fill(KEYSTONE, [`Sales: ${CLOSE}`, 'Reject'], '');
    const form = formOf(KEYSTONE);
    expect(form.choice(`Sales: ${CLOSE}`)).not.toBeChecked();
    expect(form.choice(`Sales: ${CLOSE}`)).toBeDisabled();

    await press(KEYSTONE);
    await waitFor(() => expect(api.sent).toHaveLength(1));
    expect(api.sent[0]).toMatchObject({ decision: 'REJECTED', action: null, note: null });
  });

  it('two forms on one page share no id, no radio group and nothing that was typed', async () => {
    await open(UNDECIDED, KEYSTONE);
    await fill(KEYSTONE, [`Support: ${PAUSE}`, 'Approve'], 'for Keystone only');
    const other = formOf(MERIDIAN);
    expect(other.note()).toHaveValue('');
    expect(other.actor()).toHaveValue('');
    expect(other.choice('Approve')).not.toBeChecked();

    await userEvent.click(other.choice('Reject'));
    expect(formOf(KEYSTONE).choice('Approve')).toBeChecked();
    expect(formOf(KEYSTONE).choice(`Support: ${PAUSE}`)).toBeChecked();

    const ids = [...document.querySelectorAll('[id]')].map((element) => element.id);
    expect(ids).toEqual([...new Set(ids)]);
    const groups = (name: string) =>
      formOf(name)
        .inside.getAllByRole('radio')
        .map((radio) => (radio as HTMLInputElement).name);
    const [keystone, meridian] = [new Set(groups(KEYSTONE)), new Set(groups(MERIDIAN))];
    expect([keystone.size, meridian.size]).toEqual([2, 1]);
    expect([...meridian].some((name) => keystone.has(name))).toBe(false);
  });

  it('the name this browser remembers is filled in, and can be changed', async () => {
    window.localStorage.setItem(STORAGE_KEYS.actorName, 'Remembered');
    const api = serve(hang);
    await open(SETTLED, MERIDIAN);
    expect(formOf(MERIDIAN).actor()).toHaveValue('Remembered');
    // Nobody has started this form, so it asks for nothing yet.
    expect(formOf(MERIDIAN).inside.queryByText('Choose Approve or Reject.')).toBeNull();
    await userEvent.clear(formOf(MERIDIAN).actor());
    expect(formOf(MERIDIAN).actor()).toHaveValue('');
    await userEvent.click(formOf(MERIDIAN).choice('Reject'));
    expect(formOf(MERIDIAN).inside.getByText('Enter your name.')).toBeInTheDocument();
    await press(MERIDIAN);
    expect(api.sent).toEqual([]);
  });

  it('a double click, and Enter in between, send one request', async () => {
    const api = serve(hang, hang, hang);
    const view = await open(SETTLED, MERIDIAN);
    await fill(MERIDIAN, ['Approve']);
    await userEvent.dblClick(formOf(MERIDIAN).button());
    fireEvent.submit(formOf(MERIDIAN).form);
    expect(formOf(MERIDIAN).button()).toHaveTextContent('Recording…');
    expect(formOf(MERIDIAN).button()).toHaveFocus();
    expect(formOf(MERIDIAN).note()).toBeDisabled();
    await waitFor(() => expect(api.sent).toHaveLength(1));
    await reload(view);
    expect(api.sent).toHaveLength(1);
  });

  it('a note that is too long is not sent, and is kept', async () => {
    const api = serve();
    await open(SETTLED, MERIDIAN);
    await fill(MERIDIAN, ['Approve'], '');
    const long = '😀'.repeat(2001);
    fireEvent.change(formOf(MERIDIAN).note(), { target: { value: long } });
    const { inside } = formOf(MERIDIAN);
    expect(inside.getByText('2001 of 2000 characters')).toBeInTheDocument();
    expect(inside.getByText('The note is longer than 2000 characters.')).toBeInTheDocument();
    await press(MERIDIAN);
    expect(api.sent).toEqual([]);
    expect(formOf(MERIDIAN).note()).toHaveValue(long);
  });
});

describe('the situation changes under the form', () => {
  it('a choice on other facts is cleared, the note is kept, and the page says so', async () => {
    const api = serve(hang);
    const view = await open(SETTLED, MERIDIAN);
    await fill(MERIDIAN, ['Approve'], 'keep me');
    changeFacts(api, SETTLED);
    await reload(view);

    expect(await screen.findByText(SITUATION_MESSAGES.choiceCleared)).toBeInTheDocument();
    const form = formOf(MERIDIAN);
    expect(form.choice('Approve')).not.toBeChecked();
    expect(form.note()).toHaveValue('keep me');
    await press(MERIDIAN);
    expect(api.sent).toEqual([]);

    await userEvent.click(form.choice('Approve'));
    expect(screen.queryByText(SITUATION_MESSAGES.choiceCleared)).toBeNull();
    await press(MERIDIAN);
    await waitFor(() => expect(api.sent).toHaveLength(1));
    expect(api.sent[0]).toMatchObject({ payload_hash: OTHER_HASH, note: 'keep me' });
  });

  it('a reload that changes nothing leaves the choice alone', async () => {
    const api = serve();
    const view = await open(SETTLED, MERIDIAN);
    await fill(MERIDIAN, ['Approve'], '');
    const reads = api.reads;
    await reload(view);
    expect(api.reads).toBeGreaterThan(reads);
    expect(formOf(MERIDIAN).choice('Approve')).toBeChecked();
    expect(screen.queryByText(SITUATION_MESSAGES.choiceCleared)).toBeNull();
  });

  it("somebody else's decision arrives after the choice: says so before anything is sent", async () => {
    const api = serve(says(rejection));
    const view = await open(SETTLED, MERIDIAN);
    await fill(MERIDIAN, ['Reject'], 'keep me');
    record(api, decisionOf(approval));
    await reload(view);

    const form = formOf(MERIDIAN);
    expect(form.inside.getByText(SITUATION_MESSAGES.staleHead)).toBeInTheDocument();
    expect(form.choice('Reject')).toBeChecked();
    expect(form.note()).toHaveValue('keep me');

    await press(MERIDIAN);
    await screen.findByText(/^Recorded: REJECTED/);
    expect(api.sent[0]).toMatchObject({ supersedes_id: decisionOf(approval).id });
    expect(screen.queryByText(SITUATION_MESSAGES.staleHead)).toBeNull();
  });

  it('a chosen position that nobody proposes any more is never sent', async () => {
    const api = serve();
    const view = await open(UNDECIDED, KEYSTONE);
    await fill(KEYSTONE, [`Support: ${PAUSE}`, 'Approve'], 'keep me');
    changeFacts(api, UNDECIDED);
    const { positions } = one(one(api.lists[UNDECIDED]).situations[0]).payload;
    one(positions[1]).proposed_action = 'RENEW_CONTRACT_BEFORE_DEAL';
    await reload(view);

    expect(await screen.findByText(SITUATION_MESSAGES.choiceCleared)).toBeInTheDocument();
    const form = formOf(KEYSTONE);
    for (const radio of form.inside.getAllByRole('radio')) expect(radio).not.toBeChecked();
    // Approving anew does not bring the old position back.
    await userEvent.click(form.choice('Approve'));
    expect(form.inside.getByText('Choose the position to approve.')).toBeInTheDocument();
    await press(KEYSTONE);
    expect(api.sent).toEqual([]);
  });

  it('while a request is in flight, and it is recorded: says that the situation moved on', async () => {
    const post = held(says(approval));
    const api = serve(post.answer);
    const view = await open(SETTLED, MERIDIAN);
    await fill(MERIDIAN, ['Approve']);
    await press(MERIDIAN);
    changeFacts(api, SETTLED);
    await reload(view);
    expect(article(MERIDIAN)).toHaveTextContent(OTHER_HASH);
    expect(screen.queryByText(SITUATION_MESSAGES.choiceCleared)).toBeNull();

    post.release();
    expect(await screen.findByText(/^Recorded: APPROVED/)).toBeInTheDocument();
    expect(screen.getByText(COPY.situationMovedOn)).toBeInTheDocument();
  });

  it('a touched situation that a reload takes away: says so, with the note', async () => {
    const api = serve();
    const view = await open(UNDECIDED, KEYSTONE);
    await fill(KEYSTONE, [], 'half a thought');
    one(api.lists[UNDECIDED]).situations.shift();
    await reload(view);

    const notice = await screen.findByRole('region', {
      name: `${KEYSTONE} (DEAL-002), ${UNDECIDED}`,
    });
    expect(notice).toHaveTextContent(SITUATION_MESSAGES.gone);
    expect(notice).toHaveTextContent('Your note: half a thought');
    expect(screen.getByRole('article')).toHaveAccessibleName(MERIDIAN);
    expect(formOf(MERIDIAN).note()).toHaveValue('');

    // A choice without a note is worth a word too.
    await fill(MERIDIAN, ['Approve'], '');
    one(api.lists[UNDECIDED]).situations = [];
    await reload(view);
    expect(
      screen.getByRole('region', { name: `${MERIDIAN} (DEAL-001), ${UNDECIDED}` }),
    ).toHaveTextContent(SITUATION_MESSAGES.gone);
  });

  it('gone while a request is in flight: does not say that nothing was written', async () => {
    const post = held(says(approval));
    const api = serve(post.answer);
    const view = await open(SETTLED, MERIDIAN);
    await fill(MERIDIAN, ['Approve']);
    await press(MERIDIAN);
    one(api.lists[SETTLED]).situations = [];
    await reload(view);
    const notice = screen.getByRole('region', { name: `${MERIDIAN} (DEAL-001), ${SETTLED}` });
    expect(notice).toHaveTextContent('Recording your decision…');
    expect(notice).not.toHaveTextContent('Nothing was written');

    post.release();
    await waitFor(() => expect(notice).toHaveTextContent('Recorded: APPROVED'));
    expect(notice).toHaveTextContent(COPY.situationMovedOn);
    expect(notice).not.toHaveTextContent('Nothing was written');
  });

  it('a failed reload shows no older answer, and the note returns with the situations', async () => {
    const api = serve();
    const view = await open(SETTLED, MERIDIAN);
    await fill(MERIDIAN, ['Approve'], 'keep me');
    api.broken = () => refuse(422, 'INVALID_REQUEST');
    await reload(view);
    expect(await screen.findByRole('alert')).toHaveTextContent('INVALID_REQUEST');
    expect(screen.queryByRole('article')).toBeNull();

    api.broken = null;
    await userEvent.click(screen.getByRole('button', { name: 'Retry' }));
    await findForm(MERIDIAN);
    expect(formOf(MERIDIAN).note()).toHaveValue('keep me');
  });
});

describe('another date in the top bar', () => {
  it('a half-filled form stays with its deal and date', async () => {
    serve();
    await open(SETTLED, MERIDIAN);
    await fill(MERIDIAN, ['Approve'], 'only for September');

    pickDate(UNDECIDED);
    await findForm(KEYSTONE);
    for (const name of [KEYSTONE, MERIDIAN]) {
      expect(formOf(name).note()).toHaveValue('');
      expect(formOf(name).choice('Approve')).not.toBeChecked();
    }
    expect(screen.queryByText(/only for September/)).toBeNull();

    pickDate(SETTLED);
    await waitFor(() => expect(formOf(MERIDIAN).note()).toHaveValue('only for September'));
    expect(formOf(MERIDIAN).choice('Approve')).toBeChecked();
  });

  it('a request in flight: its result follows, under its own deal and date', async () => {
    const post = held(says(approval));
    serve(post.answer);
    await open(SETTLED, MERIDIAN);
    await fill(MERIDIAN, ['Approve']);
    await press(MERIDIAN);
    screen.getByLabelText('as_of date').focus();
    pickDate(UNDECIDED);
    await findForm(KEYSTONE);
    expect(screen.getByLabelText('as_of date')).toHaveFocus();

    const notice = screen.getByRole('region', { name: `${MERIDIAN} (DEAL-001), ${SETTLED}` });
    expect(notice).toHaveTextContent('Recording your decision…');
    expect(formOf(MERIDIAN).button()).toHaveTextContent('Record decision');
    post.release();
    await waitFor(() =>
      expect(notice).toHaveTextContent('Recorded: APPROVED by Fixture Recorder.'),
    );
    expect(within(article(MERIDIAN)).queryByText(/^Recorded:/)).toBeNull();
    expect(notice).not.toHaveTextContent(COPY.situationMovedOn);

    // It has been read by the time the reader moves on.
    pickDate(NOBODY);
    await screen.findByText(/^No two functions/);
    expect(screen.queryByText(/^Recorded:/)).toBeNull();
  });
});

describe('refusals', () => {
  it.each(['SUPERSEDES_REQUIRED', 'PREDECESSOR_NOT_HEAD'])(
    '409 %s, two tabs: shows the other decision and keeps the form',
    async (reason) => {
      const api = serve(says(recordedRefusal(reason)), says(rejection));
      await open(SETTLED, MERIDIAN);
      await fill(MERIDIAN, ['Reject'], 'keep me');
      record(api, decisionOf(approval));
      await press(MERIDIAN);

      expect(await screen.findByText(SITUATION_MESSAGES.staleHead)).toBeInTheDocument();
      expect(
        await screen.findByRole('list', { name: 'Decision chain, first to head' }),
      ).toHaveTextContent('by Fixture Recorder');
      expect(formOf(MERIDIAN).note()).toHaveValue('keep me');
      expect(formOf(MERIDIAN).choice('Reject')).toBeChecked();

      await press(MERIDIAN);
      await screen.findByText(/^Recorded: REJECTED/);
      expect(api.sent.map((sent) => sent.supersedes_id)).toEqual([null, decisionOf(approval).id]);
    },
  );

  it('409 REQUEST_HASH_MISMATCH: reads again, keeps the note and clears the choice', async () => {
    const api = serve(says(recordedRefusal('REQUEST_HASH_MISMATCH')));
    await open(SETTLED, MERIDIAN);
    await fill(MERIDIAN, ['Approve'], 'keep me');
    changeFacts(api, SETTLED);
    await press(MERIDIAN);

    expect(await screen.findByText(SITUATION_MESSAGES.changed)).toBeInTheDocument();
    await waitFor(() => expect(article(MERIDIAN)).toHaveTextContent(OTHER_HASH));
    expect(screen.queryByText(SITUATION_MESSAGES.choiceCleared)).toBeNull();
    expect(formOf(MERIDIAN).choice('Approve')).not.toBeChecked();
    expect(formOf(MERIDIAN).note()).toHaveValue('keep me');
    expect(article(MERIDIAN)).not.toHaveTextContent(/this brief/i);
  });

  it('409 REQUEST_HASH_MISMATCH, then gone: does not ask to choose again', async () => {
    const api = serve(says(recordedRefusal('REQUEST_HASH_MISMATCH')));
    await open(SETTLED, MERIDIAN);
    await fill(MERIDIAN, ['Approve'], 'keep me');
    one(api.lists[SETTLED]).situations = [];
    await press(MERIDIAN);
    const notice = await screen.findByRole('region', {
      name: `${MERIDIAN} (DEAL-001), ${SETTLED}`,
    });
    expect(notice).toHaveTextContent(SITUATION_MESSAGES.gone);
    expect(notice).toHaveTextContent('Your note: keep me');
    expect(notice).not.toHaveTextContent('choose again');
  });

  it('409 STORED_PAYLOAD_MISMATCH: closes this form and no other, until the facts change', async () => {
    const api = serve(() =>
      refuse(409, 'PAYLOAD_HASH_CONFLICT', { reason: 'STORED_PAYLOAD_MISMATCH' }, 'rid-stored'),
    );
    const view = await open(UNDECIDED, KEYSTONE);
    await fill(KEYSTONE, ['Reject']);
    await press(KEYSTONE);

    const { form } = formOf(KEYSTONE);
    expect(await within(form).findByText(SITUATION_MESSAGES.payloadMismatch)).toBeInTheDocument();
    expect(form).toHaveTextContent('request rid-stored');
    expect(formOf(KEYSTONE).note()).toBeDisabled();
    await press(KEYSTONE);
    expect(api.sent).toHaveLength(1);
    expect(formOf(MERIDIAN).note()).toBeEnabled();

    changeFacts(api, UNDECIDED);
    await reload(view);
    await waitFor(() => expect(formOf(KEYSTONE).note()).toBeEnabled());
    expect(screen.queryByText(SITUATION_MESSAGES.payloadMismatch)).toBeNull();
  });

  it.each([
    ['422 CHOICE_REQUIRED', recordedRefusal('CHOICE_REQUIRED'), 1],
    // The history that the page sent it from was wrong, so it is read again.
    ['409 PREDECESSOR_NOT_ON_BRIEF', recordedRefusal('PREDECESSOR_NOT_ON_BRIEF'), 2],
  ])(
    '%s: a defect of this page; nothing was written; the request id',
    async (_, refusal, reads) => {
      const api = serve(says(refusal));
      await open(SETTLED, MERIDIAN);
      await fill(MERIDIAN, ['Approve']);
      await press(MERIDIAN);
      const { form, inside } = formOf(MERIDIAN);
      expect(await inside.findByText(OUTCOME_MESSAGES.defect)).toBeInTheDocument();
      expect(form).toHaveTextContent('request rid-post');
      expect(inside.queryByRole('button', { name: 'Retry' })).toBeNull();
      await waitFor(() => expect(api.reads).toBe(reads));
    },
  );

  it('422 with fields: names each', async () => {
    serve(() =>
      refuse(422, 'INVALID_REQUEST', [{ loc: ['body', 'actor'], message: 'too short', type: 'x' }]),
    );
    await open(SETTLED, MERIDIAN);
    await fill(MERIDIAN, ['Approve']);
    await press(MERIDIAN);
    expect(await screen.findByText(OUTCOME_MESSAGES.invalid)).toBeInTheDocument();
    expect(screen.getByText('body.actor: too short')).toBeInTheDocument();
  });

  it('404: the message outlives the situation, with the note, and takes the focus', async () => {
    const api = serve(says(recordedRefusal('SITUATION_NOT_FOUND')));
    await open(SETTLED, MERIDIAN);
    await fill(MERIDIAN, ['Approve'], 'keep me');
    one(api.lists[SETTLED]).situations = [];
    await press(MERIDIAN);

    const notice = await screen.findByRole('region', {
      name: `${MERIDIAN} (DEAL-001), ${SETTLED}`,
    });
    expect(screen.queryByRole('article')).toBeNull();
    expect(within(notice).getAllByText(SITUATION_MESSAGES.gone)).toHaveLength(1);
    expect(notice).toHaveTextContent('Your note: keep me');
    expect(notice).toHaveFocus();
    expect(screen.getByText(/^No two functions want/)).toBeInTheDocument();
  });

  it('500: nothing was written, and Retry sends the same again', async () => {
    const api = serve(() => refuse(500, 'INTERNAL_ERROR', null, 'rid-500'), says(approval));
    await open(SETTLED, MERIDIAN);
    await fill(MERIDIAN, ['Approve']);
    await press(MERIDIAN);
    expect(await screen.findByText(OUTCOME_MESSAGES.nothingWritten)).toBeInTheDocument();
    expect(formOf(MERIDIAN).form).toHaveTextContent('request rid-500');
    await userEvent.click(screen.getByRole('button', { name: 'Retry' }));
    await screen.findByText(/^Recorded: APPROVED/);
    expect(api.sent[1]).toEqual(api.sent[0]);
    expect(formOf(MERIDIAN).button()).toHaveFocus();
  });

  it('a recorded decision whose reload fails is still reported', async () => {
    const api = serve(says(approval));
    await open(SETTLED, MERIDIAN);
    await fill(MERIDIAN, ['Approve']);
    api.broken = () => refuse(422, 'INVALID_REQUEST');
    await press(MERIDIAN);
    const notice = await screen.findByRole('region', {
      name: `${MERIDIAN} (DEAL-001), ${SETTLED}`,
    });
    expect(notice).toHaveTextContent('Recorded: APPROVED');
    expect(notice).not.toHaveTextContent(COPY.situationMovedOn);
    expect(notice).not.toHaveTextContent(SITUATION_MESSAGES.gone);
  });
});

describe('an unknown outcome is read again first (R-F-7)', () => {
  /** Nothing arrives, but first the test's API does `meanwhile`. */
  async function lose(meanwhile: (api: Api) => void, ...later: Answer[]): Promise<Api> {
    const api = serve(
      () => {
        meanwhile(api);
        return drop();
      },
      ...later,
    );
    await open(SETTLED, MERIDIAN);
    await fill(MERIDIAN, ['Approve'], 'keep me');
    await press(MERIDIAN);
    return api;
  }
  /** The decision that `lose` sends, as the API records it. */
  const mine = { ...decisionOf(approval), actor: 'Owner', note: 'keep me' };
  const noRetry = () => expect(screen.queryByRole('button', { name: 'Retry' })).toBeNull();

  it('it landed: says so, offers no retry', async () => {
    const api = await lose((now) => record(now, mine));
    expect(await screen.findByText(SITUATION_MESSAGES.recorded)).toBeInTheDocument();
    expect(screen.getByText(/^Recorded: APPROVED by Owner/)).toBeInTheDocument();
    noRetry();
    expect(api.sent).toHaveLength(1);
    expect(formOf(MERIDIAN).note()).toHaveValue('');
    expect(
      await screen.findByRole('list', { name: 'Decision chain, first to head' }),
    ).toHaveTextContent('keep me');
  });

  it('it did not land: offers a retry, which sends once more', async () => {
    const api = await lose(() => {}, says(approval));
    expect(await screen.findByText(SITUATION_MESSAGES.notRecorded)).toBeInTheDocument();
    expect(api.sent).toHaveLength(1);
    await userEvent.click(screen.getByRole('button', { name: 'Retry' }));
    await screen.findByText(/^Recorded: APPROVED/);
    expect(api.sent).toHaveLength(2);
  });

  it('it lands after the check: the next history shows it, and it is not sent again', async () => {
    const api = serve(drop);
    const view = await open(SETTLED, MERIDIAN);
    await fill(MERIDIAN, ['Approve'], 'keep me');
    await press(MERIDIAN);
    await screen.findByText(SITUATION_MESSAGES.notRecorded);
    record(api, mine);
    await reload(view);

    expect(screen.getByText(/^Recorded: APPROVED by Owner/)).toBeInTheDocument();
    expect(screen.queryByText(SITUATION_MESSAGES.notRecorded)).toBeNull();
    noRetry();
    expect(formOf(MERIDIAN).note()).toHaveValue('');
    await press(MERIDIAN);
    expect(api.sent).toHaveLength(1);

    // The page has seen it, so it stays recorded when the facts change afterwards.
    changeFacts(api, SETTLED);
    await reload(view);
    expect(screen.getByText(COPY.situationMovedOn)).toBeInTheDocument();
    expect(screen.queryByText(SITUATION_MESSAGES.notRecorded)).toBeNull();
    // This history is the new situation's, which does not include it.
    expect(screen.queryByText(SITUATION_MESSAGES.recorded)).toBeNull();
  });

  it('it lands before the retry: the refusal of the retry is not "somebody else"', async () => {
    const api = serve(drop, () => {
      record(api, mine);
      return says(recordedRefusal('SUPERSEDES_REQUIRED'))();
    });
    await open(SETTLED, MERIDIAN);
    await fill(MERIDIAN, ['Approve'], 'keep me');
    await press(MERIDIAN);
    await userEvent.click(await screen.findByRole('button', { name: 'Retry' }));
    expect(await screen.findByText(/^Recorded: APPROVED by Owner/)).toBeInTheDocument();
    expect(screen.queryByText(SITUATION_MESSAGES.staleHead)).toBeNull();
  });

  it('it lands after the check, and the note was changed since: the new note is kept', async () => {
    const api = serve(drop);
    const view = await open(SETTLED, MERIDIAN);
    await fill(MERIDIAN, ['Approve'], 'keep me');
    await press(MERIDIAN);
    await screen.findByText(SITUATION_MESSAGES.notRecorded);
    await userEvent.type(formOf(MERIDIAN).note(), ' and this');
    record(api, mine);
    await reload(view);
    expect(screen.getByText(/^Recorded: APPROVED by Owner/)).toBeInTheDocument();
    expect(formOf(MERIDIAN).note()).toHaveValue('keep me and this');
    expect(formOf(MERIDIAN).choice('Approve')).not.toBeChecked();
  });

  it('it did not land, and then the situation is gone: does not say "send it again"', async () => {
    const api = serve(drop);
    const view = await open(SETTLED, MERIDIAN);
    await fill(MERIDIAN, ['Approve'], 'keep me');
    await press(MERIDIAN);
    await screen.findByText(SITUATION_MESSAGES.notRecorded);
    one(api.lists[SETTLED]).situations = [];
    await reload(view);
    const notice = screen.getByRole('region', { name: `${MERIDIAN} (DEAL-001), ${SETTLED}` });
    expect(notice).toHaveTextContent(SITUATION_MESSAGES.gone);
    expect(notice).toHaveTextContent('Your note: keep me');
    expect(notice).not.toHaveTextContent(SITUATION_MESSAGES.notRecorded);
  });

  it('somebody else was first: shows their decision and keeps the form', async () => {
    const api = serve(() => {
      record(api, decisionOf(approval));
      return drop();
    });
    const view = await open(SETTLED, MERIDIAN);
    await fill(MERIDIAN, ['Approve'], 'keep me');
    await press(MERIDIAN);
    expect(await screen.findByText(SITUATION_MESSAGES.staleHead)).toBeInTheDocument();
    noRetry();
    expect(formOf(MERIDIAN).note()).toHaveValue('keep me');
    expect(formOf(MERIDIAN).choice('Approve')).toBeChecked();
    expect(
      await screen.findByRole('list', { name: 'Decision chain, first to head' }),
    ).toHaveTextContent('by Fixture Recorder');
    expect(formOf(MERIDIAN).form).toHaveTextContent('Your decision and note are kept');

    changeFacts(api, SETTLED);
    await reload(view);
    expect(formOf(MERIDIAN).form).toHaveTextContent(SITUATION_MESSAGES.choiceCleared);
    expect(formOf(MERIDIAN).form).not.toHaveTextContent('Your decision and note are kept');
  });

  it('the situation has another hash: the page cannot tell, and offers no retry', async () => {
    const api = await lose((now) => changeFacts(now, SETTLED));
    expect(await screen.findByText(SITUATION_MESSAGES.cannotTell)).toBeInTheDocument();
    expect(await screen.findByText(SITUATION_MESSAGES.choiceCleared)).toBeInTheDocument();
    noRetry();
    await press(MERIDIAN);
    expect(api.sent).toHaveLength(1);
  });

  it('the situation is gone: the page cannot tell, and does not say that nothing was written', async () => {
    await lose((now) => {
      one(now.lists[SETTLED]).situations = [];
    });
    const notice = await screen.findByRole('region', {
      name: `${MERIDIAN} (DEAL-001), ${SETTLED}`,
    });
    expect(notice).toHaveTextContent(SITUATION_MESSAGES.cannotTell);
    expect(notice).not.toHaveTextContent('Nothing was written');
  });

  it('the check fails too: nothing can be sent until another check answers', async () => {
    const api = await lose((now) => {
      now.broken = () => refuse(422, 'INVALID_REQUEST', null, 'rid-check');
    });
    expect(await screen.findByText(SITUATION_MESSAGES.checkFailed)).toBeInTheDocument();
    expect(formOf(MERIDIAN).form).toHaveTextContent('rid-check');
    noRetry();
    await press(MERIDIAN);
    expect(api.sent).toHaveLength(1);

    api.broken = null;
    record(api, mine);
    await userEvent.click(screen.getByRole('button', { name: 'Check again' }));
    expect(await screen.findByText(SITUATION_MESSAGES.recorded)).toBeInTheDocument();
    expect(formOf(MERIDIAN).button()).toHaveFocus();
  });

  it('the check fails and the reader moves on: another check is offered there, and reports', async () => {
    const api = await lose((now) => {
      now.broken = () => refuse(422, 'INVALID_REQUEST');
    });
    await screen.findByText(SITUATION_MESSAGES.checkFailed);
    api.broken = null;
    pickDate(NOBODY);
    await screen.findByText(/^No two functions want/);
    const notice = screen.getByRole('region', { name: `${MERIDIAN} (DEAL-001), ${SETTLED}` });
    await userEvent.click(within(notice).getByRole('button', { name: 'Check again' }));
    await waitFor(() => expect(notice).toHaveTextContent(SITUATION_MESSAGES.notRecorded));
    expect(notice).toHaveFocus();
    expect(notice).toHaveTextContent('Your note: keep me');
    expect(notice).not.toHaveTextContent(SITUATION_MESSAGES.gone);
    noRetry();
  });

  it('an answer that cannot be read is an unknown outcome too', async () => {
    const api = serve(() => {
      record(api, mine);
      return HttpResponse.json({ nope: true }, { status: 200 });
    });
    const recheck = held(() => HttpResponse.json(api.lists[SETTLED]));
    await open(SETTLED, MERIDIAN);
    await fill(MERIDIAN, ['Approve'], 'keep me');
    api.broken = recheck.answer;
    await press(MERIDIAN);
    expect(await screen.findByText(SITUATION_MESSAGES.unreadable)).toBeInTheDocument();
    expect(screen.getByText(COPY.unknownOutcome)).toBeInTheDocument();
    recheck.release();
    expect(await screen.findByText(SITUATION_MESSAGES.recorded)).toBeInTheDocument();
  });
});

describe('over the office', () => {
  it('the same panel, with links that stay in the office', async () => {
    renderRoute(`/?as_of=${SETTLED}&agent=finance`);
    await findForm(MERIDIAN);
    expect(screen.getByRole('link', { name: 'Open the churn brief' })).toHaveAttribute(
      'href',
      `/brief/${briefId()}?as_of=${SETTLED}`,
    );
  });
});
