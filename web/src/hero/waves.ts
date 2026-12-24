import type { Side, Trade } from "../data/types.ts";
import { clamp } from "../lib/math.ts";

export interface Wave {
  /** Place in the field, from 0 to 1. */
  x: number;
  y: number;
  side: Side;
  strength: number;
}

/** A spread-out number from 0 to 1 that is always the same for the same text. */
function scatter(text: string): number {
  let hash = 2166136261;
  for (let i = 0; i < text.length; i++) hash = Math.imul(hash ^ text.charCodeAt(i), 16777619);
  return ((hash ^ (hash >>> 15)) >>> 0) / 2 ** 32;
}

/** From 0.1 for a few dollars to 1 for 300,000 dollars and more, on a log scale. */
export const waveStrength = (dollars: number): number =>
  clamp(Math.log10(Math.max(dollars, 1)) / 5.5, 0.1);

/**
 * One wave per symbol and side. Trades that arrive together are usually one order that hit several
 * others, so they make one stronger wave. Buys start on the left and sells on the right.
 */
export function toWaves(trades: Trade[], dollars: (trade: Trade) => number): Wave[] {
  const groups = new Map<string, { first: Trade; total: number }>();
  for (const trade of trades) {
    const key = trade.symbol + trade.side;
    const group = groups.get(key) ?? { first: trade, total: 0 };
    group.total += dollars(trade);
    groups.set(key, group);
  }
  return [...groups.values()].map(({ first, total }) => {
    const inset = 0.3 * scatter(first.id);
    return {
      x: first.side === "buy" ? inset : 1 - inset,
      y: 0.05 + 0.9 * scatter(`${first.id}/${first.symbol}`),
      side: first.side,
      strength: waveStrength(total),
    };
  });
}
