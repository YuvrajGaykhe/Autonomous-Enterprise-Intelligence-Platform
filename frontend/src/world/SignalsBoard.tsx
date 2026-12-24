/**
 * SIGNALS_AGENT's board (spec §9.2): a screen in the Signals Desk drawing the selected customer's
 * real signals and band from `GET /risk/assessments/{id}`.
 */

import { useCallback } from 'react';

import type { RiskBand } from '@/api/schemas/briefPayloadV1';
import { FURNITURE } from '@/domain/floorPlan';
import { boardColumns } from '@/domain/monitor';
import type { BoardState } from '@/office/worldTypes';

import { paintWord, Screen, SCREEN_FONT, SCREEN_HEIGHT } from './Screen';

const BAND_HEX: Readonly<Record<RiskBand, string>> = {
  NONE: '#94a3b8',
  WATCH: '#facc15',
  ELEVATED: '#fb923c',
  CRITICAL: '#f87171',
};

const WORDS: Readonly<Record<Exclude<BoardState['kind'], 'ready'>, string>> = {
  loading: '…',
  empty: 'NO BRIEF',
  error: 'NO SIGNAL',
};

function paintBoard(context: CanvasRenderingContext2D, state: BoardState): void {
  if (state.kind !== 'ready') {
    paintWord(context, WORDS[state.kind]);
    return;
  }
  const { board } = state;
  context.fillStyle = '#5de0f0';
  context.font = `28px ${SCREEN_FONT}`;
  context.fillText(board.title, 22, 32);
  context.font = `22px ${SCREEN_FONT}`;
  boardColumns(board.cells).forEach((column, index) => {
    column.forEach((cell, row) => {
      const x = 22 + index * 250;
      const y = 72 + row * 29;
      context.fillStyle = '#f5b041';
      context.fillText(cell.id, x, y);
      context.fillStyle = '#7dffa8';
      context.fillText(cell.shown, x + 58, y);
    });
  });
  context.fillStyle = BAND_HEX[board.band];
  context.font = `26px ${SCREEN_FONT}`;
  context.fillText(board.footer, 22, SCREEN_HEIGHT - 28);
}

export const BOARD_ITEM = FURNITURE.find((item) => item.kind === 'signalsBoard');

export function SignalsBoard({
  board,
  yaw,
  pixel,
}: {
  board: BoardState;
  yaw: number;
  pixel: boolean;
}) {
  const paint = useCallback(
    (context: CanvasRenderingContext2D) => paintBoard(context, board),
    [board],
  );
  if (BOARD_ITEM === undefined) return null;
  return <Screen item={BOARD_ITEM} paint={paint} yaw={yaw} pixel={pixel} />;
}
