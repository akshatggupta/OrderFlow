import assert from "node:assert/strict";
import { test } from "node:test";
import { CandleSeries } from "./candles.ts";
import type { Candle } from "./types.ts";

const candle = (time: number, volume: number, closed = true): Candle => ({
  time, open: 1, high: 1, low: 1, close: volume, volume, closed,
});
const show = (series: CandleSeries) => series.toArray().map((c) => [c.time, c.volume, c.closed]);

test("live candles that arrive before the history join it", () => {
  const series = new CandleSeries(1);
  series.addLive(candle(4, 1, false));
  series.addHistory([candle(1, 9), candle(2, 9), candle(3, 9)]);
  assert.deepEqual(show(series), [[1, 9, true], [2, 9, true], [3, 9, true], [4, 1, false]]);
});

test("history does not take back a newer live candle", () => {
  const series = new CandleSeries(1);
  series.addLive(candle(3, 5, false));
  series.addHistory([candle(2, 9), candle(3, 2, false)]);
  assert.deepEqual(show(series), [[2, 9, true], [3, 5, false]]);
  series.addHistory([candle(3, 6)]); // finished meanwhile
  assert.deepEqual(show(series).at(-1), [3, 6, true]);
});

test("history newer than the live candle wins", () => {
  const series = new CandleSeries(1);
  series.addLive(candle(1, 1, false));
  series.addHistory([candle(1, 4), candle(2, 9)]);
  assert.deepEqual(show(series), [[1, 4, true], [2, 9, true]]);
});

test("a forming candle never replaces the finished one", () => {
  const series = new CandleSeries(1);
  series.addLive(candle(1, 5));
  series.addLive(candle(1, 4, false));
  assert.deepEqual(show(series), [[1, 5, true]]);
});

test("a finished candle that arrives after the next one opened is put in its place", () => {
  const series = new CandleSeries(1);
  series.addLive(candle(1, 3, false));
  series.addLive(candle(2, 1, false));
  series.addLive(candle(1, 4));
  assert.deepEqual(show(series), [[1, 4, true], [2, 1, false]]);
});

test("a hole is found, and filled by history", () => {
  const series = new CandleSeries(1);
  series.addLive(candle(1, 1));
  series.addLive(candle(4, 1, false));
  assert.equal(series.hasHoleAfter(1), true);
  assert.equal(series.hasHoleAfter(4), false);
  series.addHistory([candle(2, 1), candle(3, 1)]);
  assert.equal(series.hasHoleAfter(1), false);
});

test("candles that history cannot connect to are dropped", () => {
  const series = new CandleSeries(1);
  series.addLive(candle(1, 1));
  series.addHistory([candle(50, 1), candle(51, 1)]);
  assert.deepEqual(show(series), [[50, 1, true], [51, 1, true]]);
});

test("empty history changes nothing, and only the newest 1000 are kept", () => {
  const series = new CandleSeries(1);
  for (let time = 1; time <= 1_200; time++) series.addLive(candle(time, 1));
  series.addHistory([]);
  assert.equal(series.toArray().length, 1_000);
  assert.equal(series.toArray()[0]!.time, 201);
});
