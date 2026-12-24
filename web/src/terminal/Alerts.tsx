import { useActivity, type Alert } from "../data";
import { coin, formatPercent, formatPrice, formatTime } from "../lib/format.ts";
import styles from "./lists.module.css";
import { Empty, Panel, Scroll } from "./Panel.tsx";

export function Alerts() {
  const { alerts } = useActivity();
  return (
    <Panel title="Alerts" area="alerts">
      {alerts.length === 0 ? (
        <Empty>No alerts. They appear when a price breaks one of your rules.</Empty>
      ) : (
        <Scroll label="Latest alerts">
          <ul className={`${styles.list} number`}>
            {alerts.map((alert) => (
              <li key={alert.id} className={styles.alert}>
                <p>
                  <strong>{coin(alert.symbol)}</strong> {describe(alert)}
                </p>
                <time>{formatTime(alert.time)}</time>
              </li>
            ))}
          </ul>
        </Scroll>
      )}
    </Panel>
  );
}

function describe({ kind, symbol, value, threshold }: Alert): string {
  const price = (amount: number) => formatPrice(symbol, amount);
  switch (kind) {
    case "price_above":
      return `at ${price(value)}, above ${price(threshold)}`;
    case "price_below":
      return `at ${price(value)}, below ${price(threshold)}`;
    case "spread_above":
      return `spread ${price(value)}, above ${price(threshold)}`;
    case "pct_move":
      return `moved ${formatPercent(value / 100, 2)}, limit ${threshold}%`;
  }
}
