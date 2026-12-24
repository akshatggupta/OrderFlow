import { useEffect, useRef } from "react";

import { fitCanvas } from "../lib/canvas.ts";
import { formatPrice } from "../lib/format.ts";
import { onVisibleFrame } from "../lib/frame.ts";
import { useStill } from "../lib/motion.ts";
import { useLastPrice } from "../lib/price.ts";
import { whenSettled } from "../lib/settled.ts";
import styles from "./journey.module.css";
import { Captions, Labels, Outside, RECEIVERS } from "./parts.tsx";
import { createScene, textOf } from "./scene.ts";
import { StillJourney } from "./StillJourney.tsx";
import { formatClock, journeyAt, MEASURED } from "./timeline.ts";

const SYMBOL = "BTC-PERPETUAL";

/** One price on its way through the system, told by scrolling. */
export function Journey() {
  return useStill() ? <StillJourney /> : <MovingJourney />;
}

function MovingJourney() {
  const section = useRef<HTMLElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const clock = useRef<HTMLSpanElement>(null);

  useEffect(() => {
    if (!section.current || !canvas.current || !clock.current) return;
    const parts = [section.current, canvas.current, clock.current] as const;
    let stop: (() => void) | undefined;
    const cancel = whenSettled(() => {
      stop = followScroll(...parts);
    });
    return () => {
      cancel();
      stop?.();
    };
  }, []);

  return (
    <section
      ref={section}
      className={styles.journey}
      id="journey"
      data-ground="paper"
      data-step="0"
    >
      <div className={styles.pin}>
        <canvas ref={canvas} className={styles.canvas} aria-hidden="true" />
        <p className={`${styles.clock} number`} data-clock aria-hidden="true">
          <span ref={clock}>{formatClock(-MEASURED.network)}</span> <small>ms</small>
        </p>
        <TravellingPrice />
        <Outside />
        <div className={styles.inside}>
          <Captions />
          <Labels />
        </div>
      </div>
    </section>
  );
}

/** Draws the moment that belongs to the scroll position. Returns what stops it. */
function followScroll(
  root: HTMLElement,
  canvas: HTMLCanvasElement,
  clock: HTMLElement,
): (() => void) | undefined {
  const scene = createScene(root, canvas, RECEIVERS.length);
  if (!scene) return;

  let drawn = Number.NaN;
  const update = () => {
    const { top, height } = root.getBoundingClientRect();
    const position = -top / (height - innerHeight);
    if (position === drawn) return;
    drawn = position;
    const moment = journeyAt(position);
    scene.draw(moment);
    clock.textContent = formatClock(moment.time);
  };
  const stopFitting = fitCanvas(
    canvas,
    (size) => {
      scene.resize(size);
      drawn = Number.NaN;
      update();
    },
    textOf(root),
  );
  const stopFrames = onVisibleFrame(root, update);
  return () => {
    stopFitting();
    stopFrames();
  };
}

/** The current price, riding on the cursor of the ruler. */
function TravellingPrice() {
  const { price } = useLastPrice(SYMBOL);
  if (price === null) return null;
  return (
    <p className={`${styles.travelling} number`} aria-hidden="true">
      {formatPrice(SYMBOL, price)}
    </p>
  );
}
