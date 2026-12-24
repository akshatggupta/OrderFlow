import { amountUnit, type Signal } from "../data";
import { coin, formatAmount, formatPrice, formatTime } from "../lib/format.ts";
import { Tick } from "../lib/Tick.tsx";
import styles from "./lists.module.css";
import { Scroll } from "./Panel.tsx";

/** Signals or fills, one per line. */
export function Orders({ label, orders }: { label: string; orders: Signal[] }) {
  return (
    <Scroll label={label}>
      <ul className={`${styles.list} number`}>
        {orders.map(({ id, side, symbol, amount, price, time }) => (
          <li key={id}>
            <Tick side={side} />
            <p>
              <strong>{coin(symbol)}</strong> {formatAmount(amount)} {amountUnit(symbol)} at{" "}
              {formatPrice(symbol, price)}
            </p>
            <time>{formatTime(time)}</time>
          </li>
        ))}
      </ul>
    </Scroll>
  );
}
