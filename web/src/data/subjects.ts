/**
 * Every NATS subject the site uses. Mirrors `orderflow.common.subjects`: change both together.
 * No other module writes a subject by hand.
 */

export const ALL_MARKET_DATA = "marketdata.>";
export const ALL_LIVE_CANDLES = "candles.live.>";
export const ALL_CLOSED_CANDLES = "candles.closed.>";
export const ALL_ALERTS = "alerts.triggered.>";
export const ALL_SIGNALS = "signals.>";
export const ALL_PAPER = "paper.>";

// Request and reply
export const HISTORY_CANDLES = "api.history.candles";
export const HISTORY_ACTIVITY = "api.history.activity";

/** The JetStream stream that keeps market data. */
export const MARKET_DATA_STREAM = "MARKETDATA";

export const quote = (exchange: string, symbol: string) => `marketdata.quote.${exchange}.${symbol}`;
export const ticker = (exchange: string, symbol: string) =>
  `marketdata.ticker.${exchange}.${symbol}`;
export const feedStatus = (exchange: string) => `status.feed.${exchange}`;
