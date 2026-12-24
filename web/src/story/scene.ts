import { token, type CanvasSize } from "../lib/canvas.ts";
import { mix } from "../lib/math.ts";
import { type Area, drawPipeline, layoutPipeline, type Layout, wideRadius } from "./pipeline.ts";
import { drawRuler, LOW, LOW_LABELS, type Palette } from "./ruler.ts";
import { MEASURED, type Moment } from "./timeline.ts";

/** The clock with its unit is this wide, in units of its font size. */
const CLOCK_WIDTH = 4.1;
const GAP = 24;
const NAME_GAP = 14;
/** The width of the price next to the cursor, as in journey.module.css. */
const TAG = 148;

export interface Scene {
  resize(size: CanvasSize): void;
  draw(moment: Moment): void;
}

/**
 * Draws moments of the journey on the canvas. The text next to it follows through attributes and
 * custom properties of `root`, so React does not render while scrolling.
 */
export function createScene(
  root: HTMLElement,
  canvas: HTMLCanvasElement,
  receivers: number,
): Scene | null {
  const ctx = canvas.getContext("2d");
  if (!ctx) return null;
  const colors: Palette = {
    ink: token("--ink"),
    field: token("--field"),
    onField: token("--on-field"),
    onFieldSoft: token("--on-field-soft"),
    price: token("--sell-bright"),
  };
  let size: CanvasSize = { width: 0, height: 0, ratio: 1 };
  let room = 0;
  let layout: Layout | undefined;

  return {
    resize(next) {
      size = next;
      const wide = size.width >= 900;
      room = roomForRuler(root, size.height);
      layout = layoutPipeline(freeArea(root, size, wide), wide, receivers);
      placeLabels(root, layout);
    },
    draw(moment) {
      ctx.setTransform(size.ratio, 0, 0, size.ratio, 0, 0);
      ctx.clearRect(0, 0, size.width, size.height);
      const { field, cursor, reach } = drawRuler(ctx, size, room, moment, colors);
      if (layout && moment.step > 0) drawPipeline(ctx, layout, moment, colors);

      root.style.setProperty("--field-from", `${field}px`);
      root.style.setProperty("--cursor", `${cursor}px`);
      root.style.setProperty("--reach", `${reach}px`);
      root.dataset.step = String(moment.step);
      root.dataset.ground = moment.from > -0.125 * MEASURED.delivered ? "field" : "paper";
      root.toggleAttribute("data-late", cursor > size.width - TAG);
      root.toggleAttribute("data-covered", moment.from > -0.56 * MEASURED.delivered);
      root.toggleAttribute("data-arrived", moment.time >= 0);
      root.toggleAttribute("data-delivered", moment.spread === 1);
    },
  };
}

/** The text that the drawing has to stay clear of. */
export function textOf(root: HTMLElement): NodeListOf<HTMLElement> {
  return root.querySelectorAll("[data-outside], [data-caption], [data-node]");
}

function roomForRuler(root: HTMLElement, height: number): number {
  const text = root.querySelector<HTMLElement>("[data-outside]");
  return text ? height - text.offsetTop - text.offsetHeight - GAP : height;
}

/** What the clock, the captions, the names of the services and the ruler leave free. */
function freeArea(root: HTMLElement, { width, height }: CanvasSize, wide: boolean): Area {
  const clock = root.querySelector<HTMLElement>("[data-clock]");
  const captions = root.querySelector<HTMLElement>("[data-captions]");
  const gutter = clock?.offsetLeft ?? 0;
  const clockTop = clock?.offsetTop ?? 0;
  const clockBottom = clockTop + (clock?.offsetHeight ?? 0);
  const bottom = height * (1 - LOW) - LOW_LABELS;

  if (!wide) {
    const heights = [...root.querySelectorAll<HTMLElement>("[data-caption]")].map(
      (caption) => caption.offsetHeight,
    );
    const top = captions ? captions.offsetTop + Math.max(...heights) : clockBottom;
    return { left: 0, right: width, top: top + GAP / 2, bottom: bottom - NAME_GAP };
  }

  const names = [...root.querySelectorAll<HTMLElement>("[data-receiver]")].map(
    (name) => name.offsetWidth + Number.parseFloat(getComputedStyle(name).marginLeft),
  );
  const right = width - gutter - NAME_GAP - Math.max(...names);
  const captionsRight = captions ? captions.offsetLeft + captions.offsetWidth : gutter;
  const clockSize = clock ? Number.parseFloat(getComputedStyle(clock).fontSize) : 0;
  const clockRight = gutter + clockSize * CLOCK_WIDTH;
  // Next to the clock there is more height, below it more width. Take what allows a larger drawing.
  const beside = { left: Math.max(captionsRight, clockRight) + GAP, right, top: clockTop, bottom };
  const below = { left: captionsRight + GAP, right, top: clockBottom + GAP / 2, bottom };
  return wideRadius(beside) > wideRadius(below) ? beside : below;
}

function placeLabels(root: HTMLElement, layout: Layout): void {
  root.style.setProperty("--radius", `${layout.radius}px`);
  for (const label of root.querySelectorAll<HTMLElement>("[data-node]")) {
    const node = label.dataset.node ?? "";
    if (node === "ingestion" || node === "nats") {
      label.style.translate = `${layout[node].x}px ${layout[node].y}px`;
      continue;
    }
    const point = layout.receivers[Number(node)];
    if (!point) continue;
    // A little further out than its point, so that the ring does not touch the name.
    const out = 1 + NAME_GAP / layout.radius;
    const x = mix(layout.nats.x, point.x, out);
    const y = mix(layout.nats.y, point.y, out);
    label.style.translate = `${x}px ${y}px`;
  }
}
