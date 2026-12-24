import { jetstreamManager } from "@nats-io/jetstream";
import { type NatsConnection, wsconnect } from "@nats-io/nats-core";
import { retryDelay, sleep } from "./retry.ts";
import { MARKET_DATA_STREAM } from "./subjects.ts";

const REQUEST_TIMEOUT_MS = 3_000;

export type Handler = (data: Uint8Array, subject: string) => void;

export interface Handlers {
  /** Subject, which may contain wildcards, to what handles its messages. */
  routes: Record<string, Handler>;
  /** Connected and subscribed, for the first time or again. */
  onConnected(server: Server): void;
  onLost(): void;
}

export interface Server {
  request(subject: string, payload: Uint8Array): Promise<Uint8Array>;
  /** The newest stored message on a market data subject, or null. */
  last(subject: string): Promise<Uint8Array | null>;
  roundTripMs(): Promise<number>;
}

interface Config {
  natsUrl: string;
  password: string;
}

/** Keeps one connection to NATS for as long as the page is open. */
export async function stayConnected(handlers: Handlers): Promise<never> {
  for (;;) {
    const config = await loadConfig();
    const nc = await wsconnect({
      servers: config.natsUrl,
      user: "web",
      pass: config.password,
      name: "web",
      timeout: 5_000,
      waitOnFirstConnect: true,
      maxReconnectAttempts: -1,
      reconnectTimeWait: 500,
      reconnectJitter: 500, // so that all open pages do not come back at the same moment
      ignoreAuthErrorAbort: true, // NATS may restart with a password it does not know yet
      ignoreClusterUpdates: true,
      // Notices a connection that died without closing after about 15 seconds.
      pingInterval: 5_000,
      maxPingOut: 2,
    });
    await serve(nc, handlers);
    handlers.onLost();
  }
}

/** Runs until the client gives the connection up for good, which it should never do. */
async function serve(nc: NatsConnection, handlers: Handlers): Promise<void> {
  const statuses = nc.status();
  const jsm = await jetstreamManager(nc, { checkAPI: false }); // the check needs more rights
  const server: Server = {
    request: async (subject, payload) =>
      (await nc.request(subject, payload, { timeout: REQUEST_TIMEOUT_MS })).data,
    last: async (subject) =>
      (await jsm.direct.getMessage(MARKET_DATA_STREAM, { last_by_subj: subject }))?.data ?? null,
    roundTripMs: () => nc.rtt(),
  };

  for (const [subject, handle] of Object.entries(handlers.routes)) {
    nc.subscribe(subject, { callback: (error, msg) => (error ? report(error) : deliver(handle, msg)) });
  }
  handlers.onConnected(server);

  for await (const status of statuses) {
    if (status.type === "disconnect") handlers.onLost();
    if (status.type === "reconnect") handlers.onConnected(server);
  }
}

/** One bad message must not stop the page. */
function deliver(handle: Handler, msg: { data: Uint8Array; subject: string }): void {
  try {
    handle(msg.data, msg.subject);
  } catch (error) {
    report(error);
  }
}

const reported = new Set<string>();

/** Once per problem: a bad publisher could otherwise fill the console. */
function report(error: unknown): void {
  const text = String(error);
  if (reported.has(text)) return;
  reported.add(text);
  console.warn("OrderFlow data:", error);
}

async function loadConfig(): Promise<Config> {
  for (let attempt = 0; ; attempt++) {
    try {
      const response = await fetch("/config.json", { cache: "no-store" });
      if (response.ok) return (await response.json()) as Config;
    } catch {
      // The web server is restarting.
    }
    await sleep(retryDelay(attempt));
  }
}
