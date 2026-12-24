import type { Trade } from "../data/types.ts";

/** In a quiet market the mark price is closer to the truth than a trade older than this. */
const TRADE_COUNTS_MS = 60_000;

export interface LastPrice {
  price: number | null;
  /** The trade the price comes from. Undefined when it is the mark price. */
  trade: Trade | undefined;
}

export function choosePrice(trade: Trade | undefined, mark: number | null, now: number): LastPrice {
  if (trade && (mark === null || now - trade.time < TRADE_COUNTS_MS)) {
    return { price: trade.price, trade };
  }
  return { price: mark, trade: undefined };
}
