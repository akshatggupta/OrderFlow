import assert from "node:assert/strict";
import { test } from "node:test";
import { PipelineMeter } from "./pipeline.ts";

function nearServer(): PipelineMeter {
  const meter = new PipelineMeter();
  meter.onRoundTrip(200);
  return meter;
}

test("rate and percentiles over the window", () => {
  const meter = nearServer();
  for (let i = 1; i <= 100; i++) meter.record(i);
  assert.deepEqual(meter.tick(), { messagesPerSecond: 100, latencyP50Ms: 50, latencyP99Ms: 99 });
  assert.equal(meter.tick().messagesPerSecond, 50);
});

test("everything falls back to nothing when messages stop", () => {
  const meter = nearServer();
  for (let i = 0; i < 100; i++) meter.record(1);
  for (let i = 0; i < 5; i++) meter.tick();
  assert.deepEqual(meter.tick(), { messagesPerSecond: 0, latencyP50Ms: null, latencyP99Ms: null });
});

test("latencies from a wrong clock are dropped, but the messages still count", () => {
  const meter = nearServer();
  for (let i = 0; i < 50; i++) meter.record(i % 2 ? -500 : 3_600_000);
  assert.deepEqual(meter.tick(), { messagesPerSecond: 50, latencyP50Ms: null, latencyP99Ms: null });
});

test("rounding just below zero counts as zero", () => {
  const meter = nearServer();
  for (let i = 0; i < 50; i++) meter.record(-0.4);
  assert.equal(meter.tick().latencyP50Ms, 0);
});

test("latencies far above a round trip are not shown, because the clocks must differ", () => {
  const meter = new PipelineMeter();
  meter.onRoundTrip(2);
  for (let i = 0; i < 50; i++) meter.record(200);
  assert.deepEqual(meter.tick(), { messagesPerSecond: 50, latencyP50Ms: null, latencyP99Ms: null });
});

test("a distant server is slow but not wrong", () => {
  const meter = new PipelineMeter();
  meter.onRoundTrip(190);
  for (let i = 0; i < 50; i++) meter.record(95);
  assert.equal(meter.tick().latencyP50Ms, 95);
});

test("no latency is shown before the first round trip", () => {
  const meter = new PipelineMeter();
  for (let i = 0; i < 50; i++) meter.record(1);
  assert.equal(meter.tick().latencyP50Ms, null);
});
