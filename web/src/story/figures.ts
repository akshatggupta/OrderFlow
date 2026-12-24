import { clamp, mix } from "../lib/math.ts";

/**
 * One set of strokes that rearranges itself into a picture of each service.
 * Places are in a square from -1 to 1, with y pointing down.
 */
export interface Stroke {
  x: number;
  y: number;
  angle: number;
  length: number;
  /** Drawn in the accent colour. */
  bright: boolean;
}

export const STROKES = 168;

type Figure = (i: number, seconds: number) => Stroke;

const FLAT = 0;
const UPRIGHT = Math.PI / 2;

/** A fixed, scattered number from 0 to 1. */
const scatter = (i: number): number => {
  const value = Math.sin(i * 78.233 + 1.3) * 43758.5453;
  return value - Math.floor(value);
};

/** Spreads strokes along a line of points, so that they join into one outline. */
function outline(
  points: readonly (readonly [number, number])[],
  amount: number,
  count: number,
): Omit<Stroke, "bright"> {
  const parts = points.slice(1).map((end, i) => {
    const start = points[i] ?? end;
    return { start, end, length: Math.hypot(end[0] - start[0], end[1] - start[1]) };
  });
  const total = parts.reduce((sum, part) => sum + part.length, 0);
  let left = amount * total;
  const part = parts.find(({ length }) => (left -= length) < 0) ?? parts.at(-1);
  if (!part) return { x: 0, y: 0, angle: 0, length: 0 };
  const along = clamp(1 + left / part.length);
  return {
    x: mix(part.start[0], part.end[0], along),
    y: mix(part.start[1], part.end[1], along),
    angle: Math.atan2(part.end[1] - part.start[1], part.end[0] - part.start[0]),
    length: (total / count) * 0.72,
  };
}

/** Two walls of orders, bids and asks. The heavier side leans on the lighter one. */
const strategy: Figure = (i, seconds) => {
  const row = Math.floor(i / 14);
  const column = i % 14;
  const isAsk = column >= 7;
  const depth = isAsk ? column - 7 : 6 - column;
  const wall = isAsk
    ? 2.6 + 1.6 * Math.sin(row * 1.1 + seconds * 0.5)
    : 5.2 + 1.8 * Math.sin(row * 0.9 - seconds * 0.4);
  const present = clamp(wall - depth);
  return {
    x: (isAsk ? 0.12 : -0.12) + (isAsk ? 1 : -1) * depth * 0.13,
    y: (row - 5.5) * 0.15,
    angle: isAsk ? 0.95 : -0.95,
    length: 0.025 + 0.1 * present,
    bright: isAsk,
  };
};

const priceLine = (x: number, seconds: number): number =>
  0.42 * Math.sin(x * 2.4 + seconds * 0.35) +
  0.16 * Math.sin(x * 6.3 - seconds * 0.5) +
  0.05 * Math.sin(x * 17 + seconds);

/** A price line that lights up where it passes the limit. */
const alerts: Figure = (i, seconds) => {
  const limit = -0.18;
  if (i % 4 === 0)
    return { x: mix(-1, 1, i / STROKES), y: limit, angle: FLAT, length: 0.024, bright: false };
  const x = mix(-1, 1, i / STROKES);
  const y = priceLine(x, seconds);
  return { x, y, angle: UPRIGHT, length: 0.05 + Math.abs(y - limit) * 0.75, bright: y < limit };
};

const CANDLES = 12;
/** Strokes stacked into candles: a few for the wick, the rest for the body. */
const candles: Figure = (i, seconds) => {
  const each = STROKES / CANDLES;
  const candle = Math.floor(i / each);
  const part = i % each;
  const middle = 0.4 * Math.sin(candle * 0.62 + 0.4) - 0.16 * Math.sin(candle * 1.9);
  const isLast = candle === CANDLES - 1;
  const body = 0.12 + 0.2 * scatter(candle) + (isLast ? 0.08 * Math.sin(seconds * 2) : 0);
  const falls = scatter(candle + 40) > 0.55;
  const isWick = part < 4;
  return {
    x: (candle - (CANDLES - 1) / 2) * 0.165,
    y:
      middle +
      (isWick
        ? (part < 2 ? -1 : 1) * (1.24 + (part % 2) * 0.42) * body
        : mix(-1, 1, (part - 4) / (each - 5)) * body),
    angle: isWick ? UPRIGHT : FLAT,
    length: isWick ? body * 0.44 : 0.11,
    bright: falls,
  };
};

/** Rows of a ledger, filled one entry at a time. */
const recorder: Figure = (i, seconds) => {
  const columns = 12;
  const row = Math.floor(i / columns);
  const filled = (seconds * 22) % (STROKES * 1.35);
  const written = clamp(filled - i, 0, 1);
  return {
    x: ((i % columns) - (columns - 1) / 2) * 0.165,
    y: (row - 6.5) * 0.13,
    angle: FLAT,
    length: 0.02 + 0.09 * written,
    bright: written > 0 && filled - i < 5,
  };
};

/** A clock that runs backwards. */
const history: Figure = (i, seconds) => {
  const hand = -seconds * 0.9;
  if (i < 24) {
    const long = i < 15;
    const angle = (long ? hand : hand / 12) - UPRIGHT;
    const along = long ? i / 15 : (i - 15) / 9;
    const reach = along * (long ? 0.6 : 0.36);
    return {
      x: Math.cos(angle) * reach,
      y: Math.sin(angle) * reach,
      angle,
      length: 0.05,
      bright: long,
    };
  }
  const place = (i - 24) % 72;
  const outer = i < 96;
  const angle = (place / 72) * Math.PI * 2;
  const marked = place % 6 === 0;
  const radius = outer ? 0.92 : 0.76;
  return {
    x: Math.cos(angle) * radius,
    y: Math.sin(angle) * radius,
    angle,
    length: outer ? (marked ? 0.15 : 0.07) : 0.012,
    bright: false,
  };
};

const ENVELOPE = [
  [-0.95, -0.6],
  [0.95, -0.6],
  [0.95, 0.6],
  [-0.95, 0.6],
  [-0.95, -0.6],
] as const;
const FLAP = [
  [-0.95, -0.6],
  [0, 0.14],
  [0.95, -0.6],
] as const;
/** An envelope that bobs a little. */
const notifier: Figure = (i, seconds) => {
  const onFlap = i >= 116;
  const shape = onFlap
    ? outline(FLAP, (i - 116 + 0.5) / (STROKES - 116), STROKES - 116)
    : outline(ENVELOPE, (i + 0.5) / 116, 116);
  return { ...shape, y: shape.y + 0.03 * Math.sin(seconds * 1.4), bright: onFlap };
};

const TEAR = Array.from(
  { length: 13 },
  (_, i) => [mix(-0.6, 0.6, i / 12), i % 2 ? 0.84 : 0.94] as const,
);
const RECEIPT = [
  [-0.6, 0.94],
  [-0.6, -0.95],
  [0.6, -0.95],
  [0.6, 0.94],
] as const;
/** A till receipt with one line per fill. */
const paper: Figure = (i, seconds) => {
  if (i < 80) return { ...outline(RECEIPT, (i + 0.5) / 80, 80), bright: false };
  if (i < 108) return { ...outline(TEAR, (i - 79.5) / 28, 28), bright: false };
  const line = Math.floor((i - 108) / 10);
  const place = (i - 108) % 10;
  const printed = clamp(((seconds * 1.6) % 9) - line);
  const isPrice = place >= 7;
  return {
    x: isPrice ? 0.24 + (place - 7) * 0.09 : -0.43 + place * 0.075,
    y: -0.68 + line * 0.25,
    angle: isPrice ? -0.95 : FLAT,
    length: 0.012 + (isPrice ? 0.09 : 0.055) * printed,
    bright: isPrice,
  };
};

export const FIGURES = {
  strategy,
  alerts,
  candles,
  recorder,
  history,
  notifier,
  paper,
} satisfies Record<string, Figure>;
export type FigureName = keyof typeof FIGURES;
