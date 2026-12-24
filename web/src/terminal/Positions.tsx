import { amountUnit, useActivity } from "../data";
import { coin, formatPrice, formatProfit, formatSignedAmount } from "../lib/format.ts";
import styles from "./lists.module.css";
import { Empty, Panel, Scroll } from "./Panel.tsx";

/** Each row has its own currency, so there is no total on purpose. */
export function Positions() {
  const { positions } = useActivity();
  return (
    <Panel title="Paper positions" area="positions" note="Simulated. No real money.">
      {positions.length === 0 ? (
        <Empty>No positions yet. The first one opens when a signal is filled.</Empty>
      ) : (
        <Scroll label="Paper positions">
          <table className={`${styles.table} number`}>
            <thead>
              <tr>
                <th>Size</th>
                <th>Entry</th>
                <th>Open P&amp;L</th>
                <th>Closed P&amp;L</th>
              </tr>
            </thead>
            <tbody>
              {positions.map(
                ({ strategy, symbol, amount, avgPrice, unrealizedPnl, realizedPnl, currency }) => (
                  <tr key={`${strategy} ${symbol}`} title={`Strategy: ${strategy}`}>
                    <th scope="row">
                      {coin(symbol)}{" "}
                      <small>
                        {amount === 0
                          ? "none"
                          : `${formatSignedAmount(amount)} ${amountUnit(symbol)}`}
                      </small>
                    </th>
                    <td>{amount === 0 ? "\u2013" : formatPrice(symbol, avgPrice)}</td>
                    <Profit value={unrealizedPnl} currency={currency} />
                    <Profit value={realizedPnl} currency={currency} />
                  </tr>
                ),
              )}
            </tbody>
          </table>
        </Scroll>
      )}
    </Panel>
  );
}

function Profit({ value, currency }: { value: number | null; currency: string }) {
  if (value === null) return <td>{"\u2013"}</td>;
  const text = formatProfit(value, currency);
  return (
    <td>
      <span data-sign={text.startsWith("+") ? "gain" : /^\d/.test(text) ? undefined : "loss"}>
        {text}
      </span>{" "}
      <small>{currency}</small>
    </td>
  );
}
