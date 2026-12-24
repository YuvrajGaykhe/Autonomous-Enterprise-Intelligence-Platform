/**
 * Percentages (pipeline screen plan §8, D2; amends D-F-2 for the pipeline panel only).
 *
 * Two figures may be shown as a percentage: a share of the open pipeline, and the probability a
 * deal's source states. This is the one file that may write the sign, and a guard test keeps it
 * so. Risk is always a word. Both are formatted by string manipulation; nothing is parsed or
 * rounded.
 */

const PLAIN = /^(\d+)(?:\.(\d+))?$/;

function parts(value: string): { whole: string; fraction: string } {
  const match = PLAIN.exec(value);
  if (match === null) throw new Error(`not a plain decimal: ${JSON.stringify(value)}`);
  const [, whole = '', fraction = ''] = match;
  return { whole, fraction };
}

/** `0.2556` → `25.56%`: the point moves two places. A share of 1 is `100.00%`. */
export function formatShare(share: string): string {
  const { whole, fraction } = parts(share);
  const digits = fraction.padEnd(4, '0');
  const units = `${whole}${digits.slice(0, 2)}`.replace(/^0+(?=\d)/, '');
  return `${units}.${digits.slice(2)}%`;
}

/** `90` → `90%`: the source states a probability in hundredths already. */
export function formatProbability(probability: string): string {
  parts(probability);
  return `${probability}%`;
}

/** The style that makes a bar as long as its share of the track. */
export function shareWidth(share: string): { width: string } {
  return { width: formatShare(share) };
}
