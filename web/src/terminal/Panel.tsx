import type { ReactNode } from "react";

import styles from "./panel.module.css";

interface Props {
  title: string;
  /** Where it goes in the terminal grid. */
  area: string;
  note?: ReactNode;
  children: ReactNode;
}

export function Panel({ title, area, note, children }: Props) {
  return (
    <section className={styles.panel} style={{ gridArea: area }} aria-label={title}>
      <header>
        <h3>{title}</h3>
        {note}
      </header>
      {children}
    </section>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return <p className={styles.empty}>{children}</p>;
}

/** A box that scrolls by itself and can be reached with the keyboard. */
export function Scroll({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className={styles.scroll} role="region" aria-label={label} tabIndex={0}>
      {children}
    </div>
  );
}
