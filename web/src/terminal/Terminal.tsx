import { useState } from "react";

import { useFeed, type MarketSymbol } from "../data";
import { FeedWarning } from "../lib/FeedWarning.tsx";
import { Alerts } from "./Alerts.tsx";
import { ChartPanel } from "./ChartPanel.tsx";
import { Fills } from "./Fills.tsx";
import { Positions } from "./Positions.tsx";
import { Quote } from "./Quote.tsx";
import { Signals } from "./Signals.tsx";
import { SymbolSwitch } from "./SymbolSwitch.tsx";
import { Tape } from "./Tape.tsx";
import styles from "./terminal.module.css";

export function Terminal() {
  const [symbol, setSymbol] = useState<MarketSymbol>("BTC-PERPETUAL");
  const { state } = useFeed();
  return (
    <section
      className={styles.terminal}
      id="terminal"
      data-ground="terminal"
      data-feed={state}
      aria-label="Live terminal"
    >
      <div className={styles.warning}>
        <FeedWarning />
      </div>
      <div className={styles.grid}>
        <SymbolSwitch symbol={symbol} onChange={setSymbol} />
        <Quote symbol={symbol} />
        <ChartPanel symbol={symbol} />
        <Tape symbol={symbol} />
        <Positions />
        <Fills />
        <Signals />
        <Alerts />
      </div>
    </section>
  );
}
