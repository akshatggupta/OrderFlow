import assert from "node:assert/strict";
import { test } from "node:test";

import { coin, formatPercent, formatPrice, formatProfit, formatTimeMs } from "./format.ts";

test("each symbol keeps its own number of decimals", () => {
  assert.equal(formatPrice("BTC-PERPETUAL", 87412.5), "87,412.5");
  assert.equal(formatPrice("BTC-PERPETUAL", 87412), "87,412.0");
  assert.equal(formatPrice("ETH-PERPETUAL", 2968.05), "2,968.05");
  assert.equal(formatPrice("SOL_USDC-PERPETUAL", 124.2715), "124.2715");
});

test("symbols are shown by their coin", () => {
  assert.equal(coin("SOL_USDC-PERPETUAL"), "SOL");
  assert.equal(coin("BTC-PERPETUAL"), "BTC");
});

test("profit always shows its sign, and zero has none", () => {
  assert.equal(formatProfit(0.00001423, "BTC"), "+0.00001423");
  assert.equal(formatProfit(-0.42, "USDC"), "\u22120.42");
  assert.equal(formatProfit(0, "BTC"), "0.00000000");
  assert.equal(formatProfit(-0.000000001, "BTC"), "0.00000000");
});

test("percentages are made from ratios", () => {
  assert.equal(formatPercent(0.0000123, 4), "+0.0012%");
});

test("milliseconds are padded", () => {
  assert.match(formatTimeMs(Date.UTC(2026, 11, 22, 10, 0, 1, 7)), /:00:01\.007$/);
});
