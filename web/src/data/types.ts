/**
 * What the screens know about the data. The data layer implements these hooks in `data/index.ts`,
 * and the screens import from there only.
 *
 * Every hook updates at most once per animation frame. Prices are plain numbers, times are
 * milliseconds since 1970.
 */

export const SYMBOLS = ["BTC-PERPETUAL", "ETH-PERPETUAL", "SOL_USDC-PERPETUAL"] as const;
export type MarketSymbol = (typeof SYMBOLS)[number];

export const TIMEFRAMES = ["1s", "1m", "5m", "1h"] as const;
export type Timeframe = (typeof TIMEFRAMES)[number];

export type Side = "buy" | "sell";

/**
 * connecting: first connection to NATS. live: prices are current. stale: connected to NATS, but
 * the feed stopped or lost the exchange. offline: the connection to NATS was lost.
 */
export type FeedState = "connecting" | "live" | "stale" | "offline";

export interface Feed {
  state: FeedState;
  rawTrades: boolean;
  /** The prices are from the exchange's test environment, not from the real market. */
  testExchange: boolean;
  /** When the prices were last live, in milliseconds. Null while they are, or if they never were. */
  lastLive: number | null;
}

/** Fields are null until the first message with that value arrives. */
export interface Market {
  bid: number | null;
  bidSize: number | null;
  ask: number | null;
  askSize: number | null;
  mark: number | null;
  index: number | null;
  fundingRate: number | null;
  volume24hUsd: number | null;
}

export interface Trade {
  id: string;
  symbol: MarketSymbol;
  side: Side;
  price: number;
  amount: number;
  time: number;
}

export interface Candle {
  time: number;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
  closed: boolean;
}

export interface Alert {
  id: string;
  ruleId: string;
  kind: "price_above" | "price_below" | "spread_above" | "pct_move";
  symbol: string;
  value: number;
  threshold: number;
  time: number;
}

export interface Signal {
  id: string;
  strategy: string;
  symbol: string;
  side: Side;
  amount: number;
  price: number;
  time: number;
}

export interface Fill extends Signal {
  fee: number;
  realizedPnl: number;
  currency: string;
}

export interface Position {
  strategy: string;
  symbol: string;
  amount: number;
  avgPrice: number;
  realizedPnl: number;
  /** Null until the first live update: it depends on the current price and is not stored. */
  unrealizedPnl: number | null;
  currency: string;
  time: number;
}

/** Newest first. */
export interface Activity {
  alerts: Alert[];
  signals: Signal[];
  fills: Fill[];
  positions: Position[];
}

/** Measured in this browser over the last few seconds. Null until there is enough data, and
 * while the clocks of this computer and of the server differ too much to tell. */
export interface Pipeline {
  messagesPerSecond: number;
  /** From ingestion receiving a message to this page receiving it. Needs both on one machine. */
  latencyP50Ms: number | null;
  latencyP99Ms: number | null;
}

export interface CandleHistory {
  candles: Candle[]; // oldest first; the last one may still be forming
  loading: boolean;
  error: string | null;
}

export interface DataHooks {
  useFeed(): Feed;
  useMarket(symbol: MarketSymbol): Market;
  /** Newest first. */
  useTrades(symbol: MarketSymbol, limit: number): Trade[];
  useCandles(symbol: MarketSymbol, timeframe: Timeframe): CandleHistory;
  useActivity(): Activity;
  usePipeline(): Pipeline;
  /** Calls back for every trade without rendering, for canvas effects. Returns unsubscribe. */
  onTrade(callback: (trade: Trade) => void): () => void;
  /** "USD" for inverse contracts, the coin for linear ones, such as SOL. */
  amountUnit(symbol: string): string;
}
