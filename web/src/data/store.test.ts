import assert from "node:assert/strict";
import { test } from "node:test";
import { Frame, Store } from "./store.ts";

function setup() {
  const frames: (() => void)[] = [];
  let value = { price: 1 };
  let builds = 0;
  const store = new Store(new Frame((flush) => frames.push(flush)), () => {
    builds += 1;
    return { ...value };
  });
  return {
    store,
    frames,
    builds: () => builds,
    set(price: number) {
      value = { price };
      store.changed();
    },
    nextFrame: () => frames.splice(0).forEach((flush) => flush()),
  };
}

test("many changes in one frame cause one render", () => {
  const { store, frames, builds, set, nextFrame } = setup();
  let renders = 0;
  store.subscribe(() => renders++);
  const before = builds();
  for (let price = 2; price <= 500; price++) set(price);
  assert.equal(frames.length, 1);
  assert.equal(renders, 0);
  nextFrame();
  assert.equal(renders, 1);
  assert.equal(builds() - before, 1);
  assert.deepEqual(store.snapshot(), { price: 500 });
});

test("the snapshot does not change between frames", () => {
  const { store, set, nextFrame } = setup();
  store.subscribe(() => {});
  const first = store.snapshot();
  set(2);
  assert.equal(store.snapshot(), first);
  nextFrame();
  assert.notEqual(store.snapshot(), first);
  assert.equal(store.snapshot(), store.snapshot());
});

test("equal data causes no render and keeps the same object", () => {
  const { store, set, nextFrame } = setup();
  let renders = 0;
  store.subscribe(() => renders++);
  const first = store.snapshot();
  set(1);
  nextFrame();
  assert.equal(renders, 0);
  assert.equal(store.snapshot(), first);
});

test("without listeners nothing is scheduled, and a new reader sees current data", () => {
  const { store, frames, set } = setup();
  const unsubscribe = store.subscribe(() => {});
  unsubscribe();
  set(7);
  assert.equal(frames.length, 0);
  assert.deepEqual(store.snapshot(), { price: 7 });
});

test("stores share a frame", () => {
  const frames: (() => void)[] = [];
  const frame = new Frame((flush) => frames.push(flush));
  const stores = [new Store(frame, () => [Math.random()]), new Store(frame, () => [Math.random()])];
  let renders = 0;
  for (const store of stores) {
    store.subscribe(() => renders++);
    store.changed();
  }
  assert.equal(frames.length, 1);
  frames[0]!();
  assert.equal(renders, 2);
});
