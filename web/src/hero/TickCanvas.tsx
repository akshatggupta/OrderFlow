import { useEffect, useRef } from "react";

import { amountUnit, onTrade, type Trade } from "../data";
import { type CanvasSize, fitCanvas, token } from "../lib/canvas.ts";
import { onVisibleFrame } from "../lib/frame.ts";
import { Pace, QUALITIES, type Verdict } from "../lib/pace.ts";
import { createTickField, type Rect, type TickField } from "./field.ts";
import styles from "./hero.module.css";
import { toWaves } from "./waves.ts";

/** More trades than this in one frame only happen after a hidden tab wakes up. */
const MAX_PENDING = 64;

const dollars = (trade: Trade) =>
  amountUnit(trade.symbol) === "USD" ? trade.amount : trade.amount * trade.price;

function quietAreas(canvas: HTMLCanvasElement): Rect[] {
  const origin = canvas.getBoundingClientRect();
  return [...document.querySelectorAll("[data-quiet]")].map((element) => {
    const box = element.getBoundingClientRect();
    return {
      left: box.left - origin.left,
      top: box.top - origin.top,
      right: box.right - origin.left,
      bottom: box.bottom - origin.top,
    };
  });
}

interface Props {
  still: boolean;
  /** This computer cannot draw the field, or not fast enough. */
  onPlain: () => void;
}

/** The live field behind the hero. Every wave is a trade. */
export function TickCanvas({ still, onPlain }: Props) {
  const ref = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    const canvas = ref.current;
    if (!canvas) return;
    const field = createTickField(canvas, {
      ink: token("--ink"),
      buy: token("--buy"),
      sell: token("--sell-bright"),
    });
    if (!field) {
      onPlain();
      return;
    }

    let size: CanvasSize = { width: 0, height: 0, ratio: 1 };
    let quality = 0;
    let arrangedAt = 0;
    const arrange = () => {
      arrangedAt = scrollY;
      const ratio = size.ratio * (QUALITIES[quality]?.scale ?? 1);
      canvas.width = Math.round(size.width * ratio);
      canvas.height = Math.round(size.height * ratio);
      field.resize({ ...size, ratio }, quietAreas(canvas));
      field.draw(performance.now() / 1000);
    };
    const stopFitting = fitCanvas(canvas, (next) => {
      size = next;
      arrange();
    });
    // A warning or a longer price moves the text that the field must stay clear of.
    const text = new ResizeObserver(arrange);
    for (const element of canvas.parentElement?.children ?? []) text.observe(element);
    // Text moves against the field while the page scrolls, so what was measured then is wrong here.
    let backAtTop = 0;
    const onScroll = () => {
      if (scrollY !== 0 || arrangedAt === 0) return;
      cancelAnimationFrame(backAtTop);
      backAtTop = requestAnimationFrame(arrange);
    };
    addEventListener("scroll", onScroll, { passive: true });
    canvas.addEventListener("webglcontextlost", onPlain);
    const lower = (verdict: Verdict) => {
      quality += 1;
      if (verdict === "slow" && quality < QUALITIES.length) arrange();
      else onPlain();
    };
    const stop = still
      ? undefined
      : animate(canvas, field, () => QUALITIES[quality]?.everyFrame ?? 1, lower);

    return () => {
      stop?.();
      stopFitting();
      text.disconnect();
      removeEventListener("scroll", onScroll);
      cancelAnimationFrame(backAtTop);
      canvas.removeEventListener("webglcontextlost", onPlain);
      field.dispose();
    };
  }, [still, onPlain]);

  return <canvas ref={ref} className={styles.field} aria-hidden="true" />;
}

function animate(
  canvas: HTMLCanvasElement,
  field: TickField,
  everyFrame: () => number,
  onSlow: (verdict: Verdict) => void,
): () => void {
  const pace = new Pace();
  let frame = 0;
  let pending: Trade[] = [];
  const target = { x: 0, y: 0, strength: 0 };
  const shown = { x: 0, y: 0, strength: 0 };

  const stopTrades = onTrade((trade) => {
    if (pending.length < MAX_PENDING) pending.push(trade);
  });
  const onMove = (event: PointerEvent) => {
    target.x = event.clientX;
    target.y = event.clientY + scrollY;
    target.strength = event.pointerType === "mouse" ? 1 : 0;
  };
  addEventListener("pointermove", onMove, { passive: true });

  const stopFrames = onVisibleFrame(canvas, (seconds, elapsed) => {
    const verdict = pace.next(seconds);
    if (verdict !== "fine") onSlow(verdict);
    frame += 1;
    if (frame % everyFrame() !== 0) return;
    for (const wave of toWaves(pending, dollars)) {
      field.strike(
        wave.x * canvas.clientWidth,
        wave.y * canvas.clientHeight,
        wave.side,
        wave.strength,
        seconds,
      );
    }
    pending = [];
    const follow = 1 - Math.exp(-elapsed * 9);
    shown.x += (target.x - shown.x) * follow;
    shown.y += (target.y - shown.y) * follow;
    shown.strength += (target.strength - shown.strength) * follow;
    field.point(shown.x, shown.y, shown.strength);
    field.draw(seconds);
  });

  return () => {
    stopTrades();
    stopFrames();
    removeEventListener("pointermove", onMove);
  };
}
