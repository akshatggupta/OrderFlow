import type { Side } from "../data/types.ts";
import { SIDE_NAME } from "./format.ts";
import styles from "./tick.module.css";

/** The mark of a trade: "/" for a buy, "\" for a sell. Readable without colour, and by screen readers. */
export function Tick({ side }: { side: Side }) {
  return (
    <span className={styles.tick} data-side={side}>
      <span className="hidden">{SIDE_NAME[side]}</span>
    </span>
  );
}
