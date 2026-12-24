import { memo, type CSSProperties } from "react";

import { amountUnit, useTrades, type MarketSymbol, type Trade } from "../data";
import { formatAmount, formatPrice, formatTimeMs } from "../lib/format.ts";
import { clamp } from "../lib/math.ts";
import { Tick } from "../lib/Tick.tsx";
import { Empty, Panel, Scroll } from "./Panel.tsx";
import styles from "./tape.module.css";

const ROWS = 60;

export function Tape({ symbol }: { symbol: MarketSymbol }) {
  const trades = useTrades(symbol, ROWS);
  const largest = trades.reduce((max, trade) => Math.max(max, trade.amount), 1);
  return (
    <Panel title="Trades" area="tape" note={`Size in ${amountUnit(symbol)}`}>
      {trades.length === 0 ? (
        <Empty>Nothing yet. Each trade shows up here the moment it arrives.</Empty>
      ) : (
        <Scroll label="Latest trades">
          <ul className={`${styles.tape} number`}>
            {trades.map((trade) => (
              <Row
                key={trade.id}
                trade={trade}
                share={clamp(Math.sqrt(trade.amount / largest), 0.01)}
              />
            ))}
          </ul>
        </Scroll>
      )}
    </Panel>
  );
}

const Row = memo(function Row({ trade, share }: { trade: Trade; share: number }) {
  return (
    <li data-side={trade.side} style={{ "--share": share } as CSSProperties}>
      <Tick side={trade.side} />
      <span className={styles.price} data-price>
        {formatPrice(trade.symbol, trade.price)}
      </span>
      <span className={styles.amount}>{formatAmount(trade.amount)}</span>
      <time>{formatTimeMs(trade.time)}</time>
    </li>
  );
});
