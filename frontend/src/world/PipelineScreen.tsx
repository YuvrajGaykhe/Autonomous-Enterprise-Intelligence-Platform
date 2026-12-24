/**
 * PIPELINE_AGENT's wall screen (pipeline screen plan §4): the shown date's open pipeline from
 * `GET /pipeline/view`, with the mark that its exchange rates are illustrative. A figure is drawn
 * whole: one too wide for the screen is drawn smaller, never cut.
 */

import { useCallback } from 'react';

import { FURNITURE } from '@/domain/floorPlan';
import type { PipelineScreenState } from '@/office/worldTypes';

import { paintWord, Screen, SCREEN_FONT, SCREEN_HEIGHT, SCREEN_WIDTH } from './Screen';

const WORDS: Readonly<Record<Exclude<PipelineScreenState['kind'], 'ready'>, string>> = {
  loading: '…',
  undated: 'NO DATE',
  error: 'NO SIGNAL',
};

const MARGIN = 22;
const VALUE_SIZE = 38;

function paintScreen(context: CanvasRenderingContext2D, state: PipelineScreenState): void {
  if (state.kind !== 'ready') {
    paintWord(context, WORDS[state.kind]);
    return;
  }
  const { screen } = state;
  const room = SCREEN_WIDTH - 2 * MARGIN;
  context.fillStyle = '#5de0f0';
  context.font = `28px ${SCREEN_FONT}`;
  context.fillText(screen.title, MARGIN, 32);
  // The two totals each take a label and a line of their own; the counts share one line each.
  let y = 68;
  screen.rows.forEach(({ label, value }, index) => {
    context.fillStyle = '#f5b041';
    context.font = `20px ${SCREEN_FONT}`;
    context.fillText(label, MARGIN, y);
    context.fillStyle = '#7dffa8';
    if (index < 2) {
      context.font = `${VALUE_SIZE}px ${SCREEN_FONT}`;
      const wide = context.measureText(value).width;
      if (wide > room) context.font = `${Math.floor((VALUE_SIZE * room) / wide)}px ${SCREEN_FONT}`;
      context.fillText(value, MARGIN, y + 32);
      y += 72;
    } else {
      context.fillText(value, MARGIN + 190, y);
      y += 28;
    }
  });
  context.fillStyle = '#facc15';
  context.font = `22px ${SCREEN_FONT}`;
  context.fillText(screen.footer, MARGIN, SCREEN_HEIGHT - 26);
}

export const PIPELINE_SCREEN_ITEM = FURNITURE.find((item) => item.kind === 'pipelineScreen');

export function PipelineScreen({
  state,
  yaw,
  pixel,
}: {
  state: PipelineScreenState;
  yaw: number;
  pixel: boolean;
}) {
  const paint = useCallback(
    (context: CanvasRenderingContext2D) => paintScreen(context, state),
    [state],
  );
  if (PIPELINE_SCREEN_ITEM === undefined) return null;
  return <Screen item={PIPELINE_SCREEN_ITEM} paint={paint} yaw={yaw} pixel={pixel} />;
}
