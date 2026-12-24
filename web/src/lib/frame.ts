type Frame = (seconds: number, elapsed: number) => void;

const callbacks = new Set<Frame>();
let request = 0;
let previous = 0;

function run(now: number): void {
  const seconds = now / 1000;
  const elapsed = Math.min(seconds - previous, 0.05);
  previous = seconds;
  for (const callback of callbacks) callback(seconds, elapsed);
  request = callbacks.size > 0 ? requestAnimationFrame(run) : 0;
}

/** The only animation loop of the site. The browser pauses it in hidden tabs. */
export function onFrame(callback: Frame): () => void {
  callbacks.add(callback);
  request ||= requestAnimationFrame(run);
  return () => {
    callbacks.delete(callback);
  };
}

/** Runs on every frame while the element is on screen. */
export function onVisibleFrame(element: Element, callback: Frame): () => void {
  let stop: (() => void) | undefined;
  const observer = new IntersectionObserver(
    (entries) => {
      stop?.();
      stop = entries.at(-1)?.isIntersecting ? onFrame(callback) : undefined;
    },
    { rootMargin: "-1px" }, // or touching the edge of the screen would count
  );
  observer.observe(element);
  return () => {
    observer.disconnect();
    stop?.();
  };
}
