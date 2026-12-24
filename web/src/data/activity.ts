import type { Activity, Position } from "./types.ts";

const KEEP = 100;

interface Event {
  id: string;
  time: number;
}

/**
 * Alerts, signals, fills and positions. The same event can arrive from the history service and
 * live, or twice from NATS, and is shown once.
 */
export class ActivityLog {
  activity: Activity = { alerts: [], signals: [], fills: [], positions: [] };

  add(events: Partial<Activity>): void {
    const { alerts, signals, fills, positions } = this.activity;
    this.activity = {
      alerts: merge(alerts, events.alerts),
      signals: merge(signals, events.signals),
      fills: merge(fills, events.fills),
      positions: mergePositions(positions, events.positions),
    };
  }
}

function merge<T extends Event>(known: T[], events: T[] = []): T[] {
  const ids = new Set(known.map((event) => event.id));
  const added = events.filter((event) => !ids.has(event.id) && ids.add(event.id));
  if (added.length === 0) return known;
  return [...added, ...known].sort((a, b) => b.time - a.time).slice(0, KEEP);
}

/** One per strategy and symbol, the newest. The order is fixed, so rows do not jump around. */
function mergePositions(known: Position[], updates: Position[] = []): Position[] {
  if (updates.length === 0) return known;
  const byKey = new Map(known.map((position) => [positionKey(position), position]));
  for (const update of updates) {
    const current = byKey.get(positionKey(update));
    if (!current || isNewer(update, current)) byKey.set(positionKey(update), update);
  }
  return [...byKey.values()].sort((a, b) => (positionKey(a) < positionKey(b) ? -1 : 1));
}

/** At the same time, the live position knows more than the stored one. */
function isNewer(update: Position, current: Position): boolean {
  if (update.time !== current.time) return update.time > current.time;
  return update.unrealizedPnl !== null;
}

function positionKey(position: Position): string {
  return `${position.strategy} ${position.symbol}`;
}
