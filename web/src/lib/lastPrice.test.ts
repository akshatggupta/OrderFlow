import assert from "node:assert/strict";
import { test } from "node:test";

import type { Trade } from "../data/types.ts";
import { choosePrice } from "./lastPrice.ts";

const NOW = 1_000_000_000;
const tradeAgo = (ms: number): Trade => ({
  id: "1",
  symbol: "BTC-PERPETUAL",
  side: "buy",
  price: 100,
  amount: 10,
  time: NOW - ms,
});

test("a recent trade is the price", () => {
  const trade = tradeAgo(59_000);
  assert.deepEqual(choosePrice(trade, 105, NOW), { price: 100, trade });
});

test("the mark price replaces an old trade", () => {
  assert.deepEqual(choosePrice(tradeAgo(60_000), 105, NOW), { price: 105, trade: undefined });
});

test("an old trade is better than no price", () => {
  const trade = tradeAgo(3_600_000);
  assert.deepEqual(choosePrice(trade, null, NOW), { price: 100, trade });
});

test("without anything there is no price", () => {
  assert.deepEqual(choosePrice(undefined, null, NOW), { price: null, trade: undefined });
});
