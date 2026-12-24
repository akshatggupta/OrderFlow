import { useEffect, useState } from "react";

import { useFeed, usePipeline, type FeedState } from "../data";
import { Logo } from "./Logo.tsx";
import styles from "./bar.module.css";

type Ground = "paper" | "field" | "terminal";

const FEED_NAME: Record<FeedState, string> = {
  connecting: "Connecting",
  live: "Live",
  stale: "Stale prices",
  offline: "Offline",
};

/** Stays on top. In the story it is see-through; over the terminal it becomes the health bar. */
export function Bar() {
  const ground = useGround();
  return (
    <header className={styles.bar} data-ground={ground}>
      <div className={styles.start} data-quiet>
        <a className={styles.logo} href="#top" aria-label="OrderFlow, back to the start">
          <Logo />
          <span>OrderFlow</span>
        </a>
        <FeedStatus />
      </div>
      {ground === "terminal" ? (
        <Health />
      ) : (
        <a className={styles.open} href="#terminal">
          Open the terminal
        </a>
      )}
    </header>
  );
}

/** What is under the bar. Each section says so in its data-ground attribute. */
function useGround(): Ground {
  const [ground, setGround] = useState<Ground>("paper");
  useEffect(() => {
    const sections = [...document.querySelectorAll<HTMLElement>("[data-ground]:not(header)")];
    const update = () => {
      const under = sections.findLast((section) => section.getBoundingClientRect().top <= 26);
      setGround((under?.dataset.ground as Ground | undefined) ?? "paper");
    };
    // The journey changes its ground while it is on screen.
    const observer = new MutationObserver(update);
    for (const section of sections) observer.observe(section, { attributeFilter: ["data-ground"] });
    addEventListener("scroll", update, { passive: true });
    update();
    return () => {
      observer.disconnect();
      removeEventListener("scroll", update);
    };
  }, []);
  return ground;
}

function FeedStatus() {
  const { state } = useFeed();
  return (
    <p className={styles.feed} data-state={state} role="status">
      {FEED_NAME[state]}
    </p>
  );
}

function Health() {
  const { messagesPerSecond, latencyP50Ms, latencyP99Ms } = usePipeline();
  const { rawTrades, state } = useFeed();
  return (
    <dl className={`${styles.health} number`}>
      <div>
        <dt>Messages</dt>
        <dd>{messagesPerSecond.toFixed(0)}/s</dd>
      </div>
      <Latency name="Typical delay" value={latencyP50Ms} />
      <Latency name="p99" value={latencyP99Ms} />
      <div className={styles.trades}>
        <dt>Trades</dt>
        <dd>{state !== "live" ? "\u2013" : rawTrades ? "as they happen" : "in 100 ms batches"}</dd>
      </div>
    </dl>
  );
}

function Latency({ name, value }: { name: string; value: number | null }) {
  return (
    <div title="From ingestion receiving a message to this page receiving it. Only correct when both run on one machine.">
      <dt>{name}</dt>
      <dd>{value === null ? "\u2013" : `${value.toFixed(1)} ms`}</dd>
    </div>
  );
}
