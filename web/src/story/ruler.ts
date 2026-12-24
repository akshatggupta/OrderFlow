import { clamp, mix, progress } from "../lib/math.ts";
import { MEASURED, SLOWEST, TYPICAL, type Moment } from "./timeline.ts";

export interface Palette {
  ink: string;
  field: string;
  onField: string;
  onFieldSoft: string;
  price: string;
}

interface Box {
  width: number;
  height: number;
}

/** The height of the ruler inside the system, as a share of the screen. */
export const LOW = 0.16;
/** The room above it for the names of the typical and the slowest time. */
export const LOW_LABELS = 36;

/** Tick distances in milliseconds, from coarse to fine. Finer ones fade in as the ruler zooms. */
const LEVELS = [10, 1, 0.1, 0.01] as const;

/**
 * Draws the time ruler and, to its right, the part of time that is inside the system.
 * Outside the system the cursor is at most `room` pixels high, because the text is above it.
 * Returns where that part and the cursor start, in pixels from the left, and how high the cursor is.
 */
export function drawRuler(
  ctx: CanvasRenderingContext2D,
  box: Box,
  room: number,
  moment: Moment,
  colors: Palette,
): { field: number; cursor: number; reach: number } {
  const { width, height } = box;
  const span = moment.to - moment.from;
  const toX = (time: number) => ((time - moment.from) / span) * width;
  const start = Math.max(toX(0), 0);
  const cursor = toX(moment.time);
  const low = height * LOW;
  const high = Math.max(Math.min(height * 0.42, room), low);
  const reach = mix(high, low, progress(moment.from, -0.75 * MEASURED.delivered, 0));

  ctx.fillStyle = colors.field;
  ctx.fillRect(start, 0, width - start, height);

  // Ticks look the same between these times: outside or inside, already passed or still to come.
  const breaks = [moment.from, Math.min(0, moment.time), Math.max(0, moment.time), moment.to];
  const bump = (x: number) => Math.exp(-(((x - cursor) / (width * 0.045)) ** 2));

  ctx.lineWidth = 1.5;
  ctx.font = "500 14px Archivo, sans-serif";
  ctx.textAlign = "left";
  LEVELS.forEach((step, level) => {
    const gap = (step / span) * width;
    const visible = progress(gap, 3, 9);
    if (visible === 0) return;
    const size = mix(0.08, 0.48, progress(Math.log(gap), Math.log(4), Math.log(width * 0.6)));
    const labels = progress(gap, Math.max(width * 0.05, 30), Math.max(width * 0.075, 40));
    // Phones have no room for every tenth of a millisecond, but for the halves.
    const halves = width < 600 && step === 0.1 ? progress(gap, 18, 26) : labels;

    breaks.slice(1).forEach((end, part) => {
      const begin = breaks[part] ?? end;
      const style = begin >= 0 ? colors.onField : colors.ink;
      ctx.strokeStyle = style;
      ctx.fillStyle = style;
      ctx.beginPath();
      for (let i = Math.floor(begin / step) + 1; i <= Math.floor(end / step); i++) {
        if (level > 0 && i % 10 === 0) continue; // the coarser level draws it
        const x = toX(i * step);
        ctx.moveTo(x, height);
        ctx.lineTo(x, height - reach * (size + 0.32 * bump(x)));
        const label = i % 5 === 0 ? halves : labels;
        const underCursor = cursor > x && cursor < x + 34;
        if (label > 0 && i !== 0 && x < width - 40 && !underCursor) {
          ctx.globalAlpha = visible * label * 0.9;
          ctx.fillText(
            (i * step).toFixed(Math.max(0, level - 1)).replace("-", "\u2212"),
            x + 7,
            height - 14,
          );
        }
      }
      ctx.globalAlpha = visible * (end <= moment.time ? 1 : 0.42);
      ctx.stroke();
    });
  });
  ctx.globalAlpha = 1;

  drawSlowest(ctx, box, toX, reach, moment, colors);

  ctx.fillStyle = colors.price;
  ctx.fillRect(clamp(cursor - 1.5, 0, width - 3), height - reach, 3, height);
  return { field: start, cursor, reach };
}

/** The band where one message in a hundred ends up. It only fits once the ruler shows 3 ms. */
function drawSlowest(
  ctx: CanvasRenderingContext2D,
  { width, height }: Box,
  toX: (time: number) => number,
  reach: number,
  moment: Moment,
  colors: Palette,
): void {
  const visible = progress(moment.to, MEASURED.slowTo * 0.8, MEASURED.slowTo);
  if (visible === 0) return;
  const left = toX(MEASURED.slowFrom);
  const right = toX(MEASURED.slowTo);
  const top = height - reach;
  ctx.save();
  ctx.globalAlpha = visible;
  ctx.beginPath();
  ctx.rect(left, top, right - left, reach - 40);
  ctx.clip();
  ctx.strokeStyle = colors.price;
  ctx.lineWidth = 2;
  ctx.beginPath();
  for (let x = left - reach; x < right + reach; x += 11) {
    ctx.moveTo(x, height);
    ctx.lineTo(x + reach * 0.9, top);
  }
  ctx.stroke();
  ctx.restore();
  ctx.globalAlpha = visible;
  ctx.fillStyle = colors.onField;
  ctx.font = "600 15px Archivo, sans-serif";
  ctx.fillText(width < 600 ? "p99" : `p99: ${SLOWEST}`, left, top - 10);
  ctx.fillText(width < 600 ? "Typical" : `Typical: ${TYPICAL}`, toX(MEASURED.delivered) + 10, top - 10);
  ctx.globalAlpha = 1;
}
