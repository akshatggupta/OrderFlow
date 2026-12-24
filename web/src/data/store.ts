type Listener = () => void;
type Schedule = (flush: () => void) => void;

/** Runs the pending work of all stores together, once per animation frame. */
export class Frame {
  readonly #pending = new Set<Listener>();
  readonly #schedule: Schedule;

  constructor(schedule: Schedule = (flush) => requestAnimationFrame(flush)) {
    this.#schedule = schedule;
  }

  add(work: Listener): void {
    if (this.#pending.size === 0) this.#schedule(() => this.#flush());
    this.#pending.add(work);
  }

  #flush(): void {
    const work = [...this.#pending];
    this.#pending.clear();
    for (const run of work) run();
  }
}

/**
 * A value outside React, for `useSyncExternalStore`. Data may change thousands of times a second:
 * `changed()` only marks the store, and the snapshot is built again on the next frame.
 */
export class Store<T extends object> {
  readonly #listeners = new Set<Listener>();
  readonly #build: () => T;
  readonly #frame: Frame;
  #snapshot: T;
  #dirty = false;

  constructor(frame: Frame, build: () => T) {
    this.#frame = frame;
    this.#build = build;
    this.#snapshot = build();
  }

  changed(): void {
    this.#dirty = true;
    if (this.#listeners.size > 0) this.#frame.add(this.#update);
  }

  /** The same object until the data changes. While nobody listens, it is only built when read. */
  readonly snapshot = (): T => {
    if (this.#dirty && this.#listeners.size === 0) this.#rebuild();
    return this.#snapshot;
  };

  readonly subscribe = (listener: Listener): (() => void) => {
    this.#listeners.add(listener);
    if (this.#dirty) this.#frame.add(this.#update);
    return () => this.#listeners.delete(listener);
  };

  readonly #update = (): void => {
    const before = this.#snapshot;
    if (this.#dirty) this.#rebuild();
    if (this.#snapshot !== before) for (const listener of this.#listeners) listener();
  };

  #rebuild(): void {
    this.#dirty = false;
    const next = this.#build();
    if (!shallowEqual(this.#snapshot, next)) this.#snapshot = next;
  }
}

/** Works for plain objects and arrays. */
function shallowEqual(a: object, b: object): boolean {
  const keys = Object.keys(b);
  return (
    keys.length === Object.keys(a).length &&
    keys.every((key) => Object.is(a[key as keyof typeof a], b[key as keyof typeof b]))
  );
}
