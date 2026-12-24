import assert from "node:assert/strict";
import { test } from "node:test";

import { TickMarkType } from "lightweight-charts";

import type { Candle } from "../data/types.ts";
import { formatMark, onlyGrew } from "./chartData.ts";

const candle = (minute: number, close = 100): Candle => ({
  time: minute * 60_000,
  open: 100,
  high: 110,
  low: 90,
  close,
  volume: 1,
  closed: true,
});

const [a, b, c, d] = [candle(1), candle(2), candle(3), candle(4)] as const;

test("a changed last candle and new candles are growth", () => {
  assert.equal(onlyGrew([a, b], [a, b]), true);
  assert.equal(onlyGrew([a, b], [a, candle(2, 101)]), true);
  assert.equal(onlyGrew([a, b], [a, b, c]), true);
  assert.equal(onlyGrew([a, b], [a, candle(2, 101), c, d]), true);
});

test("a candle filled in the middle is not growth", () => {
  assert.equal(onlyGrew([a, c], [a, b, c]), false);
  assert.equal(onlyGrew([a, b, d], [a, b, c, d]), false);
});

test("a corrected older candle is not growth", () => {
  assert.equal(onlyGrew([a, b, c], [a, candle(2, 101), c]), false);
});

test("the first candles, and candles dropped at the start, are not growth", () => {
  assert.equal(onlyGrew([], [a]), false);
  assert.equal(onlyGrew([a, b, c], [b, c, d]), false);
  assert.equal(onlyGrew([a, b, c], [a, b]), false);
});

test("marks on the time axis are as exact as the chart asks for", () => {
  const time = new Date(2026, 11, 24, 9, 5, 7).getTime();
  assert.equal(formatMark(time, TickMarkType.DayOfMonth), "24 Dec");
  assert.equal(formatMark(time, TickMarkType.Month), "24 Dec");
  assert.equal(formatMark(time, TickMarkType.Time), "09:05");
  assert.equal(formatMark(time, TickMarkType.TimeWithSeconds), "09:05:07");
});
