import { useEffect, useRef, useState } from "react";

import { useStill } from "../lib/motion.ts";
import { FigureCanvas } from "./FigureCanvas.tsx";
import type { FigureName } from "./figures.ts";
import styles from "./services.module.css";

interface Service {
  figure: FigureName;
  name: string;
  text: string;
  reads: string;
  gives: string;
}

const SERVICES: Service[] = [
  {
    figure: "strategy",
    name: "Strategy",
    text: "Compares the size waiting to buy with the size waiting to sell and turns it into signals. It is here to prove the pipeline works, not to make money.",
    reads: "Quotes and trades, live",
    gives: "Signals",
  },
  {
    figure: "alerts",
    name: "Alerts",
    text: "Checks every price against your rules in memory: above, below, spread too wide, or moved too far.",
    reads: "Quotes, live",
    gives: "Alerts",
  },
  {
    figure: "candles",
    name: "Candles",
    text: "Builds candles of 1 second, 1 minute, 5 minutes and 1 hour from trades, by the time of the exchange.",
    reads: "Stored trades",
    gives: "Candles",
  },
  {
    figure: "recorder",
    name: "Recorder",
    text: "Saves everything to the database in batches. After a restart it continues with the message it stopped at.",
    reads: "Every stored message",
    gives: "Rows in TimescaleDB",
  },
  {
    figure: "history",
    name: "History",
    text: "Answers questions about the past, so this page never touches the database.",
    reads: "The database",
    gives: "Older candles and events",
  },
  {
    figure: "notifier",
    name: "Notifier",
    text: "Sends each alert to Telegram. If Telegram does not answer, it waits and tries again.",
    reads: "Stored alerts",
    gives: "Messages on your phone",
  },
  {
    figure: "paper",
    name: "Paper trading",
    text: "Fills signals at the next price from the exchange, after a delay and with fees. The money is not real.",
    reads: "Stored signals, live quotes",
    gives: "Fills, positions, profit and loss",
  },
];

export function Services() {
  const list = useRef<HTMLOListElement>(null);
  const [active, setActive] = useState(0);
  const still = useStill();

  useEffect(() => {
    if (!list.current) return;
    const rows = [...list.current.children];
    // A row is active while it crosses one line on the screen, so there is only one at a time.
    // On phones the figure covers the top, so the line is lower.
    const line = matchMedia("(max-width: 899px)").matches ? 74 : 55;
    const observer = new IntersectionObserver(
      (entries) => {
        const entry = entries.find((e) => e.isIntersecting);
        if (entry) setActive(rows.indexOf(entry.target));
      },
      { rootMargin: `-${line}% 0px -${99.9 - line}% 0px` },
    );
    for (const row of rows) observer.observe(row);
    return () => observer.disconnect();
  }, []);

  return (
    <section className={styles.services} id="services" data-ground="field">
      <h2 className={styles.title}>Seven services listen. Stop one, and the others carry on.</h2>
      <div className={styles.columns}>
        <ol className={styles.list} ref={list}>
          {SERVICES.map((service, i) => (
            <li key={service.name} data-active={i === active || undefined}>
              <h3>{service.name}</h3>
              <div className={styles.about}>
                <p>{service.text}</p>
                <dl>
                  <dt>Reads</dt>
                  <dd>{service.reads}</dd>
                  <dt>Gives</dt>
                  <dd>{service.gives}</dd>
                </dl>
              </div>
              {still && <FigureCanvas name={service.figure} className={styles.stillFigure} />}
            </li>
          ))}
        </ol>
        {!still && (
          <FigureCanvas name={SERVICES[active]?.figure ?? "strategy"} className={styles.figure} />
        )}
      </div>
    </section>
  );
}
