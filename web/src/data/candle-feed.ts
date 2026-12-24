import { CandleSeries } from "./candles.ts";
import { retryDelay, type Sleep, sleep } from "./retry.ts";
import { type Frame, Store } from "./store.ts";
import type { Candle, CandleHistory } from "./types.ts";

export const HISTORY_ERROR = "Older candles are not available right now. New ones still appear.";
// A candle that just closed takes a moment to reach the database. After about 30 seconds of
// asking, it was never made.
const HOLE_ATTEMPTS = 7;

/** One chart: history from a request, joined with live candles. */
export class CandleFeed {
  readonly store: Store<CandleHistory>;
  readonly #series: CandleSeries;
  readonly #fetchHistory: () => Promise<Candle[]>;
  readonly #sleep: Sleep;
  #loading = true;
  #error: string | null = null;
  #run: symbol | null = null; // the current load, so replies to an older one are ignored

  constructor(
    frame: Frame,
    stepMs: number,
    fetchHistory: () => Promise<Candle[]>,
    wait: Sleep = sleep,
  ) {
    this.#series = new CandleSeries(stepMs);
    this.#fetchHistory = fetchHistory;
    this.#sleep = wait;
    this.store = new Store(frame, () => ({
      candles: this.#series.toArray(),
      loading: this.#loading,
      error: this.#error,
    }));
  }

  onLive(candle: Candle): void {
    const newest = this.#series.newestTime;
    this.#series.addLive(candle);
    this.store.changed();
    if (this.#run === null && this.#series.hasHoleAfter(newest)) void this.load();
  }

  /** Fetch history until it arrives and joins the live candles without a hole. */
  async load(): Promise<void> {
    const run = (this.#run = Symbol());
    for (let attempt = 0; ; attempt++) {
      let history: Candle[] | null = null;
      try {
        history = await this.#fetchHistory();
      } catch {
        // Shown on the screen and tried again below.
      }
      if (this.#run !== run) return;
      if (history) this.#series.addHistory(history);
      this.#error = history ? null : HISTORY_ERROR;
      this.#loading = false;
      this.store.changed();
      const hole = history && this.#series.hasHoleAfter(history.at(-1)?.time ?? 0);
      if (history && (!hole || attempt >= HOLE_ATTEMPTS)) break;
      await this.#sleep(retryDelay(attempt));
      if (this.#run !== run) return;
    }
    this.#run = null;
  }

  /** Stop asking, because the connection is gone. */
  cancel(): void {
    this.#run = null;
  }
}
