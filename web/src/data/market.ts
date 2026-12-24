import type { Quote, Ticker } from "../gen/orderflow/v1/orderflow_pb.js";
import { priceOrNull } from "./convert.ts";
import type { Market } from "./types.ts";

/** Best prices and statistics of one symbol. */
export class MarketState {
  market: Market = {
    bid: null,
    bidSize: null,
    ask: null,
    askSize: null,
    mark: null,
    index: null,
    fundingRate: null,
    volume24hUsd: null,
  };
  #quoteNs = 0n;
  #tickerNs = 0n;

  onQuote(quote: Quote): void {
    this.#quoteNs = quote.meta?.recvTsNs ?? 0n;
    this.market = {
      ...this.market,
      bid: priceOrNull(quote.bidPx),
      bidSize: quote.bidSz,
      ask: priceOrNull(quote.askPx),
      askSize: quote.askSz,
    };
  }

  onTicker(ticker: Ticker): void {
    this.#tickerNs = ticker.meta?.recvTsNs ?? 0n;
    this.market = {
      ...this.market,
      mark: priceOrNull(ticker.markPrice),
      index: priceOrNull(ticker.indexPrice),
      fundingRate: ticker.currentFunding,
      volume24hUsd: ticker.volume24hUsd,
    };
  }

  /** The stored value, fetched after subscribing. A live one may have arrived first. */
  onLastQuote(quote: Quote): void {
    if ((quote.meta?.recvTsNs ?? 0n) > this.#quoteNs) this.onQuote(quote);
  }

  onLastTicker(ticker: Ticker): void {
    if ((ticker.meta?.recvTsNs ?? 0n) > this.#tickerNs) this.onTicker(ticker);
  }
}
