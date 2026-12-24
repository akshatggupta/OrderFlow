import { lazy, Suspense, useRef, useState } from "react";

import { amountUnit, TIMEFRAMES, useCandles, type MarketSymbol, type Timeframe } from "../data";
import { Boundary } from "../lib/Boundary.tsx";
import { useNear } from "../lib/near.ts";
import { Choice } from "./Choice.tsx";
import styles from "./chart.module.css";
import { Empty, Panel } from "./Panel.tsx";

/** The chart library is the largest part of the page and nobody sees it at first. */
const Chart = lazy(() => import("./Chart.tsx"));

export function ChartPanel({ symbol }: { symbol: MarketSymbol }) {
  const [timeframe, setTimeframe] = useState<Timeframe>("1m");
  const box = useRef<HTMLDivElement>(null);
  const near = useNear(box);
  const { candles, loading, error } = useCandles(symbol, timeframe);
  return (
    <Panel
      title="Candles"
      area="chart"
      note={
        <>
          <Choice
            label="Candle length"
            options={TIMEFRAMES}
            value={timeframe}
            onChange={setTimeframe}
            className={styles.timeframes}
          >
            {(option) => option}
          </Choice>
          <span className={styles.note}>
            Volume in {amountUnit(symbol)}. Hollow candles rise, filled ones fall.
          </span>
          {error && <span className={styles.error}>{error}</span>}
        </>
      }
    >
      <div ref={box} className={styles.chart}>
        {near && candles.length > 0 ? (
          <Boundary fallback={<Empty>The chart could not be loaded. Reload the page.</Empty>}>
            <Suspense>
              <Chart
                key={`${symbol} ${timeframe}`}
                symbol={symbol}
                timeframe={timeframe}
                candles={candles}
              />
            </Suspense>
          </Boundary>
        ) : (
          <Empty>
            {loading || candles.length > 0
              ? "Loading candles."
              : "No candles yet. The first one appears with the next trade."}
          </Empty>
        )}
      </div>
    </Panel>
  );
}
