import { useMarket, useTrades, type MarketSymbol } from "../data";
import { choosePrice, type LastPrice } from "./lastPrice.ts";

/** The price to show as the current one. The mark price changes all the time, so this stays fresh. */
export function useLastPrice(symbol: MarketSymbol): LastPrice {
  const trade = useTrades(symbol, 1)[0];
  const { mark } = useMarket(symbol);
  return choosePrice(trade, mark, Date.now());
}
