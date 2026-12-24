# OrderFlow implementation plan

**For:** the coding agent · **Written:** 22 December 2026 · **Design:** [ARCHITECTURE.md](ARCHITECTURE.md), including review comments R1 to R13

Build OrderFlow in the order below. Where this plan and the architecture text disagree, this plan wins, because it already includes the review corrections.

**Deadline:** phase 1 must run before 2 February 2027, when Deribit retires FIX.

## 1. Rules

1. **Work on a new branch**, `feat/ws-ingestion`, cut from `akshat/service-setup`. Do not push, and do not touch the existing stash.
2. **One phase at a time.** A phase is finished only when its "done when" check passes. Run the check and report the real result. *(22 December: the owner asked for phases 2 to 6 to be built at the same time. The checks still apply.)*
3. **Use only the calls in section 4.** They were checked against the library source for the pinned versions. If you need a call that is not listed, read the installed package's source first. Do not write a signature from memory.
4. **Fast-path code** (ingestion, strategy, alerts engine) follows the five latency rules in ARCHITECTURE.md section 3: no database, HTTP, disk, `print` or per-message logging while handling a message.
5. **Never log or print** `DERIBIT_CLIENT_SECRET`, the `public/auth` request, or any access token.
6. **Ask the owner before** deleting a Docker volume or any tracked file not listed in phase 0.
7. **No new dependencies** beyond section 2 without asking.

## 2. Stack

Versions were checked against PyPI, npm and GitHub on 22 December 2026.

### Python 3.12

| Package | Pin | Used for |
|---|---|---|
| `nats-py` | `>=2.17,<3` | NATS and JetStream. Not `nats-core` or `nats-jetstream`. |
| `websockets` | `>=17.4,<18` | Deribit connection |
| `msgspec` | `>=0.23,<0.24` | JSON decoding |
| `protobuf` | `>=7.37,<8` | Message format |
| `uvloop` | `>=0.24; sys_platform != "win32"` | Event loop |
| `asyncpg` | `>=0.32,<0.33` | Postgres (phase 2 onward) |
| `httpx` | `>=0.29,<0.30` | Telegram (phase 5) |
| `click` | `>=8.3` | Command line |
| `prometheus-client` | `>=0.27` | Metrics |
| Dev: `grpcio-tools` | `>=1.86` | Generates protobuf code |
| Dev: `pytest`, `pytest-asyncio`, `ruff` | `>=9.2`, `>=1.5`, latest | Tests and linting |

Remove `quickfix` and `python-dotenv`. Task and Docker Compose already load `.env`.

### Infrastructure

| Tool | Image |
|---|---|
| NATS | `nats:2.15-alpine` |
| TimescaleDB | `timescale/timescaledb:2.32.3-pg17`. Never a tag ending in `-oss`. |
| Prometheus, Grafana | `prom/prometheus:v3.17.0`, `grafana/grafana:13.4.0` |

### Frontend (phase 4)

React 19, TypeScript 7, Vite 8, `@nats-io/nats-core` 3.5, `@nats-io/jetstream` 3.5, `@bufbuild/protobuf` 2.17, `lightweight-charts` 5.4.

### Where to run it

`uvloop` does not support native Windows. Run the services in Docker, or in WSL2 from a folder inside the Linux filesystem. The repository is currently under `/mnt/c`, where file access from WSL2 is slow.

## 3. Repository layout

**Changed on 22 December 2026:** the owner asked for a monorepo, so this replaces the original single-package layout. Paths elsewhere in this plan that start with `src/orderflow/` now sit in the matching package or service.

```
OrderFlow/                       uv workspace, one lockfile
├── packages/                    shared libraries
│   ├── contracts/               orderflow.v1: .proto file and generated code
│   ├── common/                  orderflow.common: settings, subjects, streams, NATS, metrics, runtime
│   └── cli/                     orderflow.cli: the `orderflow` command
├── services/                    one folder per microservice
│   └── ingestion/               orderflow.ingestion
│       ├── pyproject.toml       its own dependencies and version
│       ├── src/orderflow/ingestion/
│       └── tests/
├── infra/                       NATS config; later SQL migrations, Prometheus, Grafana
├── tests/integration/           tests that need real NATS
├── web/                         dashboard (phase 4)
├── Dockerfile                   one file, builds any service
├── docker-compose.yml
└── docs/
```

Inside the ingestion service: `config.py`, `feed.py` (the `Feed` and `Sink` protocols), `publisher.py`, `service.py`, and `deribit/` with `messages.py`, `mapper.py` and `feed.py`.

Structure rules:

- A service imports from `orderflow.common` and `orderflow.v1` only, never from another service. Services talk through NATS.
- Each service has its own settings class, and `service.py` with `async def run(settings) -> None` and `async def main() -> None`. The `orderflow` command is the only entry point and finds services through the `orderflow.services` entry-point group.
- `orderflow` is a namespace package shared by several distributions, so no `orderflow/__init__.py` may exist.
- Subjects are built only in `orderflow.common.subjects`. No subject string is written by hand anywhere else.
- Pure logic (mappers, candle maths, alert rules, strategies, P&L) lives in functions and classes with no I/O, so unit tests need no NATS and no database.

## 4. Verified calls

### 4.1 `nats-py` 2.17.0

Checked against the source at tag `v2.17.0`.

```python
import asyncio
import nats
import nats.errors
from nats.js.api import (AckPolicy, ConsumerConfig, DeliverPolicy, DiscardPolicy,
                         RetentionPolicy, StorageType, StreamConfig)
from nats.js.errors import NotFoundError

nc = await nats.connect(
    servers=settings.nats_url,
    user=settings.nats_user,
    password=settings.nats_password,
    name="ingestion",
    max_reconnect_attempts=-1,     # default is 60, -1 never gives up
    reconnect_time_wait=1,         # seconds
    error_cb=on_error,             # all four callbacks must be `async def`
    disconnected_cb=on_disconnected,
    reconnected_cb=on_reconnected,
    closed_cb=on_closed,
)

await nc.publish(subject, payload)                 # core publish: buffers and returns
sub = await nc.subscribe(subject, cb=handler)      # handler: async def handler(msg) -> None
reply = await nc.request(subject, payload, timeout=2.0)
await nc.drain()                                   # on shutdown

js = nc.jetstream()
```

Streams (`max_age` is in **seconds**; the client converts to nanoseconds):

```python
config = StreamConfig(
    name="MARKETDATA",
    subjects=["marketdata.>"],
    retention=RetentionPolicy.LIMITS,
    storage=StorageType.FILE,
    discard=DiscardPolicy.OLD,
    max_age=24 * 3600,
    max_bytes=5 * 1024**3,
    allow_direct=True,
    num_replicas=1,
)
try:
    await js.stream_info(config.name)
except NotFoundError:
    await js.add_stream(config=config)
else:
    await js.update_stream(config=config)
```

Durable pull consumer:

```python
sub = await js.pull_subscribe(
    subject="marketdata.quote.>",
    durable="recorder-quotes",
    stream="MARKETDATA",
    config=ConsumerConfig(ack_policy=AckPolicy.EXPLICIT, ack_wait=60, max_ack_pending=5000),
)
try:
    msgs = await sub.fetch(batch=1000, timeout=0.5)
except (nats.errors.TimeoutError, asyncio.TimeoutError):
    msgs = []                      # nothing waiting: normal, fetch again
for msg in msgs:
    ...
    await msg.ack()                # also: msg.nak(delay=seconds), msg.term(), msg.in_progress()
# msg.metadata.sequence.stream, msg.metadata.num_delivered, msg.metadata.timestamp
```

Ordered consumer that starts at a time (candles restart):

```python
sub = await js.subscribe(
    subject="marketdata.trade.>",
    stream="MARKETDATA",
    cb=on_trade,
    ordered_consumer=True,
    config=ConsumerConfig(deliver_policy=DeliverPolicy.BY_START_TIME, opt_start_time=start),
)   # `start` is a timezone-aware datetime, not a number
```

Publish that waits for the stream to confirm (alerts only): `ack = await js.publish(subject, payload, timeout=2.0)`.

**Do not use:** anything from `nats.client` or `nats.jetstream`. Those belong to the other packages.

### 4.2 `websockets` 17

Checked against the official reference.

```python
import asyncio
import time
from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed

async with connect(url, compression=None, open_timeout=10, max_size=4 * 1024 * 1024) as ws:
    await ws.send(json_text)                        # str is sent as a text frame
    async with asyncio.timeout(15):                 # recv() has no timeout argument
        frame = await ws.recv(decode=False)         # bytes, skips UTF-8 decoding
    recv_ns = time.time_ns()                        # first statement after recv
```

`ws.recv` raises `ConnectionClosed` when the socket closes. Write the reconnect loop by hand (section 5, phase 1). Do not use the built-in `async for ws in connect(...)` loop, because its waits grow to 60 seconds.

### 4.3 `msgspec`

The documentation site was unreachable on the review day, so this part came from library knowledge. Phase 1 corrected it: msgspec 0.23 rejects real objects for a `msgspec.Raw | None` field, so the default is an empty `msgspec.Raw()`.

```python
import msgspec

class Params(msgspec.Struct):
    channel: str = ""
    type: str = ""                          # set on heartbeat messages
    data: msgspec.Raw = msgspec.Raw()       # decoded later by channel

class Frame(msgspec.Struct):
    method: str = ""
    params: Params | None = None
    id: int | None = None
    result: msgspec.Raw = msgspec.Raw()
    error: msgspec.Raw = msgspec.Raw()

frame_decoder = msgspec.json.Decoder(Frame)     # build once at import, reuse
frame = frame_decoder.decode(raw_bytes)
```

Unknown JSON fields are ignored by default, so structs list only the fields we use.

### 4.4 Deribit JSON-RPC

Checked against Deribit's documentation.

| Item | Value |
|---|---|
| URL | `wss://www.deribit.com/ws/api/v2` (production), `wss://test.deribit.com/ws/api/v2` (test) |
| Request shape | `{"jsonrpc":"2.0","id":N,"method":"…","params":{…}}` |
| Heartbeat | `public/set_heartbeat`, params `{"interval": 30}`. 10 is the minimum, and Deribit recommends 30 to 60. |
| Server check | Arrives as `method: "heartbeat"`, `params.type: "test_request"`. Answer with `public/test` and empty params. |
| Login | `public/auth`, params `{"grant_type":"client_credentials","client_id":…,"client_secret":…,"scope":"connection"}`. It authenticates the whole connection. |
| Subscribe | `public/subscribe`, params `{"channels":[…]}`. One request for all channels. The result is the list of channels accepted. |
| Data | Arrives as `method: "subscription"`, with `params.channel` and `params.data` |
| Limits | Subscribe allows a burst of 10 requests, then about 3 a second. Up to 500 channels in one request. |

Channels and field mapping:

| Channel | `data` shape | Protobuf mapping |
|---|---|---|
| `quote.{symbol}` | Object | `timestamp` → `meta.exchange_ts_ms`, `best_bid_price` → `bid_px`, `best_bid_amount` → `bid_sz`, `best_ask_price` → `ask_px`, `best_ask_amount` → `ask_sz` |
| `trades.{symbol}.raw` (or `.100ms` without a key) | **Array** of trades. Publish one `Trade` per element. | `timestamp` → `meta.exchange_ts_ms`, `trade_id`, `trade_seq`, `price`, `amount`, `direction` (`buy`/`sell`) → `side`, `starbase_timestamp` (optional) → `match_ts_ns` |
| `ticker.{symbol}.100ms` | Object | `timestamp` → `meta.exchange_ts_ms`, `mark_price`, `index_price`, `open_interest`, `current_funding`, `stats.volume` → `volume_24h`, `stats.volume_usd` → `volume_24h_usd` |

Give every optional field a default of 0 in its struct. All Deribit timestamps are milliseconds, except `starbase_timestamp`, which is nanoseconds.

### 4.5 TimescaleDB 2.32

Checked against the official reference.

```sql
SELECT create_hypertable('quotes', by_range('time', INTERVAL '1 day'));
ALTER TABLE quotes SET (timescaledb.enable_columnstore,
                        timescaledb.segmentby = 'symbol',
                        timescaledb.orderby   = 'time DESC');
CALL   add_columnstore_policy('quotes', after => INTERVAL '7 days');     -- CALL, not SELECT
SELECT add_retention_policy('quotes', drop_after => INTERVAL '30 days'); -- SELECT, not CALL
```

**Do not use:** `CREATE TABLE … WITH (tsdb.hypertable)`, `timescaledb.compress`, or `add_compression_policy`. The first adds a compression policy we do not want, and the other two are deprecated.

### 4.6 Browser NATS client 3.5

Checked against the source, except the full option list of `wsconnect`, which comes from the README.

```ts
import { wsconnect } from "@nats-io/nats-core";
import { jetstreamManager } from "@nats-io/jetstream";

const nc = await wsconnect({
  servers: "ws://localhost:8080",
  user, pass,
  maxReconnectAttempts: -1,          // default is 10
});
const sub = nc.subscribe("marketdata.quote.>");
for await (const m of sub) { /* m.data is a Uint8Array */ }

const reply = await nc.request("api.history.candles", payload, { timeout: 2000 });

const jsm = await jetstreamManager(nc, { checkAPI: false });   // required, see R5
const last = await jsm.direct.getMessage("MARKETDATA", { last_by_subj: subject });  // null if none
```

**Do not use:** `jetstreamManager(nc)` without `checkAPI: false`, or `getLastMessagesFor`. The `web` user's permissions reject both.

## 5. Phases

### Phase 0: clean the repository

1. Create the branch. Commit `docs/` as the first commit.
2. Delete with `git rm`: everything under `src/orderflow/cli/`, and `specs/FIX44.xml`. Nothing there is reused (ARCHITECTURE.md, R13).
3. Rewrite `pyproject.toml`: `requires-python = ">=3.12,<3.13"`, the dependencies from section 2, a `dev` dependency group, a `[build-system]` using hatchling with `packages = ["src/orderflow"]`, and `[project.scripts] orderflow = "orderflow.cli:main"`.
4. Run `uv lock`, then `uv sync`. Set `flake.nix` to Python 3.12 packages.
5. Rewrite `taskfile.yml` with these tasks: `infra`, `setup`, `migrate`, `run`, `proto`, `test`, `lint`, `probe`, `stop`. Remove `install` and `clean`.
6. Fix `.gitignore`: remove the trailing spaces after `.env` and `env`, and add `.venv/`, `node_modules/`, `web/dist/`.
7. Add `.env.example`. Update `README.md` to the new commands.

**Done when:** `uv sync` succeeds, `uv run ruff check .` passes, and `uv run orderflow --help` prints the command list.

### Phase 1: ingestion

**1. Protobuf.** Write `proto/orderflow/v1/orderflow.proto` from ARCHITECTURE.md section 5, with the four R3 changes. Generate with:

```
task proto
```

This writes `packages/contracts/src/orderflow/v1/orderflow_pb2.py`, imported as `from orderflow.v1 import orderflow_pb2 as pb`. Add `src/orderflow/v1/__init__.py`. Commit the generated files. After generating, import the module once. If protobuf reports a version mismatch between the generated code and the runtime, raise the `protobuf` pin to match.

**2. NATS.** Write `infra/nats/nats.conf` from ARCHITECTURE.md section 9, unchanged. In `docker-compose.yml`:

- Remove the top-level `version` key.
- Start NATS with `command: ["-c", "/etc/nats/nats.conf"]` and mount the config read-only.
- Publish ports as `127.0.0.1:4222:4222`, `127.0.0.1:8222:8222`, `127.0.0.1:8080:8080`. Drop 6222.
- Pass `NATS_SVC_PASSWORD` and `NATS_WEB_PASSWORD` into the NATS container.

The old `nats-data` volume holds a `MARKETDATA` stream with the wrong subjects. Ask the owner, then remove it with `docker compose down -v`.

**3. Common code.**

- `config.py`: a frozen `Settings` dataclass built by `Settings.from_env()`. A missing required variable raises an error naming it. `deribit_client_id` and `deribit_client_secret` are optional.
- `subjects.py`: `quote(exchange, symbol)`, `trade(…)`, `ticker(…)`, `feed_status(exchange)`. Reject a symbol containing `.`, `*`, `>` or a space, because those break NATS subjects.
- `natsio.py`: `connect_nats(settings, name)` as in section 4.1. The error callback counts slow-consumer errors in a metric.
- `streams.py`: the five streams from ARCHITECTURE.md section 5 and `ensure_streams(js)`. `orderflow setup` calls it.
- `runtime.py`: `run_service(main)` uses `uvloop.run` when available and `asyncio.run` on Windows. It turns SIGINT and SIGTERM into task cancellation, and the service drains NATS in a `finally` block.
- `metrics.py`: `start_metrics(settings)`, and one histogram helper with buckets from 50 microseconds to 100 ms.

**4. Feed interface** (`ingestion/feed.py`):

```python
class Feed(Protocol):
    exchange: str
    async def run(self, sink: "Sink") -> None: ...    # returns only on cancellation

class Sink(Protocol):
    async def on_quote(self, quote: pb.Quote) -> None: ...
    async def on_trade(self, trade: pb.Trade) -> None: ...
    async def on_ticker(self, ticker: pb.Ticker) -> None: ...
    def on_connected(self, raw_trades: bool) -> None: ...
    def on_disconnected(self) -> None: ...
```

**5. Deribit feed** (`ingestion/deribit/feed.py`). One connection, one receive loop, no second reader task.

- **Outer loop:** `while True`, open the connection and run a session. On `ConnectionClosed`, `TimeoutError` or `OSError`, call `sink.on_disconnected()`, wait, and retry. Waits start at 0.5 seconds, double up to 7 seconds, with up to 50% random jitter. Reset to 0.5 only after a session that stayed healthy for 60 seconds. After error 10028 or HTTP 429, wait at least 60 seconds.
- **Session start:** send `public/set_heartbeat` (id 1). If credentials exist, send `public/auth` (id 2).
- **Responses are handled inside the receive loop by `id`.** Never wait for a specific reply, because data frames arrive in between.
  - Auth succeeded, or there are no credentials: send `public/subscribe` (id 3) with all channels.
  - Auth failed: log the error code only, then subscribe with `.100ms` trades. After code 13004 (invalid credentials), do not send `public/auth` again until the service restarts.
  - Subscribe result: compare the returned channel list with the requested one. If a `raw` channel is missing, fall back to `.100ms`. Then call `sink.on_connected(raw_trades)`.
- **Per frame:** take `recv_ns` first, decode the `Frame`, then branch on `method`:
  - `subscription`: pick the decoder by channel prefix, map to protobuf, call the sink.
  - `heartbeat` with type `test_request`: send `public/test`.
  - Anything else: ignore.
- A frame that fails to decode is counted and skipped. It never ends the session.

**6. Publisher** (`ingestion/publisher.py`). Implements `Sink`. It keeps a `dict[str, int]` of sequence numbers per subject and a `run_id` set once from `time.time_ns()` at start. For each message it sets `seq` and `pub_ts_ns`, serialises, and calls `nc.publish`. It never uses `js.publish`.

**7. Status loop** (`ingestion/service.py`). A separate task publishes `FeedStatus` on `status.feed.deribit` every second, whether connected or not.

**8. Metrics.** Counters: messages by type and symbol, requests sent to the exchange by method, reconnects, decode errors, `trade_seq` jumps. Histograms: `exchange_ts_ms` to `recv_ts_ns`, and `recv_ts_ns` to `pub_ts_ns`.

**9. Latency probe** (`tools/latency_probe.py`, run as `orderflow probe`). It subscribes to `marketdata.>`, collects `time.time_ns() - meta.recv_ts_ns` for a set number of messages, and prints the count, p50, p99 and maximum. Run it inside the Compose network, so the Docker port mapping is not part of the number.

**10. Tests.**

- Record at least 20 real frames per channel into `tests/fixtures/deribit/`, including a trades frame with several trades, a quote with an empty side, a `test_request`, and an error response.
- Unit: every fixture decodes and maps to the expected protobuf. Sequence numbers rise by 1 per subject. The subject builder rejects bad symbols.
- Integration, with real NATS in Docker: a fake `Feed` pushes 10,000 messages, a subscriber receives all of them in order, and the `MARKETDATA` stream holds 10,000.

**Done when:**

- It runs for 24 hours against production with no unhandled exception.
- Dropping the connection by force leads to a reconnect and resumed data within 15 seconds, and `status.feed` shows the gap.
- `orderflow probe` reports p99 under 3 ms.
- The run confirms or corrects the three open points in section 6.

### Phase 2: recorder

1. Add the `timescaledb` service to Compose: the image from section 2, port `127.0.0.1:5432:5432`, environment `PGDATA=/pgdata`, and a named volume mounted at `/pgdata`.
2. Write `infra/db/migrations/0001_init.sql`. Start from ARCHITECTURE.md section 7 and apply all of R7:
   - Add `trade_seq bigint` to `trades` and `volume_24h_usd double precision` to `tickers`.
   - Rename `candles.interval` to `timeframe`, in the primary key too.
   - Add the two tables below.
   - Add the three statements from section 4.5 for `quotes`, `trades` and `tickers`. The retention policy applies to `quotes` and `tickers` only.

   ```sql
   CREATE TABLE alert_events (
     alert_id  text PRIMARY KEY,
     time      timestamptz      NOT NULL,
     rule_id   bigint           NOT NULL,
     exchange  text             NOT NULL,
     symbol    text             NOT NULL,
     value     double precision NOT NULL,
     threshold double precision NOT NULL
   );

   CREATE TABLE signals (
     signal_id      text PRIMARY KEY,
     time           timestamptz      NOT NULL,
     strategy       text             NOT NULL,
     exchange       text             NOT NULL,
     symbol         text             NOT NULL,
     side           smallint         NOT NULL,
     amount         double precision NOT NULL,
     ref_price      double precision NOT NULL,
     source_recv_ns bigint           NOT NULL,
     expires_ns     bigint           NOT NULL
   );
   ```
3. `orderflow migrate`: create `schema_migrations(version text primary key, applied_at timestamptz)` if missing, then apply each unapplied file in name order, one transaction per file.
4. Recorder: one task per durable consumer, with the settings in section 4.1. For each batch:
   - Decode every message. One that fails to decode gets `msg.term()` and a counter.
   - Insert the batch with `executemany` and `ON CONFLICT DO NOTHING`, inside `async with conn.transaction()`.
   - Ack every message only after the transaction commits.
   - The `time` column is `datetime.fromtimestamp(exchange_ts_ms / 1000, tz=timezone.utc)`.
   - Track the last `seq` per subject and `run_id`, and count gaps.
5. On a database error, do not ack. Wait 1 second and retry the same batch. JetStream redelivers after `ack_wait`.

**Done when:** killing the recorder mid-run and restarting it gives, for a fixed time window, the same row count in `quotes` as messages in the stream, with no duplicate keys.

### Phase 3: candles and history

1. `candles/aggregator.py`: a pure class. `on_trade(trade)` and `on_time(now_ms)` return the candles to publish. It takes time as an argument and never reads the clock. Rules are in ARCHITECTURE.md section 6.3, plus R10.
2. `candles/service.py`: the ordered consumer from section 4.1. A timer calls `on_time` every 250 ms. Publish to `candles.live.…` and `candles.closed.…` with core publish.
3. Add the `recorder-candles` consumer on the `CANDLES` stream.
4. `history/service.py`: `nc.subscribe("api.history.candles", queue="history", cb=…)`. Decode the request, query at most 1,000 rows, and reply with `await msg.respond(payload)`. Add `HistoryRequest` and `HistoryReply` messages to the proto file.

**Done when:** for one hour of data, every closed 1-minute candle equals the result of an SQL query over the `trades` table.

### Phase 4: dashboard

Build as ARCHITECTURE.md section 6.8, using only the calls in section 4.6. Generate TypeScript from the same proto file with `@bufbuild/protoc-gen-es`.

**Done when:** prices show within 1 second of page load, and a "stale" banner appears within 3 seconds of stopping ingestion.

### Phase 5: alerts and notifier

Build as ARCHITECTURE.md section 6.4. The crossing logic is a pure class. The engine publishes fired alerts with `js.publish` in a background task. Add the `recorder-alerts` consumer writing to `alert_events`.

**Done when:** one price crossing produces exactly one Telegram message and one `alert_events` row.

### Phase 6: strategy and paper trading

Build as ARCHITECTURE.md sections 6.5 and 6.6, with R4. Add the `recorder-signals` consumer writing to `signals`. Paper fills and the position update happen in one database transaction, keyed by `signal_id`.

**Done when:** a live run and a replay of the same recorded data produce the same list of signals.

## 6. Open points to settle in phase 1

Deribit's documentation leaves these unclear. Check each against the live system and write the answer into ARCHITECTURE.md.

| # | Question | How to check | If the answer is no |
|---|---|---|---|
| 1 | Does `public/subscribe` accept `raw` channels after `public/auth`? | Look at the subscribe result | Use `private/subscribe` |
| 2 | Do `raw` subscriptions survive when the access token expires? | The 24-hour run. Note `expires_in` from the auth reply. | Refresh with `public/auth` and `grant_type: refresh_token` before expiry |
| 3 | Is `trade_seq` consecutive per instrument? | The `trade_seq` jump counter over 24 hours | Keep it as a metric only |

## 7. Not in this plan

Real-money orders, colocation, Starbase, a second exchange, replay tooling and the full order book. They stay in ARCHITECTURE.md section 6.9.
