import assert from "node:assert/strict";
import { test } from "node:test";
import { Ring } from "./ring.ts";

test("newest first, before and after it is full", () => {
  const ring = new Ring<number>(3);
  assert.deepEqual(ring.newestFirst(), []);
  ring.push(1);
  ring.push(2);
  assert.deepEqual(ring.newestFirst(), [2, 1]);
  ring.push(3);
  assert.deepEqual(ring.newestFirst(), [3, 2, 1]);
  for (let i = 4; i <= 8; i++) ring.push(i);
  assert.deepEqual(ring.newestFirst(), [8, 7, 6]);
});
