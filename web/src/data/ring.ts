/** Keeps the newest items in a fixed block of memory. */
export class Ring<T> {
  readonly #items: T[] = [];
  readonly #capacity: number;
  #next = 0;

  constructor(capacity: number) {
    this.#capacity = capacity;
  }

  push(item: T): void {
    this.#items[this.#next] = item;
    this.#next = (this.#next + 1) % this.#capacity;
  }

  newestFirst(): T[] {
    const { length } = this.#items;
    return Array.from({ length }, (_, age) => this.#items[(this.#next - 1 - age + length) % length]!);
  }
}
