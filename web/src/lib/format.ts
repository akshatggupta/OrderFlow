import type { Side } from "../data/types.ts";

const MINUS = "\u2212";

function decimals(min: number, max = min): Intl.NumberFormat {
  return new Intl.NumberFormat("en-US", { minimumFractionDigits: min, maximumFractionDigits: max });
}

const PRICE: Record<string, Intl.NumberFormat> = { BTC: decimals(1), ETH: decimals(2) };
const OTHER_PRICE = decimals(2, 4);
const AMOUNT = decimals(0, 4);
const PERCENT: Record<number, Intl.NumberFormat> = {};
const COIN = decimals(8);
const DOLLARS = decimals(2, 4);
const COMPACT = new Intl.NumberFormat("en-US", { notation: "compact", maximumFractionDigits: 1 });
const TIME = new Intl.DateTimeFormat("en-GB", { timeStyle: "medium" });

/** "BTC" for "BTC-PERPETUAL", "SOL" for "SOL_USDC-PERPETUAL". */
export const coin = (symbol: string): string => symbol.split(/[-_]/, 1)[0] ?? symbol;

export const formatPrice = (symbol: string, price: number): string =>
  (PRICE[coin(symbol)] ?? OTHER_PRICE).format(price);

export const formatAmount = (amount: number): string => AMOUNT.format(amount);

export const formatCompact = (value: number): string => COMPACT.format(value);

export const formatTime = (time: number): string => TIME.format(time);

export const formatTimeMs = (time: number): string =>
  `${formatTime(time)}.${String(Math.floor(time) % 1000).padStart(3, "0")}`;

function signed(value: number, format: Intl.NumberFormat): string {
  const text = format.format(Math.abs(value));
  const isZero = !/[1-9]/.test(text);
  if (isZero) return text;
  return (value < 0 ? MINUS : "+") + text;
}

export const formatSignedAmount = (amount: number): string => signed(amount, AMOUNT);

export const formatPercent = (ratio: number, digits: number): string =>
  `${signed(ratio * 100, (PERCENT[digits] ??= decimals(digits)))}%`;

/** Profit in its own currency. Coins need eight decimals, dollars two. */
export const formatProfit = (value: number, currency: string): string =>
  signed(value, currency.startsWith("USD") ? DOLLARS : COIN);

export const SIDE_NAME: Record<Side, string> = { buy: "Buy", sell: "Sell" };
