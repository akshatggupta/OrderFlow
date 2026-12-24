import assert from "node:assert/strict";
import { test } from "node:test";

import { formatClock, journeyAt, MEASURED } from "./timeline.ts";

const near = (actual: number, expected: number) =>
  assert.ok(Math.abs(actual - expected) < 1e-9, `${actual} is not ${expected}`);

test("the journey starts at the exchange and ends when the services have the price", () => {
  near(journeyAt(0).time, -MEASURED.network);
  near(journeyAt(1).time, MEASURED.delivered);
});

test("the clock never runs backwards and the captions never go back", () => {
  let previous = journeyAt(0);
  for (let i = 1; i <= 1000; i++) {
    const moment = journeyAt(i / 1000);
    assert.ok(moment.time >= previous.time - 1e-9);
    assert.ok(moment.step >= previous.step);
    previous = moment;
  }
  assert.equal(previous.step, 5);
});

test("the ruler shows the whole trip, then only the part inside, then the slow cases too", () => {
  const start = journeyAt(0);
  near(start.from, -MEASURED.network);
  near(start.to, MEASURED.delivered);
  const inside = journeyAt(0.4);
  near(inside.from, 0);
  near(inside.to, MEASURED.delivered);
  assert.ok(journeyAt(1).to > MEASURED.slowTo);
});

test("scrolling past either end changes nothing", () => {
  assert.deepEqual(journeyAt(-1), journeyAt(0));
  assert.deepEqual(journeyAt(2), journeyAt(1));
});

test("the clock shows more digits when less time passes", () => {
  assert.equal(formatClock(-95), "\u221295.0");
  assert.equal(formatClock(0.0191), "0.019");
  assert.equal(formatClock(1.3), "1.300");
  assert.equal(formatClock(-0.0001), "0.000");
});
