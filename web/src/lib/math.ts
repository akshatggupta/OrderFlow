export const clamp = (value: number, low = 0, high = 1): number =>
  Math.min(Math.max(value, low), high);

export const mix = (from: number, to: number, amount: number): number =>
  from + (to - from) * amount;

/** How far a value is between two points, from 0 to 1. */
export const progress = (value: number, from: number, to: number): number =>
  clamp((value - from) / (to - from));

export const smooth = (amount: number): number => amount * amount * (3 - 2 * amount);
