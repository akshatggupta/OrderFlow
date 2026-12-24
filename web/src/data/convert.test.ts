import assert from "node:assert/strict";
import { test } from "node:test";
import { create, fromBinary, toBinary } from "@bufbuild/protobuf";
import { CandleSchema, PaperPositionSchema, Side, TradeSchema } from "../gen/orderflow/v1/orderflow_pb.js";
import { nsToMs, priceOrNull, toCandle, toPosition, toTrade, usToMs } from "./convert.ts";

test("nanoseconds keep their microseconds, which a plain Number() would not", () => {
  assert.equal(nsToMs(1_766_400_000_123_456_789n), 1_766_400_000_123.456);
  assert.equal(nsToMs(0n), 0);
});

test("microseconds become whole milliseconds", () => {
  assert.equal(usToMs(1_766_400_060_000_000n), 1_766_400_060_000);
});

test("a price of 0 means an empty side", () => {
  assert.equal(priceOrNull(0), null);
  assert.equal(priceOrNull(0.5), 0.5);
});

test("a trade survives the trip through protobuf", () => {
  const bytes = toBinary(
    TradeSchema,
    create(TradeSchema, {
      meta: { exchangeTsMs: 1_766_400_000_123n },
      tradeId: "SOL-1",
      price: 187.25,
      amount: 3,
      side: Side.SELL,
    }),
  );
  assert.deepEqual(toTrade("SOL_USDC-PERPETUAL", fromBinary(TradeSchema, bytes)), {
    id: "SOL-1",
    symbol: "SOL_USDC-PERPETUAL",
    side: "sell",
    price: 187.25,
    amount: 3,
    time: 1_766_400_000_123,
  });
});

test("a stored position has no price, so its open result is unknown", () => {
  const stored = create(PaperPositionSchema, { amount: 1, updatedNs: 5_000_000n });
  assert.equal(toPosition(stored).unrealizedPnl, null);
  const live = create(PaperPositionSchema, { ...stored, markPrice: 100, unrealizedPnl: 0 });
  assert.equal(toPosition(live).unrealizedPnl, 0);
});

test("a candle keeps its open time in milliseconds", () => {
  const candle = toCandle(create(CandleSchema, { openTimeUs: 60_000_000n, close: 5, closed: true }));
  assert.equal(candle.time, 60_000);
  assert.equal(candle.closed, true);
});
