import type { CSSProperties } from "react";

import { usePipeline } from "../data";
import styles from "./journey.module.css";
import { BYTES } from "./pipeline.ts";
import { MEASURED, SLOWEST, TYPICAL, ZOOMED } from "./timeline.ts";

/** Who listens to prices, top to bottom, and what each one sets off next. */
export const RECEIVERS: { name: string; next?: string }[] = [
  { name: "Strategy", next: "signals" },
  { name: "Paper trading", next: "fills" },
  { name: "Alerts", next: "Notifier" },
  { name: "Candles", next: "charts" },
  { name: "Recorder", next: "History" },
  { name: "This page" },
];

const CAPTIONS = [
  {
    title: "Everything OrderFlow does happens in here.",
    text: `This is the same ruler, about ${ZOOMED} times closer. The clock starts when ingestion receives the price.`,
  },
  {
    title: `Packed into about ${BYTES} bytes.`,
    text: `Encoding takes ${MEASURED.encode} ms. Each stroke you see is one byte.`,
  },
  {
    title: "Published once.",
    text: `Handing the message to NATS costs ingestion ${MEASURED.publish} ms. It waits for nobody, so a slow service cannot hold up the next price.`,
  },
  {
    title: "Copied to everyone at the same time.",
    text: "NATS sends a copy to every live subscriber. None of them waits for another.",
  },
  {
    title: `In their hands after about ${TYPICAL}.`,
    text: `That is typical. 99 in 100 arrive within ${SLOWEST}, measured on a development machine with every service running. The recorder and the candles read the stored copy a moment later.`,
  },
] as const;

export function Outside() {
  return (
    <div className={styles.outside} data-outside>
      <h2>First, a price has to get here.</h2>
      <p>
        The exchange is in London. Crossing the internet takes about {MEASURED.network} ms one way,
        and no code can make that shorter. Each stroke is one millisecond.
      </p>
      <p className={styles.sliver}>
        The blue edge is OrderFlow, drawn to scale: <strong>{TYPICAL}</strong>
      </p>
    </div>
  );
}

export function Captions() {
  return (
    <ol className={styles.captions} data-captions>
      {CAPTIONS.map(({ title, text }, i) => (
        <li key={title} data-caption={i + 1}>
          <h3>{title}</h3>
          <p>{text}</p>
          {i === CAPTIONS.length - 1 && <MeasuredHere />}
        </li>
      ))}
    </ol>
  );
}

function MeasuredHere() {
  const { latencyP50Ms, latencyP99Ms } = usePipeline();
  if (latencyP50Ms === null || latencyP99Ms === null) return null;
  return (
    <p className={`${styles.here} number`}>
      In this browser now: {latencyP50Ms.toFixed(1)} ms, p99 {latencyP99Ms.toFixed(1)} ms.
    </p>
  );
}

/** The names in the drawing. The scene puts them in place. */
export function Labels() {
  return (
    <div className={styles.labels}>
      <span className={styles.node} data-node="ingestion">
        Ingestion
      </span>
      <span className={styles.node} data-node="nats">
        NATS
      </span>
      {RECEIVERS.map(({ name, next }, i) => (
        <span
          key={name}
          className={styles.receiver}
          data-node={i}
          data-receiver
          style={{ "--i": i } as CSSProperties}
        >
          {name}
          {next && <small> → {next}</small>}
        </span>
      ))}
    </div>
  );
}
