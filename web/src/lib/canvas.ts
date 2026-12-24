export interface CanvasSize {
  width: number;
  height: number;
  /** Device pixels per CSS pixel, capped: beyond 2 nobody sees it and everybody pays for it. */
  ratio: number;
}

/**
 * Keeps the canvas as sharp as its box. Calls back once at the start and on every change, also when
 * one of the elements in `around` changes its size.
 */
export function fitCanvas(
  canvas: HTMLCanvasElement,
  onSize: (size: CanvasSize) => void,
  around: Iterable<Element> = [],
): () => void {
  const observer = new ResizeObserver(() => {
    const ratio = Math.min(devicePixelRatio, 2);
    const { clientWidth: width, clientHeight: height } = canvas;
    canvas.width = Math.round(width * ratio);
    canvas.height = Math.round(height * ratio);
    onSize({ width, height, ratio });
  });
  for (const element of [canvas, ...around]) observer.observe(element);
  return () => observer.disconnect();
}

/** Adds a short stroke around its middle to the current path. */
export function addStroke(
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

/** The value of a design token, for code that cannot use CSS variables. */
export function token(name: string): string {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}
