import assert from "node:assert/strict";
import { test } from "node:test";

import { layoutPipeline } from "./pipeline.ts";

const AREAS = [
  { left: 470, right: 1220, top: 70, bottom: 568 },
  { left: 440, right: 1010, top: 190, bottom: 468 },
  { left: 600, right: 1600, top: 80, bottom: 870 },
];

test("the ring stays inside its area and clear of ingestion", () => {
  for (const area of AREAS) {
    const { nats, ingestion, radius } = layoutPipeline(area, true, 6);
    assert.ok(radius > 0);
    assert.ok(nats.y - radius >= area.top && nats.y + radius <= area.bottom);
    assert.ok(nats.x + radius <= area.right);
    assert.ok(ingestion.x - radius * 0.4 >= area.left - 0.001);
    assert.ok(ingestion.x + 50 < nats.x - radius);
  }
});

test("on phones ingestion is above the ring", () => {
  const area = { left: 0, right: 390, top: 340, bottom: 670 };
  const { nats, ingestion, radius } = layoutPipeline(area, false, 6);
  assert.ok(ingestion.y < nats.y - radius && ingestion.y > area.top);
  assert.ok(nats.y + radius <= area.bottom);
});

test("every receiver is equally far from NATS", () => {
  const { nats, radius, receivers } = layoutPipeline(AREAS[0]!, true, 6);
  for (const { x, y } of receivers) {
    assert.ok(Math.abs(Math.hypot(x - nats.x, y - nats.y) - radius) < 0.001);
  }
});
