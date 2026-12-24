import assert from "node:assert/strict";
import { test } from "node:test";
import { FeedMonitor, STALE_AFTER_MS } from "./feed.ts";

const UP = { connected: true, rawTrades: true };
const DOWN = { connected: false, rawTrades: true };

function live(now = 0): FeedMonitor {
  const monitor = new FeedMonitor();
  monitor.onConnected(now);
  monitor.onStatus(UP, now);
  return monitor;
}

test("connecting until the first status, then live", () => {
  const monitor = new FeedMonitor();
  assert.equal(monitor.state(0), "connecting");
  monitor.onConnected(60_000);
  assert.equal(monitor.state(60_100), "connecting");
  monitor.onStatus(UP, 60_500);
  assert.equal(monitor.state(60_600), "live");
});

test("stale when no status ever comes", () => {
  const monitor = new FeedMonitor();
  monitor.onConnected(0);
  assert.equal(monitor.state(STALE_AFTER_MS + 1), "stale");
});

test("stale within 3 seconds of the last status", () => {
  const monitor = live();
  assert.equal(monitor.state(STALE_AFTER_MS), "live");
  assert.equal(monitor.state(STALE_AFTER_MS + 1), "stale");
  assert.ok(STALE_AFTER_MS + 250 < 3_000); // checked four times a second
});

test("stale at once when the exchange is disconnected, and live again after", () => {
  const monitor = live();
  monitor.onStatus(DOWN, 1_000);
  assert.equal(monitor.state(1_000), "stale");
  monitor.onStatus(UP, 2_000);
  assert.equal(monitor.state(2_000), "live");
});

test("offline while NATS is away and until it delivers a new status", () => {
  const monitor = live();
  monitor.onLost();
  assert.equal(monitor.state(10), "offline");
  monitor.onConnected(5_000);
  assert.equal(monitor.state(5_100), "offline");
  monitor.onStatus(UP, 5_900);
  assert.equal(monitor.state(6_000), "live");
});

test("a clock that was set back does not hide a dead feed", () => {
  assert.equal(live(3_600_000).state(0), "stale");
});

test("rawTrades follows the last status", () => {
  const monitor = live();
  monitor.onStatus({ connected: true, rawTrades: false }, 0);
  assert.equal(monitor.rawTrades, false);
});
