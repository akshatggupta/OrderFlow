import type { FeedState } from "./types.ts";

/** Ingestion sends a status every second. Two missed ones and some delay mean it stopped. */
export const STALE_AFTER_MS = 2_500;

/** Decides how far the prices on the screen can be trusted. Time is an argument. */
export class FeedMonitor {
  rawTrades = true;
  #connectedAt: number | null = null; // null while there is no connection to NATS
  #statusAt: number | null = null; // the last status on this connection
  #exchangeConnected = false;
  #waiting: FeedState = "connecting"; // shown until this connection has delivered a status

  onConnected(now: number): void {
    this.#connectedAt = now;
    this.#statusAt = null;
  }

  onLost(): void {
    this.#connectedAt = null;
    this.#waiting = "offline";
  }

  onStatus(status: { connected: boolean; rawTrades: boolean }, now: number): void {
    this.#statusAt = now;
    this.#exchangeConnected = status.connected;
    this.rawTrades = status.rawTrades;
  }

  state(now: number): FeedState {
    if (this.#connectedAt === null) return this.#waiting;
    // Absolute, so a computer clock that was set back cannot hide a dead feed.
    const silent = Math.abs(now - (this.#statusAt ?? this.#connectedAt)) > STALE_AFTER_MS;
    if (silent) return "stale";
    if (this.#statusAt === null) return this.#waiting;
    return this.#exchangeConnected ? "live" : "stale";
  }
}
