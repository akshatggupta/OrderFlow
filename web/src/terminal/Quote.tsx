import type { CSSProperties, ReactNode } from "react";

import { amountUnit, useMarket, type MarketSymbol } from "../data";
import { formatAmount, formatCompact, formatPercent, formatPrice } from "../lib/format.ts";
import styles from "./quote.module.css";

const NONE = "\u2013";

/** The best bid and ask with their sizes, and the slower figures next to them. */
export function Quote({ symbol }: { symbol: MarketSymbol }) {
  const market = useMarket(symbol);
  const { bid, ask, bidSize, askSize } = market;
  const unit = amountUnit(symbol);
  const price = (value: number | null) => (value === null ? NONE : formatPrice(symbol, value));
  const size = (value: number | null) => (value === null ? NONE : `${formatAmount(value)} ${unit}`);
  const largest = Math.max(bidSize ?? 0, askSize ?? 0) || 1;

  return (
    <div className={`${styles.quote} number`}>
      <dl className={styles.book}>
        <Level
          name="Bid"
          side="buy"
          price={price(bid)}
          size={size(bidSize)}
          share={(bidSize ?? 0) / largest}
        />
        <div className={styles.spread}>
          <dt>Spread</dt>
          <dd data-price>{bid === null || ask === null ? NONE : formatPrice(symbol, ask - bid)}</dd>
        </div>
        <Level
          name="Ask"
          side="sell"
          price={price(ask)}
          size={size(askSize)}
          share={(askSize ?? 0) / largest}
        />
      </dl>
      <dl className={styles.facts}>
        <Fact name="Mark">{price(market.mark)}</Fact>
        <Fact name="Index">{price(market.index)}</Fact>
        <Fact name="Funding">
          {market.fundingRate === null ? NONE : formatPercent(market.fundingRate, 4)}
        </Fact>
        <Fact name="24 h volume">
          {market.volume24hUsd === null ? NONE : `$${formatCompact(market.volume24hUsd)}`}
        </Fact>
      </dl>
    </div>
  );
}

interface LevelProps {
  name: string;
  side: "buy" | "sell";
  price: string;
  size: string;
  /** Size compared with the larger side, from 0 to 1. */
  share: number;
}

function Level({ name, side, price, size, share }: LevelProps) {
  return (
    <div className={styles.level} data-side={side} style={{ "--share": share } as CSSProperties}>
      <dt>{name}</dt>
      <dd data-price>{price}</dd>
      <dd className={styles.size} data-price>
        {size}
      </dd>
    </div>
  );
}

function Fact({ name, children }: { name: string; children: ReactNode }) {
  return (
    <div>
      <dt>{name}</dt>
      <dd data-price>{children}</dd>
    </div>
  );
}
