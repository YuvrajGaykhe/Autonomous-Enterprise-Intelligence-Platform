/**
 * The "NEW HIRE!" ceremony (spec §9.13, D-F-4), once per agent per browser. The new agent waits at
 * its desk; when the office is clear it cheers there under a sign, and this banner names it and its
 * room. Several new agents are welcomed one after another, oldest first, and each waits its turn at
 * its desk.
 *
 * It begins only when the world has drawn and nothing else asks for the reader: no open panel, no
 * tour, no show. Any of them ends it at once, so it never covers a panel. Under reduced motion and
 * `?still=1` it is skipped, and stays unseen. There is no confetti: that marks a decision (§9.4).
 */

import { PartyPopper, X } from 'lucide-react';
import { useEffect, useMemo } from 'react';

import { COPY } from '@/copy';
import { CEREMONY_MS, HIRED } from '@/domain/hiring';
import { NEW_HIRES, ROOMS, type Agent } from '@/domain/roster';
import { hiredKey, readStored } from '@/lib/storage';
import { useDirector } from '@/state/director';
import { useHiring } from '@/state/hiring';
import { useTour } from '@/state/tour';
import { Button } from '@/ui/button';

import type { Newcomer } from './useOfficeModel';

/** Every agent this browser has not met; at most one of them is being welcomed. */
export function useNewHires({
  ready,
  panelOpen,
  skip,
}: {
  /** The world has drawn its first frame. */
  ready: boolean;
  panelOpen: boolean;
  /** Reduced motion or `still`. */
  skip: boolean;
}): Newcomer[] {
  const { agentId, playing, met, arrive, play, end } = useHiring();
  const touring = useTour((state) => state.open);
  const showing = useDirector((state) => state.show !== null);
  const clear = ready && !panelOpen && !touring && !showing && !skip;

  useEffect(() => arrive(), [arrive]);
  useEffect(() => {
    if (agentId !== null && !playing && clear) play();
  }, [agentId, playing, clear, play]);
  useEffect(() => {
    if (!playing) return undefined;
    if (!clear) {
      end();
      return undefined;
    }
    const timer = window.setTimeout(end, CEREMONY_MS);
    return () => window.clearTimeout(timer);
  }, [playing, clear, end]);
  // Leaving the office ends it too.
  useEffect(() => end, [end]);

  const waiting = useMemo(
    () =>
      NEW_HIRES.filter(
        (id) => id !== agentId && !met.includes(id) && readStored(hiredKey(id)) !== HIRED,
      ),
    [agentId, met],
  );
  if (agentId === null || skip) return [];
  return [
    { agentId, welcomed: playing && clear },
    ...waiting.map((id) => ({ agentId: id, welcomed: false })),
  ];
}

/** "the Pipeline Room", but "Account 360": a name that ends in a number takes no article. */
function inSentence(room: string): string {
  return /\d$/.test(room) ? room : `the ${room}`;
}

export function NewHireBanner({ agent }: { agent: Agent | null }) {
  const end = useHiring((state) => state.end);
  if (agent === null) return null;
  const room = ROOMS.find(({ id }) => id === agent.room)?.name ?? agent.room;
  return (
    <div
      role="status"
      aria-label="New hire"
      className="absolute top-3 left-1/2 z-30 flex max-w-xl -translate-x-1/2 items-center gap-2 rounded-full border-2 border-black bg-[#f2c230] py-1 pr-1 pl-3 text-black shadow-lg"
    >
      <PartyPopper aria-hidden="true" className="size-4 shrink-0" />
      <span className="font-pixel text-xs">
        {COPY.newHire} {agent.tag} joins {inSentence(room)}
      </span>
      <Button
        variant="ghost"
        size="sm"
        onClick={() => end()}
        aria-label="Close the welcome"
        className="h-7 rounded-full px-2 text-black hover:bg-black/10"
      >
        <X aria-hidden="true" />
      </Button>
    </div>
  );
}
