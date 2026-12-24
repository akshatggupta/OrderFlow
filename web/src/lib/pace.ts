/** Each step is cheaper than the one before it. After the last one, the effect should stop. */
export const QUALITIES = [
  { scale: 1, everyFrame: 1 },
  { scale: 0.7, everyFrame: 1 },
  { scale: 0.5, everyFrame: 2 },
] as const;

/** 40 frames a second. Slower than this looks rough and holds up the prices. */
const SLOW_FRAME_S = 0.025;
/** 14 frames a second. No lower quality makes up for that. */
const HOPELESS_FRAME_S = 0.07;
/** A longer gap means that the tab was hidden, not that the computer is slow. */
const HIDDEN_S = 2;

const LOOK_S = 1;
const MOST_FRAMES = 30;
/** One long gap among fewer frames than this could still be bad luck. */
const FEWEST_FRAMES = 4;

export type Verdict = "fine" | "slow" | "hopeless";

/** Watches how fast frames come, and gives a verdict on about every second. */
export class Pace {
  #previous: number | null = null;
  #gaps: number[] = [];

  /** Call once per frame. */
  next(seconds: number): Verdict {
    const gap = seconds - (this.#previous ?? seconds);
    this.#previous = seconds;
    if (gap === 0 || gap > HIDDEN_S) return "fine";
    this.#gaps.push(gap);
    const time = this.#gaps.reduce((sum, each) => sum + each, 0);
    const isEnough =
      this.#gaps.length >= MOST_FRAMES || (time >= LOOK_S && this.#gaps.length >= FEWEST_FRAMES);
    if (!isEnough) return "fine";
    // The middle one, so that a single hiccup does not count.
    const typical = this.#gaps.toSorted((a, b) => a - b)[this.#gaps.length >> 1] ?? 0;
    this.#gaps = [];
    if (typical > HOPELESS_FRAME_S) return "hopeless";
    return typical > SLOW_FRAME_S ? "slow" : "fine";
  }
}
