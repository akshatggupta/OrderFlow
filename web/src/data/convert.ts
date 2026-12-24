/** Protobuf messages to the plain objects the screens use. Pure: no clock and no network. */

import type {
  AlertTriggered,
  Candle as CandleMessage,
  PaperFill,
  PaperPosition,
  Signal as SignalMessage,
  Trade as TradeMessage,
} from "../gen/orderflow/v1/orderflow_pb.js";
import { Side as SideMessage } from "../gen/orderflow/v1/orderflow_pb.js";
import type { Alert, Candle, Fill, MarketSymbol, Position, Side, Signal, Trade } from "./types.ts";

/** Nanoseconds since 1970 are too large for a number, so they are divided first. Keeps microseconds. */
export function nsToMs(ns: bigint): number {
  return Number(ns / 1_000n) / 1_000;
}

export function usToMs(us: bigint): number {
  return Number(us / 1_000n);
}

/** In an order book, a price of 0 means that nobody is quoting. */
export function priceOrNull(price: number): number | null {
  return price > 0 ? price : null;
}

export function toTrade(symbol: MarketSymbol, message: TradeMessage): Trade {
  return {
    id: message.tradeId,
    symbol,
    side: toSide(message.side),
    price: message.price,
    amount: message.amount,
    time: Number(message.meta?.exchangeTsMs ?? 0n),
  };
}

export function toCandle(message: CandleMessage): Candle {
  return {
    time: usToMs(message.openTimeUs),
    open: message.open,
    high: message.high,
    low: message.low,
    close: message.close,
    volume: message.volume,
    closed: message.closed,
  };
}

export function toAlert(message: AlertTriggered): Alert {
  return {
    id: message.alertId,
    ruleId: String(message.ruleId),
    kind: message.kind as Alert["kind"],
    symbol: message.symbol,
    value: message.value,
    threshold: message.threshold,
    time: nsToMs(message.triggeredNs),
  };
}

export function toSignal(message: SignalMessage): Signal {
  return {
    id: message.signalId,
    strategy: message.strategy,
    symbol: message.symbol,
    side: toSide(message.side),
    amount: message.amount,
    price: message.refPrice,
    time: nsToMs(message.createdNs),
  };
}

export function toFill(message: PaperFill): Fill {
  return {
    id: message.signalId,
    strategy: message.strategy,
    symbol: message.symbol,
    side: toSide(message.side),
    amount: message.amount,
    price: message.price,
    fee: message.fee,
    realizedPnl: message.realizedPnl,
    currency: message.currency,
    time: nsToMs(message.filledNs),
  };
}

export function toPosition(message: PaperPosition): Position {
  return {
    strategy: message.strategy,
    symbol: message.symbol,
    amount: message.amount,
    avgPrice: message.avgPrice,
    realizedPnl: message.realizedPnl,
    unrealizedPnl: message.markPrice > 0 ? message.unrealizedPnl : null,
    currency: message.currency,
    time: nsToMs(message.updatedNs),
  };
}

function toSide(side: SideMessage): Side {
  return side === SideMessage.SELL ? "sell" : "buy";
}
