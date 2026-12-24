import { token, type CanvasSize } from "../lib/canvas.ts";
import { drawPipeline, layoutPipeline, type Layout } from "./pipeline.ts";
import { drawRuler, type Palette } from "./ruler.ts";
import type { Moment } from "./timeline.ts";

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
  let layout = layoutPipeline(0, 0, receivers);

  return {
    resize(next) {
      size = next;
      layout = layoutPipeline(size.width, size.height, receivers);
      placeLabels(root, layout);
    },
    draw(moment) {
      ctx.setTransform(size.ratio, 0, 0, size.ratio, 0, 0);
      ctx.clearRect(0, 0, size.width, size.height);
      const { field, cursor, reach } = drawRuler(ctx, size, moment, colors);
      if (moment.step > 0) drawPipeline(ctx, layout, moment, colors);

      root.style.setProperty("--field-from", `${field}px`);
      root.style.setProperty("--cursor", `${cursor}px`);
      root.style.setProperty("--reach", `${reach}px`);
      root.dataset.step = String(moment.step);
      root.dataset.ground = moment.from > -0.1 ? "field" : "paper";
      root.toggleAttribute("data-covered", moment.from > -0.45);
      root.toggleAttribute("data-arrived", moment.time >= 0);
      root.toggleAttribute("data-delivered", moment.spread === 1);
    },
  };
}

function placeLabels(root: HTMLElement, layout: Layout): void {
  root.style.setProperty("--radius", `${layout.radius}px`);
  for (const label of root.querySelectorAll<HTMLElement>("[data-node]")) {
    const node = label.dataset.node ?? "";
    const point =
      node === "ingestion" || node === "nats" ? layout[node] : layout.receivers[Number(node)];
    if (point) label.style.translate = `${point.x}px ${point.y}px`;
  }
}
