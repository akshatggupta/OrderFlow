import assert from "node:assert/strict";
import { test } from "node:test";

import type { Trade } from "../data/types.ts";
import { toWaves, waveStrength } from "./waves.ts";

const trade = (id: string, side: Trade["side"], amount: number): Trade => ({
  id,
  symbol: "BTC-PERPETUAL",
  side,
  price: 87000,
  amount,
  time: 0,
});
const dollars = (t: Trade) => t.amount;

test("trades that arrive together on one side make one wave of their total size", () => {
  const waves = toWaves(
    [trade("1", "buy", 100), trade("2", "buy", 900), trade("3", "sell", 10)],
    dollars,
  );
  assert.equal(waves.length, 2);
  assert.equal(waves[0]?.strength, waveStrength(1000));
});

test("buys start on the left and sells on the right", () => {
  for (let i = 0; i < 200; i++) {
    const [buy, sell] = toWaves([trade(`b${i}`, "buy", 1), trade(`s${i}`, "sell", 1)], dollars);
    assert.ok(buy && buy.x >= 0 && buy.x <= 0.3);
    assert.ok(sell && sell.x >= 0.7 && sell.x <= 1);
    assert.ok(buy.y >= 0 && buy.y <= 1);
  }
});

test("strength stays between 0.1 and 1", () => {
  assert.equal(waveStrength(0), 0.1);
  assert.equal(waveStrength(1e9), 1);
  assert.ok(waveStrength(1000) < waveStrength(100_000));
});
