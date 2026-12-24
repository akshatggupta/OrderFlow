import styles from "./footer.module.css";

export function Footer() {
  return (
    <footer className={styles.footer}>
      <p>Market data from Deribit. Paper trading uses no real money, and nothing here is advice.</p>
      <p>
        Charts by TradingView Lightweight Charts™, © 2025{" "}
        <a href="https://www.tradingview.com/">TradingView, Inc.</a>
      </p>
      <p>
        <a href="#top">Back to the start</a>
      </p>
    </footer>
  );
}
