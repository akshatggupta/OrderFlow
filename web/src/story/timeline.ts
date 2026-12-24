import { clamp, mix, progress, smooth } from "../lib/math.ts";

/**
 * The journey of one price, as a function of how far the visitor has scrolled (0 to 1).
 * All times are milliseconds. Zero is the moment ingestion receives the price.
 */

/**
 * Measured on the development machine on 22 and 24 December 2026, the last three with every service
 * running. See docs/ARCHITECTURE.md, section 3. The drawings and the texts follow these numbers.
 */
export const MEASURED = {
  network: 95,
  encode: 0.006,
  publish: 0.013, // how long the publish call takes
  delivered: 1.3,
  slowFrom: 5,
  slowTo: 7,
} as const;

export const TYPICAL = `${MEASURED.delivered}\u00a0ms`;
export const SLOWEST = `${MEASURED.slowFrom} to ${MEASURED.slowTo}\u00a0ms`;

const PUBLISHED = MEASURED.encode + MEASURED.publish;
const WHOLE = MEASURED.network + MEASURED.delivered;
/** How many times closer the ruler is inside the system. */
export const ZOOMED = Math.round(WHOLE / MEASURED.delivered / 10) * 10;
/** Where the ruler ends when it shows the slowest messages too. */
const RULER_END = MEASURED.slowTo * 1.06;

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
  [0.52, MEASURED.encode],
  [0.54, MEASURED.encode],
  [0.63, PUBLISHED],
  [0.65, PUBLISHED],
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
  const span = WHOLE * (MEASURED.delivered / WHOLE) ** zoom;
  const slowest = smooth(progress(scroll, STEPS[4], 0.9));
  return [MEASURED.delivered - span, mix(MEASURED.delivered, RULER_END, slowest)];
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
  const digits = milliseconds > -1 ? 3 : 1; // inside the system every microsecond counts
  const text = Math.abs(milliseconds).toFixed(digits);
  return milliseconds < 0 && Number(text) !== 0 ? `\u2212${text}` : text;
}
