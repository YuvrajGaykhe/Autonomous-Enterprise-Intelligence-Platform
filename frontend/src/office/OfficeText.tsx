/**
 * What the canvas shows beyond the agents, in text (spec §10): SIGNALS_AGENT's board,
 * PIPELINE_AGENT's wall screen with its notices whole, and the CEO's corkboard. Screen readers read
 * it; it is visually hidden, since the canvas draws it.
 */

import { COPY, fill } from '@/copy';

import type { BoardState, CorkNote, PipelineScreenState } from './worldTypes';

const BOARD_WORDS: Readonly<Record<Exclude<BoardState['kind'], 'ready'>, string>> = {
  loading: 'The board is loading.',
  empty: 'The board is blank: no brief is selected at this date.',
  error: 'The board is blank: its assessment could not be read.',
};

const SCREEN_WORDS: Readonly<Record<Exclude<PipelineScreenState['kind'], 'ready'>, string>> = {
  loading: 'The screen is loading.',
  undated: 'The screen is blank: Auto has no date until an assessment runs.',
  error: 'The screen is blank: its pipeline could not be read.',
};

export function OfficeText({
  board,
  pipelineScreen,
  notes,
}: {
  board: BoardState;
  pipelineScreen: PipelineScreenState;
  notes: readonly CorkNote[];
}) {
  return (
    <div className="sr-only">
      <section aria-label="SIGNALS_AGENT's board">
        {board.kind === 'ready' ? (
          <>
            <p>{board.board.title}</p>
            <ul>
              {board.board.cells.map((cell) => (
                <li key={cell.id}>
                  {cell.id} {cell.key}: {cell.value}
                </li>
              ))}
            </ul>
            <p>{board.board.footer}</p>
          </>
        ) : (
          <p>{BOARD_WORDS[board.kind]}</p>
        )}
      </section>
      <section aria-label="PIPELINE_AGENT's wall screen">
        {pipelineScreen.kind === 'ready' ? (
          <>
            <p>{pipelineScreen.screen.title}</p>
            <ul>
              {pipelineScreen.screen.rows.map((row) => (
                <li key={row.label}>
                  {row.label}: {row.value}
                </li>
              ))}
            </ul>
            <p>{fill(COPY.pipelineRates, pipelineScreen.screen.rates)}</p>
            <p>{COPY.pipelineWeighted}</p>
          </>
        ) : (
          <p>{SCREEN_WORDS[pipelineScreen.kind]}</p>
        )}
      </section>
      <section aria-label="The CEO's corkboard">
        {notes.length === 0 ? (
          <p>No decision is pinned for the selected brief.</p>
        ) : (
          <ol>
            {notes.map((note) => (
              <li key={note.ordinal}>
                Decision {note.ordinal}: {note.decision}
              </li>
            ))}
          </ol>
        )}
      </section>
    </div>
  );
}
