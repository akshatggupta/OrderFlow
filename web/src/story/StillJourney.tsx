import { useEffect, useRef, type ReactNode } from "react";

import { fitCanvas } from "../lib/canvas.ts";
import styles from "./journey.module.css";
import { Captions, Labels, Outside, RECEIVERS } from "./parts.tsx";
import { createScene, textOf } from "./scene.ts";
import { formatClock, journeyAt, type Moment } from "./timeline.ts";

const LEAVING = journeyAt(0);
const DELIVERED = journeyAt(1);

/** The same journey for visitors who want less motion: its first and last moment, and all the text. */
export function StillJourney() {
  return (
    <section className={styles.still} id="journey">
      <StillScene moment={LEAVING}>
        <Outside />
      </StillScene>
      <StillScene moment={DELIVERED}>
        <Labels />
      </StillScene>
      <Captions />
    </section>
  );
}

function StillScene({ moment, children }: { moment: Moment; children: ReactNode }) {
  const root = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    if (!root.current || !canvas.current) return;
    const scene = createScene(root.current, canvas.current, RECEIVERS.length);
    if (!scene) return;
    return fitCanvas(
      canvas.current,
      (size) => {
        scene.resize(size);
        scene.draw(moment);
      },
      textOf(root.current),
    );
  }, [moment]);

  return (
    <div ref={root} className={styles.scene} data-ground="paper">
      <canvas ref={canvas} className={styles.canvas} aria-hidden="true" />
      <p className={`${styles.clock} number`} data-clock>
        {formatClock(moment.time)} <small>ms</small>
      </p>
      {children}
    </div>
  );
}
