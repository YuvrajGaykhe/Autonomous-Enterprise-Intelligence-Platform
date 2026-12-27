/** Every agent on the roster has a panel, and works at its desk while its own request is in flight. */

import { screen, waitFor, within } from '@testing-library/react';
import { http } from 'msw';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { ASSESSMENT_CAST } from '@/data/shows';
import { FIXED_AGENTS } from '@/domain/roster';
import type { WorldProps } from '@/office/worldTypes';

import { hang, refuse } from '../support/api';
import { renderRoute } from '../support/render';
import { server } from '../support/server';

const stub = vi.hoisted(() => ({ props: null as WorldProps | null }));
vi.mock('@/lib/webgl', () => ({ canCreateWebGL: () => true }));
vi.mock('@/world/Office', () => ({
  default: (props: WorldProps) => {
    stub.props = props;
    return null;
  },
}));
beforeEach(() => {
  stub.props = null;
});

/** Every request but the list of sources stays in flight. */
function hangAll() {
  server.use(
    http.get('*/api/v1/*', ({ request }) =>
      new URL(request.url).pathname === '/api/v1/sources' ? undefined : hang(),
    ),
  );
}

describe('every agent on the roster', () => {
  it.each([...FIXED_AGENTS.map((agent) => agent.id), 'csv_demo'])('%s has a panel', async (id) => {
    hangAll();
    renderRoute(`/classic/agents/${id}`);
    expect(await screen.findByText('Show the API call')).toBeInTheDocument();
  });

  it.each(
    FIXED_AGENTS.map((agent) => agent.id).filter(
      (id) => !ASSESSMENT_CAST.includes(id) && id !== 'ceo',
    ),
  )('%s, which has no part in an assessment, works for its own request', async (id) => {
    hangAll();
    renderRoute(`/?as_of=2026-09-18&agent=${id}&customer=CUST-007`);
    await waitFor(() =>
      expect(stub.props?.agents.find(({ agent }) => agent.id === id)?.state).toBe('WORKING'),
    );
  });
});

/** The agents with a request of their own: no part in an assessment, and not the CEO. */
const ON_THEIR_OWN = FIXED_AGENTS.map((agent) => agent.id).filter(
  (id) => !ASSESSMENT_CAST.includes(id) && id !== 'ceo',
);
/** Of those, the ones whose request the office makes itself, whichever panel is open. */
const ASKED_BY_THE_OFFICE = ['pipeline'];

/** What each says while it works: which answer it reads, and no value. */
const CAPTIONS: Record<string, string> = {
  pipeline: 'READING PIPELINE…',
  account: 'READING ACCOUNT…',
  finance: 'READING SITUATIONS…',
};

const inState = (state: string) =>
  stub.props?.agents
    .filter((world) => ON_THEIR_OWN.includes(world.agent.id) && world.state === state)
    .map((world) => world.agent.id)
    .sort();

describe('an agent with a request of its own', () => {
  const expected = (id: string) => [...new Set([...ASKED_BY_THE_OFFICE, id])].sort();

  it.each(ON_THEIR_OWN)('%s: no other agent works for its panel’s request', async (id) => {
    hangAll();
    renderRoute(`/?as_of=2026-09-18&agent=${id}&customer=CUST-007`);
    await waitFor(() => expect(inState('WORKING')).toEqual(expected(id)));
    const works = stub.props?.agents.find((world) => world.agent.id === id);
    expect(CAPTIONS[id]).toBeDefined();
    expect(works?.cue?.caption).toBe(CAPTIONS[id]);
  });

  it.each(ON_THEIR_OWN)('%s shows that its own request failed, and no other does', async (id) => {
    server.use(
      http.get('*/api/v1/*', ({ request }) =>
        new URL(request.url).pathname === '/api/v1/sources'
          ? undefined
          : refuse(400, 'INVALID_REQUEST'),
      ),
    );
    renderRoute(`/?as_of=2026-09-18&agent=${id}&customer=CUST-007`);
    await waitFor(() => expect(inState('ERROR')).toEqual(expected(id)));
    // Its open panel says so too, with the API's code.
    const panel = await screen.findByRole('dialog');
    expect((await within(panel).findAllByRole('alert'))[0]).toHaveTextContent('INVALID_REQUEST');
  });
});
