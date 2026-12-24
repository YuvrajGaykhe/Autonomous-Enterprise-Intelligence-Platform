/**
 * What the office's two data screens show: SIGNALS_AGENT's board and PIPELINE_AGENT's wall screen.
 *
 * SIGNALS_AGENT's board (spec §9.2: "its monitor shows the real signal values").
 *
 * The board shows the selected customer's assessment: its signals S1–S15 as the brief lists them,
 * and its band as the word. A value too long for the board is clipped with "…" on the board only;
 * the office's text mirror and the agent's panel always show it whole.
 */

import type { RiskBand } from '@/api/schemas/briefPayloadV1';
import type { PipelineView } from '@/api/schemas/pipeline';

import type { SignalRow } from './briefView';
import { formatMoneyPadded } from './money';

/** The characters a value may take on the board. */
export const BOARD_VALUE_WIDTH = 11;

export interface BoardCell {
  id: string;
  key: string;
  /** The whole value. */
  value: string;
  /** The value as the board draws it. */
  shown: string;
}

export interface Board {
  title: string;
  cells: BoardCell[];
  band: RiskBand;
  footer: string;
}

/** `text`, or its first `width - 1` code points and "…" when it is longer. */
export function clip(text: string, width: number): string {
  const points = Array.from(text);
  return points.length <= width ? text : `${points.slice(0, width - 1).join('')}…`;
}

export function signalsBoard(
  customerId: string | null,
  band: RiskBand,
  rows: readonly SignalRow[],
): Board {
  return {
    title: customerId === null ? 'SIGNALS' : `SIGNALS ${customerId}`,
    cells: rows.map((row) => ({
      id: row.id,
      key: row.key,
      value: row.value,
      shown: clip(row.value, BOARD_VALUE_WIDTH),
    })),
    band,
    footer: `BAND ${band}`,
  };
}

/** The board's cells in two columns, the first column taking the extra cell. */
export function boardColumns(cells: readonly BoardCell[]): [BoardCell[], BoardCell[]] {
  const half = Math.ceil(cells.length / 2);
  return [cells.slice(0, half), cells.slice(half)];
}

export interface PipelineScreen {
  title: string;
  /** Each figure under its label, whole: the API's totals in its base currency, and its counts. */
  rows: { label: string; value: string }[];
  /** What the rate notice names; the text mirror shows the whole notice. */
  rates: { currency: string; date: string };
  /** The rate notice's short form, always on the screen beside the totals. */
  footer: string;
}

/**
 * PIPELINE_AGENT's wall screen (pipeline screen plan §4): the view's own totals, never added up
 * here. Open deals left out of the totals get their row, as in the panel. It names no risk band.
 */
export function pipelineScreen(view: PipelineView): PipelineScreen {
  const { currency, unweighted, weighted } = view.open_pipeline.base;
  const counts = view.deal_counts;
  return {
    title: `PIPELINE ${view.scope.as_of}`,
    rows: [
      { label: 'UNWEIGHTED', value: formatMoneyPadded({ amount: unweighted, currency }) },
      { label: 'WEIGHTED', value: formatMoneyPadded({ amount: weighted, currency }) },
      { label: 'OPEN DEALS', value: `${counts.open} of ${counts.total}` },
      ...(counts.open_unvalued > 0
        ? [{ label: 'WITH NO VALUE', value: String(counts.open_unvalued) }]
        : []),
    ],
    rates: { currency: view.fx.base_currency, date: view.fx.rate_as_of_date },
    footer: 'ILLUSTRATIVE RATES',
  };
}
