import { TickMarkType } from "lightweight-charts";

import type { Candle } from "../data/types.ts";
import { formatTime } from "../lib/format.ts";

const DAY = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short" });
const MINUTE = new Intl.DateTimeFormat("en-GB", { timeStyle: "short" });

export const formatDay = (time: number): string => DAY.format(time);

/** A mark on the time axis, as exact as the chart asks for. */
export function formatMark(time: number, type: TickMarkType): string {
  if (type <= TickMarkType.DayOfMonth) return formatDay(time);
  return type === TickMarkType.TimeWithSeconds ? formatTime(time) : MINUTE.format(time);
}

/**
 * True when only the last candle changed or new ones follow it. The chart can then update in place.
 * It refuses to change anything older, which happens when history fills a hole.
 */
export function onlyGrew(before: Candle[], after: Candle[]): boolean {
  const last = before.length - 1;
  return (
    last >= 0 &&
    before[last]?.time === after[last]?.time &&
    before.every((candle, i) => i === last || candle === after[i])
  );
}
