import type { Pipeline } from "./types.ts";

const WINDOW_S = 5;
const MIN_SAMPLES = 20;
const MAX_SAMPLES_PER_SECOND = 1_000;
// The two times come from different clocks. A little below zero is rounding, more is a wrong clock.
const MIN_LATENCY_MS = -2;
const MAX_LATENCY_MS = 10_000;
// Being this much slower than a round trip to NATS and back also means a wrong clock.
const MAX_ABOVE_ROUND_TRIP_MS = 20;

interface Second {
  messages: number;
  latencies: number[];
}

/** Message rate and latency over the last seconds. Call `tick` once a second. */
export class PipelineMeter {
  #current: Second = { messages: 0, latencies: [] };
  #window: Second[] = [];
  #roundTripMs = Number.NEGATIVE_INFINITY; // no delay can be trusted before the first one

  /** Measured with the browser's clock alone, so it is right even if the two clocks differ. */
  onRoundTrip(milliseconds: number): void {
    this.#roundTripMs = milliseconds;
  }

  record(latencyMs: number): void {
    const { latencies } = this.#current;
    this.#current.messages += 1;
    const plausible = latencyMs >= MIN_LATENCY_MS && latencyMs <= MAX_LATENCY_MS;
    if (plausible && latencies.length < MAX_SAMPLES_PER_SECOND) {
      latencies.push(Math.max(0, latencyMs));
    }
  }

  tick(): Pipeline {
    this.#window = [...this.#window, this.#current].slice(-WINDOW_S);
    this.#current = { messages: 0, latencies: [] };
    const messages = this.#window.reduce((sum, second) => sum + second.messages, 0);
    const latencies = this.#window.flatMap((second) => second.latencies).sort((a, b) => a - b);
    const p50 = percentile(latencies, 0.5);
    const trusted = p50 !== null && p50 <= this.#roundTripMs + MAX_ABOVE_ROUND_TRIP_MS;
    return {
      messagesPerSecond: messages / this.#window.length,
      latencyP50Ms: trusted ? p50 : null,
      latencyP99Ms: trusted ? percentile(latencies, 0.99) : null,
    };
  }
}

function percentile(sorted: number[], share: number): number | null {
  if (sorted.length < MIN_SAMPLES) return null;
  return sorted[Math.ceil(sorted.length * share) - 1] ?? null;
}
