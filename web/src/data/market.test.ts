import assert from "node:assert/strict";
import { test } from "node:test";
import { create } from "@bufbuild/protobuf";
import { QuoteSchema, TickerSchema } from "../gen/orderflow/v1/orderflow_pb.js";
import { MarketState } from "./market.ts";

const quote = (recvTsNs: bigint, bidPx: number) =>
  create(QuoteSchema, { meta: { recvTsNs }, bidPx, bidSz: 1, askPx: 0, askSz: 0 });
const ticker = (recvTsNs: bigint, markPrice: number) =>
  create(TickerSchema, { meta: { recvTsNs }, markPrice });

test("the stored quote fills an empty screen", () => {
  const state = new MarketState();
  state.onLastQuote(quote(5n, 100));
  assert.equal(state.market.bid, 100);
  assert.equal(state.market.ask, null);
  assert.equal(state.market.mark, null);
});

test("a stored value never replaces a newer live one", () => {
  const state = new MarketState();
  // One nanosecond apart, which a number could not tell apart.
  state.onQuote(quote(1_766_400_000_000_000_001n, 101));
  state.onLastQuote(quote(1_766_400_000_000_000_000n, 100));
  assert.equal(state.market.bid, 101);
  state.onTicker(ticker(10n, 7));
  state.onLastTicker(ticker(9n, 6));
  assert.equal(state.market.mark, 7);
});

test("after a reconnect the stored value may be the newer one", () => {
  const state = new MarketState();
  state.onQuote(quote(10n, 101));
  state.onLastQuote(quote(20n, 105));
  assert.equal(state.market.bid, 105);
});
