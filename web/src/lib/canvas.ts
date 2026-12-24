export interface CanvasSize {
  width: number;
  height: number;
  /** Device pixels per CSS pixel, capped: beyond 2 nobody sees it and everybody pays for it. */
  ratio: number;
}

/** Keeps the canvas as sharp as its box. Calls back once at the start and on every change. */
export function fitCanvas(
  canvas: HTMLCanvasElement,
  onSize: (size: CanvasSize) => void,
): () => void {
  const observer = new ResizeObserver(() => {
    const ratio = Math.min(devicePixelRatio, 2);
    const { clientWidth: width, clientHeight: height } = canvas;
    canvas.width = Math.round(width * ratio);
    canvas.height = Math.round(height * ratio);
    onSize({ width, height, ratio });
  });
  observer.observe(canvas);
  return () => observer.disconnect();
}

/** The value of a design token, for code that cannot use CSS variables. */
export function token(name: string): string {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}
