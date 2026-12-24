import { useMemo, useSyncExternalStore } from "react";
import * as live from "./live.ts";
import type { Store } from "./store.ts";
import type { DataHooks } from "./types.ts";

export * from "./types.ts";

live.start();
// In development, an edited data layer needs a new page: this one already has a connection.
import.meta.hot?.accept(() => location.reload());

function useStore<T extends object>(store: Store<T>): T {
  return useSyncExternalStore(store.subscribe, store.snapshot);
}

export const useFeed: DataHooks["useFeed"] = () => useStore(live.feed);

export const useMarket: DataHooks["useMarket"] = (symbol) => useStore(live.marketStore(symbol));

/** Up to 200 trades are kept per symbol. */
export const useTrades: DataHooks["useTrades"] = (symbol, limit) => {
  const trades = useStore(live.tradeStore(symbol));
  return useMemo(() => trades.slice(0, limit), [trades, limit]);
};

export const useCandles: DataHooks["useCandles"] = (symbol, timeframe) =>
  useStore(live.candleStore(symbol, timeframe));

export const useActivity: DataHooks["useActivity"] = () => useStore(live.activity);

export const usePipeline: DataHooks["usePipeline"] = () => useStore(live.pipeline);

export const onTrade: DataHooks["onTrade"] = live.onTrade;

/** Deribit's linear contracts name both coins, as in SOL_USDC. The inverse ones count dollars. */
export const amountUnit: DataHooks["amountUnit"] = (symbol) =>
  symbol.includes("_") ? symbol.slice(0, symbol.indexOf("_")) : "USD";
