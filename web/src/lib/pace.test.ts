import assert from "node:assert/strict";
import { test } from "node:test";

import { Pace, type Verdict } from "./pace.ts";

/** Every verdict other than "fine" while frames come at these gaps. */
function complaints(gaps: number[]): Verdict[] {
  const pace = new Pace();
  let now = 100;
  pace.next(now);
  return gaps.map((gap) => pace.next((now += gap))).filter((verdict) => verdict !== "fine");
}

const repeat = (gap: number, count: number): number[] => Array(count).fill(gap);

test("a smooth screen is left alone, whatever its frame rate", () => {
  assert.deepEqual(complaints(repeat(1 / 60, 600)), []);
  assert.deepEqual(complaints(repeat(1 / 144, 600)), []);
});

test("a slow computer is noticed within about a second", () => {
  assert.deepEqual(complaints(repeat(0.035, 30)), ["slow"]);
});

test("a computer without a graphics card is given up on at once", () => {
  assert.deepEqual(complaints(repeat(0.15, 7)), ["hopeless"]);
  assert.deepEqual(complaints(repeat(0.6, 4)), ["hopeless"]);
});

test("a few slow frames and a tab that was hidden do not count", () => {
  assert.deepEqual(complaints([...repeat(1 / 60, 20), 0.2, 0.2, ...repeat(1 / 60, 40)]), []);
  assert.deepEqual(complaints([1.5, ...repeat(1 / 60, 60)]), []);
  assert.deepEqual(complaints(repeat(60, 20)), []);
});
