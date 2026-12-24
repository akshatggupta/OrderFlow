import assert from "node:assert/strict";
import { test } from "node:test";
import { CandleFeed, HISTORY_ERROR } from "./candle-feed.ts";
import { Frame } from "./store.ts";
import type { Candle } from "./types.ts";

const candle = (time: number, closed = true): Candle => ({
  time, open: 1, high: 1, low: 1, close: 1, volume: 1, closed,
});
const settle = () => new Promise((resolve) => setImmediate(resolve));

/** Requests and waits finish when the test says so. */
function setup() {
  const requests: { resolve: (candles: Candle[]) => void; reject: (error: Error) => void }[] = [];
  const waits: (() => void)[] = [];
  const feed = new CandleFeed(
    new Frame(() => {}),
    1,
    () => new Promise((resolve, reject) => requests.push({ resolve, reject })),
    () => new Promise((resolve) => waits.push(resolve)),
  );
  const times = () => feed.store.snapshot().candles.map((c) => c.time);
  return { feed, requests, waits, times };
}

test("loading, then history", async () => {
  const { feed, requests, times } = setup();
  assert.equal(feed.store.snapshot().loading, true);
  void feed.load();
  requests[0]!.resolve([candle(1), candle(2)]);
  await settle();
  assert.deepEqual(times(), [1, 2]);
  assert.equal(feed.store.snapshot().loading, false);
});

test("when history fails, live candles show, and it is asked again until it works", async () => {
  const { feed, requests, waits, times } = setup();
  void feed.load();
  requests[0]!.reject(new Error("timeout"));
  await settle();
  feed.onLive(candle(3, false));
  assert.deepEqual(times(), [3]);
  assert.equal(feed.store.snapshot().error, HISTORY_ERROR);
  waits[0]!();
  await settle();
  requests[1]!.resolve([candle(1), candle(2)]);
  await settle();
  assert.deepEqual(times(), [1, 2, 3]);
  assert.equal(feed.store.snapshot().error, null);
});

test("a reply to a request from before a reconnect is ignored", async () => {
  const { feed, requests, times } = setup();
  void feed.load();
  feed.cancel();
  void feed.load();
  requests[1]!.resolve([candle(5)]);
  await settle();
  requests[0]!.resolve([candle(1)]);
  await settle();
  assert.deepEqual(times(), [5]);
});

test("history that is behind the live candles is asked again until the hole is gone", async () => {
  const { feed, requests, waits, times } = setup();
  feed.onLive(candle(4, false));
  void feed.load();
  requests[0]!.resolve([candle(1), candle(2)]);
  await settle();
  assert.deepEqual(times(), [1, 2, 4]);
  waits[0]!();
  await settle();
  requests[1]!.resolve([candle(1), candle(2), candle(3)]);
  await settle();
  assert.deepEqual(times(), [1, 2, 3, 4]);
  assert.equal(waits.length, 1);
});

test("a live candle that skips one asks for history, once", async () => {
  const { feed, requests } = setup();
  feed.onLive(candle(1));
  assert.equal(requests.length, 0);
  feed.onLive(candle(3, false));
  feed.onLive(candle(3, false));
  assert.equal(requests.length, 1);
});

test("a hole that nobody can fill is not asked for forever", async () => {
  const { feed, requests, waits } = setup();
  feed.onLive(candle(9, false));
  void feed.load();
  for (let i = 0; i < 20; i++) {
    requests[i]?.resolve([candle(1)]);
    await settle();
    waits[i]?.();
    await settle();
  }
  assert.equal(requests.length, 8);
});
