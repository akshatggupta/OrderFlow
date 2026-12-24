/** Everything the page knows, and the wiring from NATS messages to it. */

import { create, fromBinary, toBinary } from "@bufbuild/protobuf";
import {
  ActivityReplySchema,
  ActivityRequestSchema,
  AlertTriggeredSchema,
  CandleSchema,
  FeedStatusSchema,
  HistoryReplySchema,
  HistoryRequestSchema,
  type Meta,
  PaperFillSchema,
  PaperPositionSchema,
  QuoteSchema,
  SignalSchema,
  TickerSchema,
  TradeSchema,
} from "../gen/orderflow/v1/orderflow_pb.js";
import { ActivityLog } from "./activity.ts";
import { CandleFeed } from "./candle-feed.ts";
import { type Handler, type Server, stayConnected } from "./client.ts";
import * as convert from "./convert.ts";
import { FeedMonitor } from "./feed.ts";
import { MarketState } from "./market.ts";
import { PipelineMeter } from "./pipeline.ts";
import { retryDelay, sleep } from "./retry.ts";
import { Ring } from "./ring.ts";
import { Frame, Store } from "./store.ts";
import * as subjects from "./subjects.ts";
import {
  type Feed,
  type MarketSymbol,
  type Pipeline,
  SYMBOLS,
  type Timeframe,
  type Trade,
} from "./types.ts";

const EXCHANGE = "deribit";
const TRADES_KEPT = 200;
const HISTORY_CANDLES = 500;
const ACTIVITY_EVENTS = 50;
const STEP_MS: Record<Timeframe, number> = {
  "1s": 1_000,
  "1m": 60_000,
  "5m": 300_000,
  "1h": 3_600_000,
};

const frame = new Frame();
const monitor = new FeedMonitor();
const meter = new PipelineMeter();
const log = new ActivityLog();
const tradeListeners = new Set<(trade: Trade) => void>();
const candleFeeds = new Map<string, CandleFeed>();
let pipelineNow: Pipeline = { messagesPerSecond: 0, latencyP50Ms: null, latencyP99Ms: null };
let server: Server | null = null; // null while there is no connection

export const feed = new Store<Feed>(frame, () => {
  const now = Date.now();
  return {
    state: monitor.state(now),
    rawTrades: monitor.rawTrades,
    testExchange: monitor.testExchange,
    lastLive: monitor.lastLive(now),
  };
});
export const pipeline = new Store(frame, () => pipelineNow);
export const activity = new Store(frame, () => log.activity);
const markets = perSymbol(() => {
  const state = new MarketState();
  return { state, store: new Store(frame, () => state.market) };
});
const trades = perSymbol(() => {
  const ring = new Ring<Trade>(TRADES_KEPT);
  return { ring, store: new Store(frame, () => ring.newestFirst()) };
});

export const marketStore = (symbol: MarketSymbol) => markets[symbol].store;
export const tradeStore = (symbol: MarketSymbol) => trades[symbol].store;

/** Starts loading when first asked for, and is kept up to date from then on. */
export function candleStore(symbol: MarketSymbol, timeframe: Timeframe) {
  const key = candleKey(timeframe, symbol);
  let candles = candleFeeds.get(key);
  if (!candles) {
    candles = new CandleFeed(frame, STEP_MS[timeframe], () => fetchCandles(symbol, timeframe));
    candleFeeds.set(key, candles);
    if (server) void candles.load();
  }
  return candles.store;
}

export function onTrade(callback: (trade: Trade) => void): () => void {
  tradeListeners.add(callback);
  return () => tradeListeners.delete(callback);
}

export function start(): void {
  void stayConnected({ routes, onConnected, onLost });
  // Silence is not an event, so it has to be looked for.
  setInterval(feed.changed.bind(feed), 250);
  document.addEventListener("visibilitychange", () => feed.changed());
  setInterval(() => {
    pipelineNow = meter.tick();
    pipeline.changed();
    void measureRoundTrip();
  }, 1_000);
}

async function measureRoundTrip(): Promise<void> {
  try {
    if (server) meter.onRoundTrip(await server.roundTripMs());
  } catch {
    // The connection was lost. The next second tries again.
  }
}

const routes: Record<string, Handler> = {
  [subjects.ALL_MARKET_DATA]: onMarketData,
  [subjects.feedStatus(EXCHANGE)]: (data) => {
    monitor.onStatus(fromBinary(FeedStatusSchema, data), Date.now());
    feed.changed();
  },
  [subjects.ALL_LIVE_CANDLES]: onCandle,
  [subjects.ALL_CLOSED_CANDLES]: onCandle,
  [subjects.ALL_ALERTS]: (data) =>
    addActivity({ alerts: [convert.toAlert(fromBinary(AlertTriggeredSchema, data))] }),
  [subjects.ALL_SIGNALS]: (data) =>
    addActivity({ signals: [convert.toSignal(fromBinary(SignalSchema, data))] }),
  [subjects.ALL_PAPER]: (data, subject) => {
    const [, kind] = subject.split(".");
    if (kind === "fill") {
      addActivity({ fills: [convert.toFill(fromBinary(PaperFillSchema, data))] });
    } else if (kind === "position") {
      addActivity({ positions: [convert.toPosition(fromBinary(PaperPositionSchema, data))] });
    }
  },
};

function onMarketData(data: Uint8Array, subject: string): void {
  const [, kind, exchange, symbol] = subject.split(".");
  if (exchange !== EXCHANGE || !isShown(symbol)) return;
  let meta: Meta | undefined;
  if (kind === "quote") {
    const quote = fromBinary(QuoteSchema, data);
    markets[symbol].state.onQuote(quote);
    markets[symbol].store.changed();
    meta = quote.meta;
  } else if (kind === "ticker") {
    const ticker = fromBinary(TickerSchema, data);
    markets[symbol].state.onTicker(ticker);
    markets[symbol].store.changed();
    meta = ticker.meta;
  } else if (kind === "trade") {
    const message = fromBinary(TradeSchema, data);
    addTrade(convert.toTrade(symbol, message));
    meta = message.meta;
  }
  if (meta) meter.record(wallClockMs() - convert.nsToMs(meta.recvTsNs));
}

function addTrade(trade: Trade): void {
  trades[trade.symbol].ring.push(trade);
  trades[trade.symbol].store.changed();
  for (const listener of tradeListeners) {
    try {
      listener(trade);
    } catch (error) {
      reportError(error); // a broken effect must not stop the others
    }
  }
}

function onCandle(data: Uint8Array, subject: string): void {
  const [, , interval, exchange, symbol] = subject.split(".");
  if (exchange !== EXCHANGE) return;
  // Only charts that were opened need the message decoded.
  candleFeeds.get(candleKey(interval, symbol))?.onLive(convert.toCandle(fromBinary(CandleSchema, data)));
}

function addActivity(events: Parameters<ActivityLog["add"]>[0]): void {
  log.add(events);
  activity.changed();
}

/** The subscriptions are active by now, so what is fetched here leaves no gap. */
function onConnected(connection: Server): void {
  server = connection;
  monitor.onConnected(Date.now());
  feed.changed();
  for (const symbol of SYMBOLS) {
    void untilDone(connection, () => fetchLastQuote(connection, symbol));
    void untilDone(connection, () => fetchLastTicker(connection, symbol));
  }
  void untilDone(connection, () => fetchActivity(connection));
  for (const candles of candleFeeds.values()) void candles.load();
}

function onLost(): void {
  server = null;
  monitor.onLost();
  feed.changed();
  for (const candles of candleFeeds.values()) candles.cancel();
}

async function fetchLastQuote(connection: Server, symbol: MarketSymbol): Promise<void> {
  const data = await connection.last(subjects.quote(EXCHANGE, symbol));
  if (!data) return;
  markets[symbol].state.onLastQuote(fromBinary(QuoteSchema, data));
  markets[symbol].store.changed();
}

async function fetchLastTicker(connection: Server, symbol: MarketSymbol): Promise<void> {
  const data = await connection.last(subjects.ticker(EXCHANGE, symbol));
  if (!data) return;
  markets[symbol].state.onLastTicker(fromBinary(TickerSchema, data));
  markets[symbol].store.changed();
}

async function fetchActivity(connection: Server): Promise<void> {
  const request = create(ActivityRequestSchema, { limit: ACTIVITY_EVENTS });
  const data = await connection.request(
    subjects.HISTORY_ACTIVITY,
    toBinary(ActivityRequestSchema, request),
  );
  const reply = fromBinary(ActivityReplySchema, data);
  if (reply.error) throw new Error(reply.error);
  addActivity({
    alerts: reply.alerts.map(convert.toAlert),
    signals: reply.signals.map(convert.toSignal),
    fills: reply.fills.map(convert.toFill),
    positions: reply.positions.map(convert.toPosition),
  });
}

async function fetchCandles(symbol: MarketSymbol, interval: Timeframe) {
  if (!server) throw new Error("Not connected");
  const request = create(HistoryRequestSchema, {
    exchange: EXCHANGE,
    symbol,
    interval,
    limit: HISTORY_CANDLES,
  });
  const data = await server.request(
    subjects.HISTORY_CANDLES,
    toBinary(HistoryRequestSchema, request),
  );
  const reply = fromBinary(HistoryReplySchema, data);
  if (reply.error) throw new Error(reply.error);
  return reply.candles.map(convert.toCandle);
}

/** Repeats a request until it works or the connection is lost. */
async function untilDone(connection: Server, work: () => Promise<void>): Promise<void> {
  for (let attempt = 0; server === connection; attempt++) {
    try {
      return await work();
    } catch {
      await sleep(retryDelay(attempt)); // the service or NATS storage is still starting
    }
  }
}

function perSymbol<T>(make: () => T): Record<MarketSymbol, T> {
  return Object.fromEntries(SYMBOLS.map((symbol) => [symbol, make()])) as Record<MarketSymbol, T>;
}

function isShown(symbol: string | undefined): symbol is MarketSymbol {
  return SYMBOLS.includes(symbol as MarketSymbol);
}

function candleKey(interval: string | undefined, symbol: string | undefined): string {
  return `${interval} ${symbol}`;
}

/** Finer than Date.now(), but it stops while the computer sleeps, so the two are compared. */
function wallClockMs(): number {
  const precise = performance.timeOrigin + performance.now();
  const coarse = Date.now();
  return Math.abs(precise - coarse) < 5 ? precise : coarse;
}
