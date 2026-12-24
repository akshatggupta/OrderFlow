import { mix } from "../lib/math.ts";
import type { Palette } from "./ruler.ts";
import type { Moment } from "./timeline.ts";

/** The size of one encoded price, as measured. One stroke is one byte. */
export const BYTES = 114;
const ROWS = 6;
const COLUMNS = BYTES / ROWS;

interface Point {
  x: number;
  y: number;
}

export interface Layout {
  ingestion: Point;
  nats: Point;
  /** Every service that listens to prices is this far from NATS: the same distance is the same delay. */
  radius: number;
  receivers: Point[];
}

/** Services sit on an arc around NATS, on the right on wide screens and closer together on phones. */
export function layoutPipeline(width: number, height: number, receivers: number): Layout {
  const wide = width >= 900;
  const nats = wide ? { x: width * 0.61, y: height * 0.45 } : { x: width * 0.28, y: height * 0.62 };
  const radius = wide
    ? Math.min(width * 0.19, height * 0.35)
    : Math.min(width * 0.34, height * 0.2);
  const ingestion = wide
    ? { x: nats.x - radius * 1.1, y: nats.y }
    : { x: nats.x, y: nats.y - radius * 1.12 };
  const half = wide ? 1.12 : 1.05;
  return {
    ingestion,
    nats,
    radius,
    receivers: Array.from({ length: receivers }, (_, i) => {
      const angle = mix(-half, half, i / (receivers - 1));
      return { x: nats.x + Math.cos(angle) * radius, y: nats.y + Math.sin(angle) * radius };
    }),
  };
}

/** A fixed, scattered number from 0 to 1 for each byte. */
const scatter = (i: number): number => (Math.sin(i * 127.1 + 4.7) * 43758.5453) % 1;

function stroke(
  ctx: CanvasRenderingContext2D,
  x: number,
  y: number,
  angle: number,
  length: number,
): void {
  const dx = (Math.cos(angle) * length) / 2;
  const dy = (Math.sin(angle) * length) / 2;
  ctx.moveTo(x - dx, y - dy);
  ctx.lineTo(x + dx, y + dy);
}

/** Draws the price as bytes: loose, then packed, then on the wire, then as copies going out from NATS. */
export function drawPipeline(
  ctx: CanvasRenderingContext2D,
  layout: Layout,
  moment: Moment,
  colors: Palette,
): void {
  const { ingestion, nats, radius } = layout;
  ctx.lineCap = "butt";

  ctx.strokeStyle = colors.onFieldSoft;
  ctx.lineWidth = 1.5;
  ctx.globalAlpha = 0.55;
  ctx.beginPath();
  ctx.moveTo(ingestion.x, ingestion.y);
  ctx.lineTo(nats.x, nats.y);
  for (const receiver of layout.receivers) {
    ctx.moveTo(nats.x, nats.y);
    ctx.lineTo(receiver.x, receiver.y);
  }
  ctx.stroke();
  ctx.globalAlpha = 1;

  if (moment.spread === 0) drawPacket(ctx, layout, moment, colors);
  else drawCopies(ctx, nats, radius, moment.spread, colors);
}

function drawPacket(
  ctx: CanvasRenderingContext2D,
  { ingestion, nats, radius }: Layout,
  moment: Moment,
  colors: Palette,
): void {
  const x = mix(ingestion.x, nats.x, moment.publish);
  const y = mix(ingestion.y, nats.y, moment.publish);
  const gapX = radius * 0.034;
  const gapY = radius * 0.062;
  const loose = 1 - moment.encode;
  ctx.fillStyle = colors.field;
  ctx.globalAlpha = moment.encode;
  ctx.fillRect(
    x - gapX * (COLUMNS / 2 + 1),
    y - gapY * (ROWS / 2 + 0.6),
    gapX * (COLUMNS + 2),
    gapY * (ROWS + 1.2),
  );
  ctx.globalAlpha = 1;
  ctx.strokeStyle = colors.onField;
  ctx.lineWidth = 2;
  ctx.beginPath();
  for (let i = 0; i < BYTES; i++) {
    const far = (0.1 + 0.3 * Math.abs(scatter(i))) * radius;
    const around = i * 2.39996;
    stroke(
      ctx,
      x + mix(((i % COLUMNS) - (COLUMNS - 1) / 2) * gapX, Math.cos(around) * far, loose),
      y + mix((Math.floor(i / COLUMNS) - (ROWS - 1) / 2) * gapY, Math.sin(around) * far, loose),
      Math.PI / 2 + loose * scatter(i + 300) * 3,
      gapY * 0.68,
    );
  }
  ctx.stroke();
}

function drawCopies(
  ctx: CanvasRenderingContext2D,
  nats: Point,
  radius: number,
  spread: number,
  colors: Palette,
): void {
  ctx.strokeStyle = colors.onField;
  for (let ring = 0; ring < ROWS; ring++) {
    const distance = spread - ring * 0.075;
    if (distance <= 0) continue;
    ctx.globalAlpha = (1 - ring / ROWS) ** 1.6;
    ctx.lineWidth = 2.4 - ring * 0.25;
    ctx.beginPath();
    for (let i = 0; i < BYTES; i++) {
      const angle = ((i + (ring % 2) / 2) / BYTES) * Math.PI * 2;
      const r = distance * radius;
      stroke(
        ctx,
        nats.x + Math.cos(angle) * r,
        nats.y + Math.sin(angle) * r,
        angle,
        radius * mix(0.02, 0.05, distance),
      );
    }
    ctx.stroke();
  }
  ctx.globalAlpha = 1;
}
