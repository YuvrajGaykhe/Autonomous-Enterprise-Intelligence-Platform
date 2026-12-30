/**
 * The in-world labels (spec §9.3, D-F-4, AC-F-15): name tags with their bulb glyphs, bubbles and
 * room signs, the locked ones saying which slice opens them, and the layer that places them.
 * They are plain DOM, so they are checked here; the e2e tests see them over the real world.
 */

import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { OrthographicCamera } from 'three';
import { describe, expect, it, vi } from 'vitest';

import { COPY, fill } from '@/copy';
import { seatsFor } from '@/domain/floorPlan';
import { FIXED_AGENTS, ROOMS, connectorAgent } from '@/domain/roster';
import type { WorldAgent } from '@/office/worldTypes';
import { LabelLayer } from '@/world/LabelLayer';
import { labelAnchors, WorldLabels } from '@/world/Overlays';

const roster = [connectorAgent('csv_demo'), ...FIXED_AGENTS];
const agents: WorldAgent[] = roster.map((agent) => ({
  agent,
  state: agent.kind === 'ceo' ? 'WAITING' : agent.kind === 'connector' ? 'ERROR' : 'IDLE',
  bubble: agent.kind === 'ceo' ? 'waiting' : agent.kind === 'linker' ? 'loading' : null,
  detail: '',
}));

function renderLabels(shown: readonly WorldAgent[] = agents) {
  const layer = new LabelLayer();
  const onOpenAgent = vi.fn();
  const onOpenInbox = vi.fn();
  const view = render(
    <WorldLabels
      layer={layer}
      agents={shown}
      onOpenAgent={onOpenAgent}
      onOpenInbox={onOpenInbox}
    />,
  );
  return { ...view, layer, onOpenAgent, onOpenInbox };
}

describe('the labels (§9.3)', () => {
  it('signs every room, each locked room with the slice that opens it', () => {
    const { container } = renderLabels();

    for (const room of ROOMS) {
      const sign = container.querySelector(`[data-room="${room.id}"]`);
      expect(sign).toHaveTextContent(room.name);
      if (room.opensWith !== null) {
        expect(sign).toHaveTextContent(fill(COPY.lockedRoom, { n: room.opensWith }));
      }
    }
    expect(screen.getAllByText(/^Opens with/).map((line) => line.textContent)).toEqual([
      'Opens with VS-05',
    ]);
  });

  it.each([
    ['Pipeline Room', 'pipeline-room'],
    ['Account 360', 'account-360'],
    ['War Room', 'war-room'],
  ])('signs %s as an open room: its name only, and no lock', (name, id) => {
    const { container } = renderLabels();

    const sign = container.querySelector<HTMLElement>(`[data-room="${id}"]`)!;
    expect(sign.textContent).toBe(name);
    expect(within(sign).queryByText(/Opens with/)).toBeNull();
    expect(sign.querySelector('svg')).toBeNull();
    // The Copilot Desk keeps its own.
    expect(container.querySelectorAll('[data-room] svg')).toHaveLength(1);
  });

  it.each([
    ['pipeline-room', 'pipeline'],
    ['account-360', 'account'],
    ['war-room', 'finance'],
  ])(
    'opens the panel of the %s on a click on its sign, outside the tab order',
    async (id, agent) => {
      const { container, onOpenAgent } = renderLabels();

      const sign = container.querySelector<HTMLElement>(`button[data-room="${id}"]`)!;
      expect(sign).toHaveAttribute('tabindex', '-1');
      await userEvent.click(sign);
      expect(onOpenAgent).toHaveBeenCalledExactlyOnceWith(agent);
    },
  );

  it('leaves the sign of a room without a panel as plain text', () => {
    const { container } = renderLabels();

    expect(
      [...container.querySelectorAll('button[data-room]')].map((sign) =>
        sign.getAttribute('data-room'),
      ),
    ).toEqual(['pipeline-room', 'account-360', 'war-room']);
  });

  it.each([
    ["a room's sign", 'button[data-room="war-room"]', 'finance'],
    ['a name tag', '[data-agent-tag="csv_demo"]', 'csv_demo'],
  ])('opens nothing when a drag of the view starts on %s', async (_, selector, agent) => {
    const { container, onOpenAgent } = renderLabels();
    const label = container.querySelector<HTMLElement>(selector)!;

    // The label follows the view, so it is still under the pointer when the drag ends.
    await userEvent.pointer([
      { keys: '[MouseLeft>]', target: label, coords: { clientX: 100, clientY: 100 } },
      { target: label, coords: { clientX: 160, clientY: 80 } },
      { keys: '[/MouseLeft]', target: label, coords: { clientX: 160, clientY: 80 } },
    ]);
    expect(onOpenAgent).not.toHaveBeenCalled();

    // A hand that shakes a little still clicks.
    await userEvent.pointer([
      { keys: '[MouseLeft>]', target: label, coords: { clientX: 160, clientY: 80 } },
      { keys: '[/MouseLeft]', target: label, coords: { clientX: 163, clientY: 82 } },
    ]);
    expect(onOpenAgent).toHaveBeenCalledExactlyOnceWith(agent);
  });

  it('never takes the focus, which would show the hidden labels to a screen reader', async () => {
    const { container } = renderLabels();

    for (const selector of ['button[data-room="war-room"]', '[data-agent-tag="csv_demo"]']) {
      await userEvent.click(container.querySelector<HTMLElement>(selector)!);
      expect(container).not.toContainElement(document.activeElement as HTMLElement);
    }
  });

  it('tags every agent with its bulb glyph, and opens its panel or the inbox on a click', async () => {
    const { container, onOpenAgent, onOpenInbox } = renderLabels();

    const tag = container.querySelector('[data-agent-tag="csv_demo"]');
    expect(tag).toHaveTextContent('!CSV_DEMO_AGENT');
    await userEvent.click(tag as HTMLElement);
    expect(onOpenAgent).toHaveBeenCalledWith('csv_demo');
    await userEvent.click(container.querySelector('[data-agent-tag="ceo"]') as HTMLElement);
    expect(onOpenInbox).toHaveBeenCalledOnce();
  });

  it('shows "?" for a waiting agent, "…" while loading, and nothing otherwise', () => {
    const { container } = renderLabels();

    const bubble = (id: string) => container.querySelector(`[data-label="bubble:${id}"] span`);
    expect(bubble('ceo')).toHaveTextContent('?');
    expect(bubble('linker')).toHaveTextContent('…');
    expect(bubble('memory')).toHaveClass('hidden');
  });

  it('puts the "NEW HIRE!" sign over a welcomed agent, below a caption and above "…"', () => {
    const cue = {
      place: { kind: 'desk' },
      caption: null,
      carrying: false,
      cheer: true,
      arriveBy: null,
    } as const;
    const welcomed = agents.map((world): WorldAgent =>
      world.agent.id === 'pipeline'
        ? { ...world, bubble: 'loading', welcome: true, cue }
        : world.agent.id === 'memory'
          ? { ...world, state: 'WORKING', welcome: true, cue: { ...cue, caption: 'BUSY' } }
          : world,
    );
    const { container } = renderLabels(welcomed);

    const sign = container.querySelector('[data-label="bubble:pipeline"] span');
    expect(sign).toHaveTextContent(COPY.newHire);
    expect(sign).toHaveAttribute('data-bubble', 'welcome');
    expect(container.querySelector('[data-label="bubble:memory"] span')).toHaveTextContent('BUSY');
    expect(screen.getAllByText(COPY.newHire)).toHaveLength(1);
  });

  it('hides the labels from assistive technology: the staff directory is their twin', () => {
    const { container } = renderLabels();

    expect(container.firstElementChild).toHaveAttribute('aria-hidden', 'true');
    for (const tag of container.querySelectorAll('[data-agent-tag]')) {
      expect(tag).toHaveAttribute('tabindex', '-1');
    }
  });
});

describe('the label layer (§9.8)', () => {
  it('anchors a tag and a bubble per agent with a seat, and a sign per room', () => {
    const anchors = labelAnchors(agents, seatsFor(roster));
    expect(anchors.size).toBe(roster.length * 2 + ROOMS.length);
    expect(labelAnchors(agents, new Map()).size).toBe(ROOMS.length);
    const tag = anchors.get('tag:memory');
    const bubble = anchors.get('bubble:memory');
    expect(bubble?.[1]).toBeGreaterThan(tag?.[1] ?? Infinity);
  });

  it('moves each placed label to its anchor on screen, only when it moved', () => {
    const { container, layer } = renderLabels();
    const camera = new OrthographicCamera(-50, 50, 50, -50, 0.1, 100);
    camera.position.set(0, 0, 10);
    camera.lookAt(0, 0, 0);
    camera.updateMatrixWorld();
    layer.anchors.set('tag:memory', [0, 0, 0]);
    layer.anchors.set('tag:linker', [25, 25, 0]);

    layer.project(camera, 200, 100);

    const element = container.querySelector<HTMLElement>('[data-label="tag:memory"]');
    expect(element?.style.transform).toBe('translate3d(100px, 50px, 0)');
    expect(element?.style.visibility).toBe('visible');
    expect(container.querySelector<HTMLElement>('[data-label="tag:linker"]')?.style.transform).toBe(
      'translate3d(150px, 25px, 0)',
    );
    if (element) element.style.transform = 'none';
    layer.project(camera, 200, 100);
    expect(element?.style.transform).toBe('none');
    const unanchored = container.querySelector<HTMLElement>('[data-label="tag:support"]');
    expect(unanchored?.style.visibility).toBe('');
  });

  it('forgets an element once it is gone', () => {
    const { unmount, layer } = renderLabels();
    expect(layer.elements.size).toBeGreaterThan(0);
    unmount();
    expect(layer.elements.size).toBe(0);
    expect(layer.bind('x')).toBe(layer.bind('x'));
  });
});
