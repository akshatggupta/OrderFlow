import { useCallback, useEffect, useState } from "react";

import { amountUnit, useFeed, useTrades, type MarketSymbol } from "../data";
import { Boundary } from "../lib/Boundary.tsx";
import { formatAmount, formatPrice, SIDE_NAME } from "../lib/format.ts";
import { FeedWarning } from "../lib/FeedWarning.tsx";
import { useStill } from "../lib/motion.ts";
import { useLastPrice } from "../lib/price.ts";
import { settle, whenSettled } from "../lib/settled.ts";
import { Tick } from "../lib/Tick.tsx";
import { TYPICAL } from "../story/timeline.ts";
import styles from "./hero.module.css";
import { PriceDigits } from "./PriceDigits.tsx";
import { TickCanvas } from "./TickCanvas.tsx";

const SYMBOL: MarketSymbol = "BTC-PERPETUAL";

export function Hero() {
  const still = useStill();
  const [field, setField] = useState<"waiting" | "live" | "plain">("waiting");
  useEffect(() => whenSettled(() => setField("live")), []);
  const onPlain = useCallback(() => setField("plain"), []);
  return (
    <section className={styles.hero} id="top" data-ground="paper">
      {field === "live" && (
        <Boundary fallback={null} onError={onPlain}>
          <TickCanvas still={still} onPlain={onPlain} />
        </Boundary>
      )}
      {field === "plain" && <div className={`${styles.field} ${styles.pattern}`} />}
      <LivePrice />
      <div className={styles.foot}>
        <h1 className={styles.title} data-quiet>
          Every price is published once. Live services have it in about {TYPICAL}.
        </h1>
        <Legend waves={!still && field !== "plain"} />
      </div>
    </section>
  );
}

function LivePrice() {
  const { state } = useFeed();
  const { price, trade } = useLastPrice(SYMBOL);
  const hasPrice = price !== null;
  useEffect(() => {
    if (hasPrice) settle();
  }, [hasPrice]);

  return (
    <div className={styles.price} data-feed={state}>
      <p className={styles.label} data-quiet>
        <strong>Bitcoin perpetual</strong>{" "}
        {price === null ? "" : trade ? "last trade, in dollars" : "mark price, in dollars"}
      </p>
      <PriceDigits text={price === null ? null : formatPrice(SYMBOL, price)} side={trade?.side} />
      <div className={styles.warning}>
        <FeedWarning />
      </div>
    </div>
  );
}

function Legend({ waves }: { waves: boolean }) {
  const trade = useTrades(SYMBOL, 1)[0];
  return (
    <div className={styles.legend} data-quiet>
      {waves && (
        <>
          <p>
            <Tick side="buy" /> Buys come in from the left.
          </p>
          <p>
            <Tick side="sell" /> Sells come in from the right.
          </p>
          <p>Each wave is a trade on Deribit. A bigger trade makes a stronger wave.</p>
        </>
      )}
      <p className={`${styles.last} number`}>
        {trade
          ? `Last trade: ${SIDE_NAME[trade.side].toLowerCase()} ${formatAmount(trade.amount)} ${amountUnit(SYMBOL)} at ${formatPrice(SYMBOL, trade.price)}`
          : "Waiting for the first trade."}
      </p>
    </div>
  );
}
