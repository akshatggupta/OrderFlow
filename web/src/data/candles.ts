import type { Candle } from "./types.ts";

const KEEP = 1_000;

/**
 * The candles of one symbol and timeframe, oldest first, one per open time. History and live
 * candles may arrive in any order. The candles service publishes flat candles for up to an hour
 * without trades, so a missing open time nearly always means a candle that did not reach us.
 */
export class CandleSeries {
  readonly #stepMs: number;
  #candles: Candle[] = [];

  constructor(stepMs: number) {
    this.#stepMs = stepMs;
  }

  get newestTime(): number {
    return this.#candles.at(-1)?.time ?? 0;
  }

  /** A copy, because the screens compare snapshots by identity. */
  toArray(): Candle[] {
    return this.#candles.slice();
  }

  /** Messages arrive in order, so the newest one wins. A finished candle never changes. */
  addLive(candle: Candle): void {
    this.#put(candle, (known) => candle.closed || !known.closed);
  }

  /**
   * A reply can be older than what arrived live meanwhile. Volume only grows, so it tells.
   * Candles from before a gap that the reply does not cover are dropped.
   */
  addHistory(candles: Candle[]): void {
    const first = candles[0];
    if (!first) return;
    const older = this.#candles.filter((known) => known.time < first.time);
    if (older.length > 0 && first.time - older.at(-1)!.time > this.#stepMs) {
      this.#candles.splice(0, older.length);
    }
    for (const candle of candles) {
      this.#put(candle, (known) => !known.closed && (candle.closed || candle.volume > known.volume));
    }
  }

  /** Whether a candle is missing anywhere after the one that opened at `time`. */
  hasHoleAfter(time: number): boolean {
    for (let i = this.#candles.length - 1; i > 0 && this.#candles[i]!.time > time; i--) {
      if (this.#candles[i]!.time - this.#candles[i - 1]!.time > this.#stepMs) return true;
    }
    return false;
  }

  #put(candle: Candle, replaces: (known: Candle) => boolean): void {
    // Nearly always the last candle or a new one, so search from the end.
    let i = this.#candles.length;
    while (i > 0 && this.#candles[i - 1]!.time > candle.time) i--;
    const known = this.#candles[i - 1];
    if (known?.time !== candle.time) {
      this.#candles.splice(i, 0, candle);
      if (this.#candles.length > KEEP) this.#candles.shift();
    } else if (replaces(known)) {
      this.#candles[i - 1] = candle;
    }
  }
}
