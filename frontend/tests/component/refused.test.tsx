/** "Show the API call" lists every request behind a panel (spec §8.3), a refused one too. */

import { screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http } from 'msw';
import { describe, expect, it } from 'vitest';

import { briefId, refuse } from '../support/api';
import { renderRoute } from '../support/render';
import { server } from '../support/server';

describe('a refused request is listed with the others', () => {
  it.each([
    ['a connector', '/classic/agents/csv_demo', '*/api/v1/sources/:source/health'],
    ['MEMORY, its health', '/classic/agents/memory', '*/api/v1/health'],
    ['MEMORY, its totals', '/classic/agents/memory', '*/api/v1/entities/deals'],
    ['LINKER_AGENT', '/classic/agents/linker', '*/api/v1/risk/briefs/:id'],
    ['SALES_AGENT', '/classic/agents/sales', '*/api/v1/risk/assessments/:id'],
    ['SIGNALS_AGENT', '/classic/agents/signals', '*/api/v1/risk/assessments'],
    ['CEO', '/classic/inbox', '*/api/v1/entities/customers'],
    ['a brief', `/classic/briefs/${briefId(0)}`, '*/api/v1/risk/briefs/:id/decisions'],
    ['PIPELINE_AGENT', '/classic/agents/pipeline', '*/api/v1/pipeline/view'],
  ])('%s', async (_name, address, route) => {
    server.use(http.get(route, () => refuse(422, 'INVALID_REQUEST', null, 'rid-behind')));
    renderRoute(address);
    await screen.findAllByRole('alert');
    await userEvent.click(screen.getByText('Show the API call'));
    const table = screen.getByRole('table', { name: 'Requests behind this panel' });
    const refused = await within(table).findAllByText('rid-behind');
    expect(refused[0]?.closest('tr')).toHaveTextContent('422');
  });

  it("a run's errors, opened inside the connector's own panel", async () => {
    server.use(
      http.get('*/api/v1/ingestion/runs/:id/errors', () =>
        refuse(422, 'INVALID_REQUEST', null, 'rid-behind'),
      ),
    );
    renderRoute('/classic/agents/csv_demo');
    const runs = await screen.findByRole('region', { name: 'Latest ingestion runs' });
    await userEvent.click(
      (await within(runs).findAllByRole('button', { name: 'Show errors' }))[0]!,
    );
    await within(runs).findByRole('alert');
    await userEvent.click(within(runs).getByText('Show the API call'));
    const table = within(runs).getByRole('table', { name: 'Requests behind this panel' });
    expect(within(table).getByText('rid-behind').closest('tr')).toHaveTextContent('422');
  });
});
