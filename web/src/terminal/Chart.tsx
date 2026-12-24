import {
  CandlestickSeries,
  createChart,
  HistogramSeries,
  LineStyle,
  type CandlestickData,
  type HistogramData,
  type IChartApi,
  type ISeriesApi,
  type UTCTimestamp,
} from "lightweight-charts";
import { useEffect, useRef } from "react";

import type { Candle, MarketSymbol, Timeframe } from "../data";
import { token } from "../lib/canvas.ts";
import { coin, formatPrice, formatTime } from "../lib/format.ts";
import styles from "./chart.module.css";

/** Room for one candle, in pixels, before anyone zooms. */
const CANDLE_WIDTH = 9;

interface Props {
  symbol: MarketSymbol;
  timeframe: Timeframe;
  candles: Candle[];
}

interface Drawing {
  chart: IChartApi;
  prices: ISeriesApi<"Candlestick">;
  volumes: ISeriesApi<"Histogram">;
  rising: string;
  falling: string;
}

const seconds = (candle: Candle) => (candle.time / 1000) as UTCTimestamp;

const DAY = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short" });
const MINUTE = new Intl.DateTimeFormat("en-GB", { timeStyle: "short" });

function create(box: HTMLElement, symbol: MarketSymbol, timeframe: Timeframe): Drawing {
  const buy = token("--buy");
  const sell = token("--sell-bright");
  const rule = token("--rule");
  const ink = token("--ink");
  const chart = createChart(box, {
    autoSize: true,
    layout: {
      background: { color: "transparent" },
      textColor: token("--ink-soft"),
      fontFamily: "Archivo, sans-serif",
      fontSize: 13,
      attributionLogo: false, // the footer names and links TradingView
    },
    grid: { vertLines: { visible: false }, horzLines: { color: rule, style: LineStyle.Dotted } },
    crosshair: {
      vertLine: { color: ink, labelBackgroundColor: ink },
      horzLine: { color: ink, labelBackgroundColor: ink },
    },
    rightPriceScale: { borderVisible: false, scaleMargins: { top: 0.08, bottom: 0.24 } },
    timeScale: {
      borderColor: rule,
      timeVisible: true,
      secondsVisible: timeframe === "1s",
      rightOffset: 4,
      tickMarkFormatter: (time: number) => (timeframe === "1h" ? DAY : MINUTE).format(time * 1000),
    },
    localization: {
      priceFormatter: (price: number) => formatPrice(symbol, price),
      timeFormatter: (time: number) => `${DAY.format(time * 1000)} ${formatTime(time * 1000)}`,
    },
    // The wheel always scrolls the page. Zoom with the buttons, a pinch, or by dragging the time axis.
    handleScroll: { mouseWheel: false, vertTouchDrag: false },
    handleScale: { mouseWheel: false },
  });
  const prices = chart.addSeries(CandlestickSeries, {
    upColor: token("--paper"),
    borderUpColor: buy,
    wickUpColor: buy,
    downColor: sell,
    borderDownColor: sell,
    wickDownColor: sell,
    priceLineColor: ink,
  });
  const volumes = chart.addSeries(HistogramSeries, {
    priceScaleId: "volume",
    priceFormat: { type: "volume" },
    lastValueVisible: false,
    priceLineVisible: false,
  });
  volumes.priceScale().applyOptions({ scaleMargins: { top: 0.84, bottom: 0 } });
  return { chart, prices, volumes, rising: `${buy}40`, falling: `${sell}66` };
}

const toPrice = (candle: Candle): CandlestickData<UTCTimestamp> => ({
  time: seconds(candle),
  open: candle.open,
  high: candle.high,
  low: candle.low,
  close: candle.close,
});

const toVolume = (candle: Candle, { rising, falling }: Drawing): HistogramData<UTCTimestamp> => ({
  time: seconds(candle),
  value: candle.volume,
  color: candle.close >= candle.open ? rising : falling,
});

/** True when the only difference is at the end, which is the case for nearly every update. */
function onlyGrew(before: Candle[], after: Candle[]): boolean {
  const added = after.length - before.length;
  return before.length > 0 && before[0]?.time === after[0]?.time && (added === 0 || added === 1);
}

export default function Chart({ symbol, timeframe, candles }: Props) {
  const box = useRef<HTMLDivElement>(null);
  const drawing = useRef<Drawing | null>(null);
  const shown = useRef<Candle[]>([]);

  useEffect(() => {
    if (!box.current) return;
    const created = create(box.current, symbol, timeframe);
    drawing.current = created;
    return () => {
      created.chart.remove();
      drawing.current = null;
      shown.current = [];
    };
  }, [symbol, timeframe]);

  useEffect(() => {
    const current = drawing.current;
    if (!current) return;
    const { chart, prices, volumes } = current;
    const before = shown.current;
    if (onlyGrew(before, candles)) {
      for (const candle of candles.slice(before.length - 1)) {
        prices.update(toPrice(candle));
        volumes.update(toVolume(candle, current));
      }
    } else {
      prices.setData(candles.map(toPrice));
      volumes.setData(candles.map((candle) => toVolume(candle, current)));
      if (before.length === 0) {
        const visible = chart.timeScale().width() / CANDLE_WIDTH;
        chart
          .timeScale()
          .setVisibleLogicalRange({ from: candles.length - visible, to: candles.length + 4 });
      }
    }
    shown.current = candles;
  }, [candles, symbol, timeframe]);

  const zoom = (factor: number) => {
    const scale = drawing.current?.chart.timeScale();
    const range = scale?.getVisibleLogicalRange();
    if (scale && range)
      scale.setVisibleLogicalRange({
        from: range.to - (range.to - range.from) * factor,
        to: range.to,
      });
  };

  const last = candles.at(-1);
  return (
    <>
      <div
        ref={box}
        className={styles.box}
        role="img"
        aria-label={
          last &&
          `${coin(symbol)} candles of ${timeframe}. The last one closed at ${formatPrice(symbol, last.close)}.`
        }
      />
      <div className={styles.zoom}>
        <button type="button" onClick={() => zoom(1.5)} aria-label="Show more candles">
          {"\u2212"}
        </button>
        <button type="button" onClick={() => zoom(1 / 1.5)} aria-label="Show fewer candles">
          +
        </button>
      </div>
    </>
  );
}
