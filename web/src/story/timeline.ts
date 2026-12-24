import { clamp, mix, progress, smooth } from "../lib/math.ts";

/**
 * The journey of one price, as a function of how far the visitor has scrolled (0 to 1).
 * All times are milliseconds. Zero is the moment ingestion receives the price.
 */

/** Measured on the development machine on 22 December 2026. See docs/ARCHITECTURE.md, section 3. */
export const MEASURED = {
  network: 95,
  encoded: 0.006,
  published: 0.019, // encoding, plus the 0.013 ms the publish call takes
  delivered: 0.8,
  slowFrom: 2,
  slowTo: 3,
} as const;

export interface Moment {
  /** The time on the clock. */
  time: number;
  /** The stretch of time the ruler shows, from its left edge to its right edge. */
  from: number;
  to: number;
  /** Which caption is shown. 0 is outside the system. */
  step: number;
  /** 0 to 1: the bytes line up, travel to NATS, and spread to the services. */
  encode: number;
  publish: number;
  spread: number;
}

const ZOOM = { start: 0.17, end: 0.34 } as const;

/** Where each caption starts. */
const STEPS = [0.33, 0.43, 0.54, 0.65, 0.82] as const;

/** Scroll position and clock time. The clock runs evenly between two neighbours. */
const CLOCK: readonly (readonly [number, number])[] = [
  [0.02, -MEASURED.network],
  [0.16, 0],
  [0.43, 0],
  [0.52, MEASURED.encoded],
  [0.54, MEASURED.encoded],
  [0.63, MEASURED.published],
  [0.65, MEASURED.published],
  [0.82, MEASURED.delivered],
];

function clockAt(scroll: number): number {
  let time = CLOCK[0]?.[1] ?? 0;
  for (let i = 1; i < CLOCK.length; i++) {
    const before = CLOCK[i - 1];
    const after = CLOCK[i];
    if (before && after) time += (after[1] - before[1]) * progress(scroll, before[0], after[0]);
  }
  return time;
}

/** Zooming feels even when the span shrinks by the same factor at every step, not by the same amount. */
function rulerAt(scroll: number): [from: number, to: number] {
  const zoom = smooth(progress(scroll, ZOOM.start, ZOOM.end));
  const whole = MEASURED.network + MEASURED.delivered;
  const span = whole * (MEASURED.delivered / whole) ** zoom;
  const slowest = smooth(progress(scroll, STEPS[4], 0.9));
  return [MEASURED.delivered - span, mix(MEASURED.delivered, MEASURED.slowTo + 0.3, slowest)];
}

export function journeyAt(position: number): Moment {
  const scroll = clamp(position);
  const [from, to] = rulerAt(scroll);
  return {
    time: clockAt(scroll),
    from,
    to,
    step: STEPS.filter((start) => scroll >= start).length,
    encode: smooth(progress(scroll, 0.43, 0.52)),
    publish: smooth(progress(scroll, 0.54, 0.63)),
    spread: progress(scroll, 0.65, 0.82),
  };
}

export function formatClock(milliseconds: number): string {
  const digits = Math.abs(milliseconds) < 1 ? 3 : 1;
  const text = Math.abs(milliseconds).toFixed(digits);
  return milliseconds < 0 && Number(text) !== 0 ? `\u2212${text}` : text;
}
