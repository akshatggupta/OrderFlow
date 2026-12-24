import { useEffect, useState } from "react";

import { useFeed, type FeedState } from "../data";
import { formatTime } from "./format.ts";
import styles from "./feedWarning.module.css";

const TEXT: Record<Exclude<FeedState, "live">, { title: string; detail: string }> = {
  connecting: { title: "Connecting", detail: "Prices appear as soon as the feed answers." },
  stale: {
    title: "Prices are stale",
    detail: "The exchange feed has stopped. Do not rely on any price here.",
  },
  offline: {
    title: "Offline",
    detail: "The connection to OrderFlow was lost. Every price here is old.",
  },
};

/** Says, in the one colour nothing else uses, that the prices on screen are not current. */
export function FeedWarning() {
  const { state } = useFeed();
  const [since, setSince] = useState(Date.now);
  useEffect(() => setSince(Date.now()), [state]);

  if (state === "live") return null;
  const { title, detail } = TEXT[state];
  return (
    <div
      className={styles.warning}
      data-state={state}
      role={state === "connecting" ? "status" : "alert"}
    >
      <strong>{title}</strong>
      <span>{detail}</span>
      {state !== "connecting" && <span className="number">Since {formatTime(since)}</span>}
    </div>
  );
}
