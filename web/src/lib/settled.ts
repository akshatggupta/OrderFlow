/**
 * Keeps heavy work, such as canvases, out of the way of the first price. Each task then runs on
 * its own in an idle moment, so that a price arriving in between is not held up either.
 */

/** Without any price, start anyway. */
const LONGEST_WAIT_MS = 1_500;

function whenIdle(task: () => void): void {
  if ("requestIdleCallback" in window) requestIdleCallback(task);
  else setTimeout(task, 50); // Safari
}

const waiting: (() => void)[] = [];
let settled = false;

/** The first price is in the page. The waiting work starts after the browser has painted it. */
export function settle(): void {
  if (settled) return;
  settled = true;
  requestAnimationFrame(() => {
    for (const task of waiting.splice(0)) whenIdle(task);
  });
}

setTimeout(settle, LONGEST_WAIT_MS);

/** Returns what cancels the task. */
export function whenSettled(task: () => void): () => void {
  let active = true;
  const run = () => {
    if (active) task();
  };
  if (settled) whenIdle(run);
  else waiting.push(run);
  return () => {
    active = false;
  };
}
