/** Percentages for the pipeline panel (pipeline screen plan §8, D2): string manipulation only. */

import { describe, expect, it } from 'vitest';

import { formatProbability, formatShare, shareWidth } from '@/domain/share';

describe('shares of the pipeline', () => {
  it.each([
    ['0.2556', '25.56%'],
    ['0.09', '9.00%'],
    ['0.206', '20.60%'],
    ['0.0069', '0.69%'],
    ['1', '100.00%'],
    ['0', '0.00%'],
    // More digits than the API states today are kept, not rounded.
    ['0.123456', '12.3456%'],
    // A float would print this one as 28.999999999999996.
    ['0.29', '29.00%'],
  ])('%s reads %s', (share, text) => {
    expect(formatShare(share)).toBe(text);
  });

  it('a bar is as long as the share beside it', () => {
    expect(shareWidth('0.2556')).toEqual({ width: '25.56%' });
  });
});

describe('stated probabilities', () => {
  it.each([
    ['90', '90%'],
    ['22.5', '22.5%'],
  ])('%s reads %s', (probability, text) => {
    expect(formatProbability(probability)).toBe(text);
  });
});

it.each(['', '-0.1', '.5', '1e2', 'NaN'])('refuses %j, which is no plain decimal', (value) => {
  expect(() => formatShare(value)).toThrow('not a plain decimal');
  expect(() => formatProbability(value)).toThrow('not a plain decimal');
});
