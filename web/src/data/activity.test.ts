import assert from "node:assert/strict";
import { test } from "node:test";
import { ActivityLog } from "./activity.ts";
import type { Position, Signal } from "./types.ts";

const signal = (id: string, time: number): Signal => ({
  id, time, strategy: "s", symbol: "BTC-PERPETUAL", side: "buy", amount: 1, price: 1,
});
const position = (symbol: string, time: number, amount: number): Position => ({
  strategy: "s", symbol, amount, avgPrice: 1, realizedPnl: 0, unrealizedPnl: 0, currency: "BTC", time,
});
const ids = (log: ActivityLog) => log.activity.signals.map((event) => event.id);

test("live events and history overlap without duplicates, newest first", () => {
  const log = new ActivityLog();
  log.add({ signals: [signal("c", 3)] }); // live, before the history reply
  log.add({ signals: [signal("c", 3), signal("b", 2), signal("a", 1)] });
  log.add({ signals: [signal("d", 4)] });
  log.add({ signals: [signal("d", 4)] }); // delivered twice
  assert.deepEqual(ids(log), ["d", "c", "b", "a"]);
});

test("duplicates within one reply are dropped too", () => {
  const log = new ActivityLog();
  log.add({ signals: [signal("a", 1), signal("a", 1)] });
  assert.deepEqual(ids(log), ["a"]);
});

test("only the newest 100 are kept, and an old one cannot come back", () => {
  const log = new ActivityLog();
  for (let i = 0; i < 150; i++) log.add({ signals: [signal(String(i), i)] });
  log.add({ signals: [signal("0", 0)] });
  assert.equal(ids(log).length, 100);
  assert.equal(ids(log)[0], "149");
  assert.ok(!ids(log).includes("0"));
});

test("one position per strategy and symbol, the newest, in a fixed order", () => {
  const log = new ActivityLog();
  log.add({ positions: [position("ETH", 5, 50), position("BTC", 1, 10)] });
  log.add({ positions: [position("BTC", 6, 60)] });
  log.add({ positions: [position("ETH", 4, 40)] }); // late
  assert.deepEqual(
    log.activity.positions.map(({ symbol, amount }) => [symbol, amount]),
    [["BTC", 60], ["ETH", 50]],
  );
});

test("a stored position does not hide the live result", () => {
  const log = new ActivityLog();
  const live = { ...position("BTC", 5, 1), unrealizedPnl: 7 };
  log.add({ positions: [live] });
  log.add({ positions: [{ ...live, unrealizedPnl: null }] });
  assert.equal(log.activity.positions[0]!.unrealizedPnl, 7);
});

test("lists that did not change stay the same objects", () => {
  const log = new ActivityLog();
  log.add({ signals: [signal("a", 1)] });
  const { fills, signals } = log.activity;
  log.add({ signals: [signal("a", 1)] });
  assert.equal(log.activity.fills, fills);
  assert.equal(log.activity.signals, signals);
});
