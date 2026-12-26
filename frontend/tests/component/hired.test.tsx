/** Every agent on the roster has a panel, and works at its desk while its own request is in flight. */

import { screen, waitFor } from '@testing-library/react';
import { http } from 'msw';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { ASSESSMENT_CAST } from '@/data/shows';
import { FIXED_AGENTS } from '@/domain/roster';
import type { WorldProps } from '@/office/worldTypes';

import { hang } from '../support/api';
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
