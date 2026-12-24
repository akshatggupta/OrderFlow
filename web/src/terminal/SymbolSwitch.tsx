import { SYMBOLS, type MarketSymbol } from "../data";
import { coin, formatPrice } from "../lib/format.ts";
import { useLastPrice } from "../lib/price.ts";
import { Tick } from "../lib/Tick.tsx";
import { Choice } from "./Choice.tsx";
import styles from "./symbols.module.css";

interface Props {
  symbol: MarketSymbol;
  onChange: (symbol: MarketSymbol) => void;
}

export function SymbolSwitch({ symbol, onChange }: Props) {
  return (
    <Choice
      label="Market"
      options={SYMBOLS}
      value={symbol}
      onChange={onChange}
      className={styles.symbols}
    >
      {(option) => <SymbolPrice symbol={option} />}
    </Choice>
  );
}

function SymbolPrice({ symbol }: { symbol: MarketSymbol }) {
  const { price, trade } = useLastPrice(symbol);
  return (
    <>
      <span className={styles.name}>{coin(symbol)}</span>
      <span className={`${styles.price} number`} data-price>
        {price === null ? "\u2013" : formatPrice(symbol, price)}
        {trade && <Tick side={trade.side} />}
      </span>
    </>
  );
}
