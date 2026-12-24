/**
 * New hires (spec §9.13, D-F-4): an agent that joined after the office opened is welcomed once in
 * each browser. The ceremony changes no state, glow or bulb, and shows no figure.
 */

/** What an agent's `aiceohq.hired.<agent-id>` holds once its ceremony has begun (§11). */
export const HIRED = 'yes';

/** How long the ceremony lasts, in milliseconds (PROPOSED). */
export const CEREMONY_MS = 8000;

/** The first of `newHires` this browser has not met; null when it has met them all. */
export function nextHire(
  newHires: readonly string[],
  hasMet: (agentId: string) => boolean,
): string | null {
  return newHires.find((agentId) => !hasMet(agentId)) ?? null;
}
