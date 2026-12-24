# OrderFlow architecture

**Status:** all services are built. The 24-hour run is still to be done. · **Written:** 22 December 2026 · **Updated:** 24 December 2026

OrderFlow takes live market data from Deribit, publishes it once to NATS, and lets independent services use it: a recorder, candles, alerts, strategies, paper trading and a web dashboard. The main design goal is low latency.

## 0. Review of this document (22 December 2026)

Every claim below was rechecked against the repository, Deribit's documentation, the library source code and the package registries. Comments are marked **[R1]** to **[R13]** and repeated at the place they apply. The original text is unchanged. The build steps are in [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md).

**Verdict:** the design is sound and the WebSocket decision is correct. Three corrections change what gets built (R2, R5, R7). The rest tighten details.

| # | Section | Level | Correction |
|---|---|---|---|
| R1 | 1 | Confirmed | FIX is retired on 2 February 2027 for market data and order entry. Deribit also states FIX and WebSocket have the same market-data latency, so FIX was never the faster choice. |
| R2 | 6.1, 16 | **Must fix** | `trades.{symbol}.100ms` batches trades for up to 100 ms. Use `trades.{symbol}.raw`, which needs an authenticated connection and so a production API key. |
| R3 | 5 | **Must fix** | Deribit timestamps are milliseconds, so `exchange_ts_us` is renamed `exchange_ts_ms`. `Trade` gains `trade_seq` and `match_ts_ns`. `Ticker` gains `volume_24h_usd`. `FeedStatus` gains `raw_trades`. |
| R4 | 6.5 | Should fix | "No trades were missed" had no definition. It is now a gap in `meta.seq`, plus the NATS slow-consumer error. |
| R5 | 6.8, 9 | **Must fix** | The dashboard's last-value fetch fails as written: `jetstreamManager(nc)` first calls `$JS.API.INFO`, which the `web` user may not publish to. Pass `checkAPI: false`. |
| R6 | 6.1 | Should fix | The 25-second silence check is too slow for a 10-second heartbeat. Use 15 seconds. Turn off WebSocket compression. |
| R7 | 7 | **Must fix** | No compression, no place for alert and signal history, and the wrong image tag would lose retention. Seven changes are listed in section 7. |
| R8 | 8 | Should fix | Versions rechecked. Use only `nats-py`, not the newer `nats-core` package in the same repository. Pin one Python version. TimescaleDB is confirmed as the database. |
| R9 | 6.2 | Should fix | Recorder consumer settings were unspecified: one durable consumer per message type, explicit limits, and two timeout exceptions to catch. |
| R10 | 6.3 | Should fix | Volume units differ by contract type. Restart recovery needs an ordered consumer that starts by time. |
| R11 | 5 | Should fix | Nothing said which process creates the streams. One `orderflow setup` command owns them. The old `MARKETDATA` stream must be deleted first. |
| R12 | 13 | Confirmed, one fix | `.env` was never committed. The current `docker-compose.yml` opens ports on all interfaces and must bind to `127.0.0.1`. |
| R13 | 10 | Minor | Extra cleanup found in the repository. |

**Checked and correct as written:** the latency table's conclusions, a stream capturing plain core publishes, the direct-get permission subject, `nats-py` stopping after 60 reconnect attempts, both P&L formulas, the hypertable primary keys, and the package versions in section 8 (three small differences are in R8).

**Not checked:** the latency figures in section 3 were not re-run. They are the author's measurements.

## 0.1 What differs from the original design

The text below is the design. Where the finished services differ, this table is right.

| Topic | As built |
|---|---|
| Order of work | On 22 December the owner asked for all services at once, instead of one phase at a time. |
| Raw trades | On the test exchange, `public/subscribe` accepts `raw` channels after `public/auth`, and the token lasts one year. Not yet checked on production. |
| Browser access to NATS | The browser has its own NATS account and sees only what is exported to it (section 9). Permissions inside one shared account were not enough: a page could have NATS send stored prices to our own subjects. |
| Closed candles | Sent with a JetStream ack and a message id, because each one is sent only once. |
| When a candle closes | The time JetStream stored a trade decides whether it is late. That time is saved with the trade, so reading again after a restart gives the same candles. |
| Candles after a restart | Trades are read again from the start of the previous hour, so a stop of up to an hour loses nothing. |
| Silence | Flat candles stop after an hour without a trade in a symbol. The chart then has a gap, because flat candles would claim that the price stood still. |
| Old alerts | The notifier does not send alerts older than 24 hours. |
| Daily loss limit | Counts realized losses after fees, over all symbols, per UTC day. Unrealized losses do not count. |
| Contract details | Paper trading asks Deribit's `public/get_instrument` once per symbol, ever, and keeps the answer in the `instruments` table. |
| Database scripts | In `packages/database`, next to the code that applies them. They are the current schema; section 7 shows the first draft. |

## 1. Read this first: Deribit is retiring FIX

Deribit will retire its legacy FIX API on **2 February 2027**, about six weeks after this was written. That is the API `raw_fix_client.py` uses. The notice doesn't say whether the testnet goes on the same date.

What Deribit offers instead for market data:

| Option | Reachable over the internet | Latency | Verdict |
|---|---|---|---|
| **JSON-RPC over WebSocket** | Yes | Deribit describes it as comparable to FIX | **Use this** |
| Starbase multicast (SBE over UDP) | No. Needs colocation or a cross-connect in the LD4 data centre in London, or Deribit's AWS multicast service | Lowest | Possible later |
| Starbase FIX Drop Copy | No, private connectivity only | n/a | Reports only, no market data |

**Decision:** ingestion moves to Deribit's WebSocket API. Only ingestion changes. Every other service reads from NATS and never sees the exchange protocol.

> **[R1] Review, confirmed.** Deribit's FIX page gives the same date, and its changelog says the legacy FIX 4.4 API is affected for market data, trading and account queries. The migration guide lists `fix-test.deribit.com` integrations as in scope, but no page gives a separate testnet date.
>
> FIX was also not faster. Deribit's market-data guide says "FIX connections provide the same latency as WebSocket for market data." The only lower-latency feed is Starbase multicast, and Starbase does not support internet connectivity. Staying on FIX would buy no latency and would stop working in six weeks.
>
> Ingestion sits behind a small `Feed` interface (see the plan), so a Starbase adapter can be added later without touching other services.

This also removes several current problems:

- Each `quote` message has both the best bid and best ask, so there is no snapshot and update merging for top of book.
- Trades are available, so candles can have real volume.
- Public production data needs no API key. I received live quotes, tickers and trades from production without logging in.

> **[R2] Review.** True only for the `100ms` and `agg2` intervals. The `raw` interval needs an authenticated connection. See R2 in section 6.1.

## 2. Goals

1. Add as little delay as possible between receiving a price and acting on it.
2. Slow work (databases, HTTP, charts) must never delay fast work.
3. Any service can crash or restart without affecting the others.
4. Every latency claim is measured.

**Not goals for now:** real-money orders, colocation, and competing with professional high-frequency firms.

## 3. Where the time goes

Measured on 22 December 2026 from the development machine (WSL2, NATS in Docker Desktop):

| Step | Median | p99 |
|---|---|---|
| Round trip to Deribit | **189 ms** | not measured |
| NATS core: publish until subscriber receives | 0.6 ms | 1.9 ms |
| NATS core: time the publisher spends in the call | 0.013 ms | 0.06 ms |
| JetStream: time the publisher waits for an ack | 0.8 ms | 2.2 ms |
| Protobuf encode / decode | 0.006 / 0.0006 ms | 0.017 / 0.0008 ms |
| JSON encode / decode (same data) | 0.006 / 0.005 ms | 0.016 / 0.007 ms |

NATS figures use `uvloop`, 5,000 core messages and 2,000 JetStream messages. The protobuf message was 114 bytes and the JSON one 687.

What this tells us:

- **Location matters most.** A one-way trip is roughly 95 ms if both directions are equal. The whole internal pipeline should take 1 to 3 ms. Running on a server in London would save far more than any code change.
- **Don't wait for acks in ingestion.** Core publish holds the publisher for about 0.013 ms instead of 0.8 ms.
- **Python is fast enough for now.** I saw about 18 messages per second from production across the five channels tested.

**Target:** from ingestion receiving a message to strategy handling it, p99 under 3 ms on the development machine.

**Measured in phase 1** (22 December 2026, live Deribit feed, WSL2, inside the Compose network): p50 is about 0.75 ms. p99 is borderline: 2.4 to 2.7 ms in three runs and 10.3 ms in one.

**Measured with every service running** (24 December 2026, Deribit test exchange, same machine, 700 to 1,000 messages per run): p50 is about 1.3 ms and p99 is 5.4, 5.9 and 7.1 ms in three runs. **The 3 ms target is missed on this machine.** Not yet known: how much comes from the machine, from the extra services, and from the test exchange's large trade batches.

About the first measurement:

- Most of the tail is this machine waking idle processes between messages. Keeping the CPUs awake cut p99 from 2.6-3.4 ms to 1.2-1.9 ms with the same code.
- One small message through NATS, without any of our code, already has a p99 of 1.6 to 3.1 ms here.
- Large trade batches are slowest, because the whole batch leaves together.
- Measure again on a native Linux server before changing code for speed. Use `orderflow probe --count 10000` or more: in a short run, one large trade batch decides the p99.

### Latency rules for all services

1. No database, HTTP or disk access while handling a fast-path message.
2. No `print` or per-message logging on the fast path. Use counters.
3. Keep needed state in memory. Load it at startup.
4. If a consumer falls behind on quotes, skip to the newest one.
5. Measure before optimising, and report p50 and p99, not averages.

## 4. Architecture

```
                 Deribit WebSocket
                        │
                  ┌─────▼─────┐
                  │ Ingestion │
                  └─────┬─────┘
                        │ one core NATS publish per event
                  ┌─────▼─────┐
                  │   NATS    │
                  └──┬─────┬──┘
     FAST (core NATS)│     │STORED (JetStream)
        ┌────────────┤     ├────────────┐
   ┌────▼────┐ ┌─────▼──┐ ┌▼────────┐ ┌─▼───────┐
   │Strategy │ │ Alerts │ │Recorder │ │ Candles │
   └────┬────┘ └─────┬──┘ └────┬────┘ └─┬───────┘
        │signals     │alerts   │        │candles
   ┌────▼────┐ ┌─────▼──┐ ┌────▼──────┐ │
   │ Paper   │ │Notifier│ │TimescaleDB│ │
   │ trading │ └─────┬──┘ └────┬──────┘ │
   └─────────┘  Telegram  ┌────▼───┐    │
                          │History │    │
                          └────┬───┘    │
        Dashboard (browser) <──┴────────┘
        connects to NATS over WebSocket
```

Everything a service produces goes back through NATS. Arrows between services are NATS subjects, not direct calls.

**Fast path:** core NATS. Lowest delay, but a disconnected subscriber misses messages.
**Stored path:** JetStream keeps a copy of the same messages, so a service can catch up after a restart.

Ingestion publishes only once. A JetStream stream also captures plain core publishes on its subjects; in my test it stored all 10,000 of 10,000. The trade-off is that ingestion isn't told if storing fails, so messages carry sequence numbers and the recorder checks for gaps.

## 5. Message contract

### Subjects

| Subject | Content | Publisher |
|---|---|---|
| `marketdata.quote.<exchange>.<symbol>` | Best bid and ask | Ingestion |
| `marketdata.trade.<exchange>.<symbol>` | One trade | Ingestion |
| `marketdata.ticker.<exchange>.<symbol>` | Mark price, index, open interest, funding | Ingestion |
| `status.feed.<exchange>` | Feed health, once a second | Ingestion |
| `candles.live.<interval>.<exchange>.<symbol>` | Candle still forming | Candles |
| `candles.closed.<interval>.<exchange>.<symbol>` | Finished candle | Candles |
| `alerts.triggered.<rule_id>` | Alert that fired | Alerts |
| `signals.<strategy>.<exchange>.<symbol>` | Buy or sell signal | Strategy |
| `paper.fill.<strategy>.<exchange>.<symbol>`, `paper.position.<strategy>.<exchange>.<symbol>` | Simulated results | Paper trading |
| `api.history.candles` | Request and reply for chart history | History |
| `api.history.activity` | Request and reply for recent alerts, signals and paper trades | History |
| `control.alerts.reload` | Tells Alerts to reload its rules | Alerts CLI |

Example: `marketdata.quote.deribit.BTC-PERPETUAL`. The exchange is in the name so a second one can be added without breaking anything.

### JetStream streams

| Stream | Subjects | Keep for | Notes |
|---|---|---|---|
| `MARKETDATA` | `marketdata.>` | 24 hours, max 5 GB | `allow_direct` on, so the dashboard can fetch the last value |
| `CANDLES` | `candles.closed.>` | 7 days | |
| `ALERTS` | `alerts.triggered.>` | 7 days | |
| `SIGNALS` | `signals.>` | 7 days | |
| `PAPER` | `paper.>` | 30 days, max 1 GB | |

Limits matter: the current stream has none and would grow until the disk is full.

> **[R11] Review.** Add: streams are created and updated by one command, `orderflow setup`, which runs once before the services start. It calls `stream_info`, then `add_stream` if the stream is missing or `update_stream` if it exists. No service creates a stream. The `MARKETDATA` stream made by the current code has no limits and holds JSON on `marketdata.<symbol>` subjects, so it is deleted before the first run.

### Protobuf schema

Protobuf from the start. It decodes about 8 times faster than JSON here and is about 6 times smaller, and changing format later would touch every service.

```proto
syntax = "proto3";
package orderflow.v1;

message Meta {
  string exchange       = 1;
  string symbol         = 2;
  int64  exchange_ts_us = 3;  // when the exchange created the event
  int64  recv_ts_ns     = 4;  // when ingestion received it
  int64  pub_ts_ns      = 5;  // when ingestion published it
  int64  run_id         = 6;  // changes each time ingestion starts
  uint64 seq            = 7;  // +1 per message, per subject, per run
}

message Quote {
  Meta   meta   = 1;
  double bid_px = 2;  // 0 means that side is empty
  double bid_sz = 3;
  double ask_px = 4;
  double ask_sz = 5;
}

enum Side {
  SIDE_UNSPECIFIED = 0;
  SIDE_BUY         = 1;
  SIDE_SELL        = 2;
}

message Trade {
  Meta   meta     = 1;
  string trade_id = 2;
  double price    = 3;
  double amount   = 4;
  Side   side     = 5;
}

message Ticker {
  Meta   meta            = 1;
  double mark_price      = 2;
  double index_price     = 3;
  double open_interest   = 4;
  double current_funding = 5;
  double volume_24h      = 6;
}

message FeedStatus {
  string exchange    = 1;
  bool   connected   = 2;
  int64  last_msg_ns = 3;
  int64  sent_ns     = 4;
  int64  run_id      = 5;
}

message Candle {
  string exchange     = 1;
  string symbol       = 2;
  string interval     = 3;  // 1s, 1m, 5m, 1h
  int64  open_time_us = 4;
  double open         = 5;
  double high         = 6;
  double low          = 7;
  double close        = 8;
  double volume       = 9;
  uint32 trades       = 10;
  bool   closed       = 11;
}

message AlertTriggered {
  string alert_id     = 1;
  int64  rule_id      = 2;
  string exchange     = 3;
  string symbol       = 4;
  double value        = 5;
  double threshold    = 6;
  int64  triggered_ns = 7;
}

message Signal {
  string signal_id     = 1;
  string strategy      = 2;
  string exchange      = 3;
  string symbol        = 4;
  Side   side          = 5;
  double amount        = 6;
  double ref_price     = 7;
  int64  source_recv_ns = 8;  // recv_ts_ns of the message that caused it
  int64  created_ns    = 9;
  int64  expires_ns    = 10;
}
```

**Changing the schema:** only add fields, never reuse a field number. A breaking change goes on a new subject, such as `marketdata.quote2.…`, until every consumer has moved.

> **[R3] Review.** Four changes to the schema above. Nothing is built yet, so they cost nothing now.
>
> 1. `Meta.exchange_ts_us` becomes `exchange_ts_ms`. Deribit documents `timestamp` as milliseconds on the quote, trades, ticker and book channels. A microsecond name would invite a wrong conversion.
> 2. `Trade` gains `uint64 trade_seq = 6` (Deribit's sequence number within the instrument) and `int64 match_ts_ns = 7` (Deribit's optional `starbase_timestamp` in nanoseconds, 0 when absent).
> 3. `Ticker` gains `double volume_24h_usd = 7`. `volume_24h` maps to `stats.volume` (base currency) and the new field to `stats.volume_usd`.
> 4. `FeedStatus` gains `bool raw_trades = 6`, so consumers can see when ingestion fell back to the 100 ms trade channel.
>
> Deribit's ticker page says `open_interest` is reported with an 8-hour delay. Do not use it as a live signal.

Timestamps are nanoseconds from the system clock. Differences are reliable between services on one machine. Comparing with exchange time also includes clock error, so treat that number as approximate.

## 6. Services

Each service is its own process, container and Python package in one monorepo (section 10).

### 6.1 Ingestion (fast)

**Job:** turn Deribit messages into protobuf and publish them.

- **Channels per symbol:** `quote.{symbol}`, `trades.{symbol}.100ms`, `ticker.{symbol}.100ms`
- **Symbols:** `BTC-PERPETUAL`, `ETH-PERPETUAL`, `SOL_USDC-PERPETUAL`, set by configuration
- **Subscribing:** all channels in one request, because subscribe calls are rate limited
- **Heartbeat:** call `public/set_heartbeat` with 10 seconds and answer every `test_request` with `public/test`. Otherwise Deribit closes the connection.
- **Reconnecting:** if nothing arrives for 25 seconds, or the socket closes, reconnect with waits growing from 0.5 to 10 seconds plus random jitter
- **Per message:** timestamp on arrival, decode with `msgspec`, build protobuf, core publish
- **Status:** publish `status.feed.deribit` every second, even when disconnected

> **[R2] Review, must fix.** `trades.{symbol}.100ms` holds trades for up to 100 ms before sending them. That is about 30 times the 3 ms budget for the whole internal pipeline, and the strategy reads trades.
>
> - Use `trades.{symbol}.raw`. Deribit allows `raw` only on an authenticated connection, so ingestion calls `public/auth` with `grant_type: client_credentials` on the socket before subscribing.
> - Keep `ticker.{symbol}.100ms`. Deribit sends ticker updates at most once per 100 ms even on `raw`, so `raw` gains nothing there.
> - Keep `quote.{symbol}`. It has no interval setting.
> - This needs a **production** API key with read-only scope. The key in `.env` is used against the test host today, and test and production accounts are separate.
> - Without a key, ingestion subscribes to `trades.{symbol}.100ms`, logs a warning once, and sets `raw_trades = false` in `status.feed`.
> - Deribit's docs do not say outright that `public/subscribe` accepts `raw` channels after `public/auth`. Phase 1 checks this first. If it is refused, use `private/subscribe`.
>
> **[R6] Review.** Three details on the connection:
>
> - 10 seconds is the lowest heartbeat Deribit accepts (10 to 300). The server closes the socket after 20.5 seconds without a JSON message from the client. WebSocket ping frames do not count.
> - With a 10-second heartbeat the server sends something at least every 10 seconds, so waiting 25 seconds to declare the feed dead is too long. Reconnect after 15 seconds of silence.
> - Pass `compression=None` to `websockets.connect`. The default is `deflate`, which costs CPU on every message. `recv()` has no timeout argument, so the silence check wraps it in `asyncio.timeout(15)`.

#### Limiting calls to Deribit

Prices are pushed to us after one subscribe request, so receiving data makes no calls. Only connecting and keeping the connection alive does.

| Limit | Value |
|---|---|
| Normal request | 500 credits each, about 20 a second |
| `public/subscribe` | 3,000 credits each, about 3 a second |
| Connections | 32 per IP address |
| Sessions | 16 per API key |
| Going over | Error 10028 and a disconnect. Repeated errors can get the IP address banned. |

What ingestion does:

- **One connection for all symbols.** Three calls at start with a key (heartbeat, login, subscribe), two without. If raw trades are refused, one extra subscribe.
- **Heartbeat every 30 seconds, not 10.** Deribit's usage policy recommends 30 to 60. This replaces the 10 seconds above and in R6. It cuts keep-alive calls from about 8,600 to 2,900 a day.
- **Silence limit stays at 15 seconds.** Prices normally arrive several times a second, so 15 quiet seconds already means the feed is dead.
- **Reconnect waits reset only after 60 healthy seconds**, so an unstable connection can't cause a burst of calls.
- **The longest reconnect wait is 7 seconds, not 10.** Random jitter adds up to half, and 10 seconds could miss the 15-second recovery target.
- **After a rate-limit error (10028 or HTTP 429), wait at least 60 seconds.**
- **A rejected API key is not sent again** until the service restarts.
- **Every call is counted** in `orderflow_ingestion_exchange_requests_total`.

Only ingestion talks to Deribit's price feed. Adding more services or dashboards adds no calls, because they all read from NATS.

Sources: [rate limits](https://docs.deribit.com/articles/rate-limits.md), [connections](https://docs.deribit.com/articles/connection-management-best-practices.md), [usage policy](https://docs.deribit.com/articles/api-usage-policy.md).

**To check in phase 1:** Deribit doesn't document how often `quote` updates. I saw 4 to 5 per second per symbol. The `book.{symbol}.raw` channel sends every book change but needs an API key and local book-keeping. We compare both, and switch only if `quote` is measurably slower.

### 6.2 Recorder (stored)

**Job:** save everything to TimescaleDB. It is the only service that writes market data to the database.

- Durable pull consumers on `MARKETDATA` and `CANDLES`
- Fetch up to 1,000 messages or wait 500 ms, whichever comes first
- Write each batch in one transaction with `INSERT … ON CONFLICT DO NOTHING`, then ack
- If it crashes before the ack, JetStream sends the batch again and the primary key drops duplicates
- Compare `seq` values within a `run_id`, and count and log any gap

> **[R9] Review.** Settings the text leaves open:
>
> - One durable pull consumer per message type, each with a `filter_subject`: `recorder-quotes`, `recorder-trades`, `recorder-tickers`, `recorder-candles`. Every batch then has one shape and one `INSERT`.
> - `ack_policy` explicit, `ack_wait` 60 seconds, `max_ack_pending` 5,000. The server default for `max_ack_pending` is 1,000, the same as the batch size, which leaves no room.
> - An empty fetch is normal. In `nats-py` 2.17 it surfaces as `nats.errors.TimeoutError` or as `asyncio.TimeoutError`, depending on the path. Catch both and fetch again.

If the database is down, messages wait in JetStream for up to 24 hours. At much higher volumes (roughly 10,000 rows a second), switch to `COPY` into a staging table.

### 6.3 Candles (stored)

**Job:** build 1s, 1m, 5m and 1h candles from trades.

- Keep one open candle per symbol and interval in memory. Each trade updates high, low, close and volume.
- Assign trades by exchange time, not arrival time
- Close a candle 1 second after its interval ends, to allow for late trades. Count trades that arrive later still.
- With no trades in an interval, publish a flat candle at the last close with zero volume
- Publish the forming candle at most 4 times a second, and the final one once
- **After a restart:** re-read trades from JetStream from the start of the oldest open interval. Republished candles overwrite nothing, because the recorder ignores duplicates.

> **[R10] Review.**
>
> - Deribit's `amount` is in USD for `BTC-PERPETUAL` and `ETH-PERPETUAL` and in the base coin for `SOL_USDC-PERPETUAL`. Candle volume therefore has a different unit per symbol. Store it as received and never add or compare it across symbols. The dashboard labels the unit, taken from `public/get_instruments`.
> - For the restart, use an ordered consumer with `deliver_policy=DeliverPolicy.BY_START_TIME` and `opt_start_time` set to a `datetime` at the start of the current 1-hour interval. A durable consumer is not needed, because the position is recomputed from time.

### 6.4 Alerts and Notifier

Two processes, so a slow Telegram call never blocks price checks.

**Alerts (fast)**
- Loads rules from Postgres at startup into a dictionary keyed by symbol
- **Rule types:** price above or below, spread wider than, percentage move within a time window
- Fires only when a value *crosses* the threshold. It must move back past a small margin before it can fire again, and each rule has a cooldown.
- Publishes with a JetStream ack in a background task, since a fired alert must not be lost
- Rules are managed from the command line at first. It writes to Postgres, then publishes `control.alerts.reload`.

**Notifier (stored)**
- Durable consumer on `ALERTS`, sends to Telegram with `httpx`, and acks only after success
- Retries with growing waits, and gives up after 5 tries
- A crash between sending and acking can cause a duplicate message. That is better than a missing one.

### 6.5 Strategy (fast)

**Job:** turn market data into signals as quickly as possible.

- Reads `marketdata.quote.>` and `marketdata.trade.>` directly. It never waits for the candles service.
- Quotes go into a one-slot holder per symbol, so a slow strategy always sees the newest quote. Trades are never skipped, because they feed running totals.
- Strategies are plain classes with no network, database or clock access:

```python
class Strategy(Protocol):
    def on_quote(self, quote: Quote) -> Signal | None: ...
    def on_trade(self, trade: Trade) -> Signal | None: ...
    def reset(self) -> None: ...
```

The same class therefore runs live and against recorded data, with the same results.

**First strategy:** bid/ask size imbalance, filtered by a short moving average. It is there to prove the pipeline works and is not expected to make money.

**Safety checks before any signal:**
- The feed is connected and `status.feed` is less than 3 seconds old
- The quote reached us less than 50 ms ago
- `run_id` hasn't changed and no trades were missed. Otherwise call `reset()` and warm up again.

> **[R4] Review.** "No trades were missed" is defined as:
>
> 1. `meta.seq` on each trade subject rises by exactly 1 within a `run_id`. A jump means a message was lost between ingestion and the strategy.
> 2. The `nats-py` `error_cb` has not reported a slow-consumer error on the subscription.
>
> Deribit's `trade_seq` is a third signal, but its docs do not say the numbers are consecutive, and delayed block trades can arrive out of order. Phase 1 counts `trade_seq` jumps as a metric only. It is wired into `reset()` only if a 24-hour run shows no false alarms.
>
> The 50 ms freshness check uses the clock, so it lives in the runner, not in the strategy class. Replay skips it.

**If we ever need it faster:** run the strategy inside the ingestion process, which removes the roughly 0.6 ms NATS hop. That isn't worthwhile while the network takes about 95 ms.

### 6.6 Paper trading (stored)

**Job:** simulate what would have happened if signals were real orders.

- Durable consumer on `SIGNALS`. Not losing a signal matters more here than saving under a millisecond.
- Ignores signals past `expires_ns` (1 second by default), so a restart doesn't trade on old ones
- Fills at the first bid or ask seen after a simulated delay (100 ms by default), limited to the size shown, minus fees
- Uses `signal_id` to make sure each signal is filled at most once
- Enforces a maximum position and a daily loss limit
- Saves fills and positions to Postgres, and uses `Decimal` for money

**P&L depends on the contract type.** `BTC-PERPETUAL` and `ETH-PERPETUAL` are inverse contracts: size is in USD and profit is in the coin. `SOL_USDC-PERPETUAL` is linear, with profit in USDC.

- Inverse, long: `size_usd × (1/entry − 1/exit)`
- Linear, long: `size × (exit − entry)`

Contract details come from Deribit's `public/get_instruments`, not from hardcoded values.

### 6.7 History

A small service that answers `api.history.candles` requests from TimescaleDB, up to 1,000 candles at a time. It lets the dashboard load old candles without touching the database.

### 6.8 Dashboard

- Connects straight to NATS over WebSocket. Browsers can't use NATS's normal TCP port.
- **On load:** subscribe first, then fetch the last quote per symbol from JetStream, then keep whichever is newer. The screen is never blank and no update is missed.

> **[R5] Review, must fix.** In `@nats-io/jetstream` 3.5, `jetstreamManager(nc)` sends a request to `$JS.API.INFO` before it returns. The `web` user in section 9 may not publish there, so the call fails and the last-value fetch never runs. Use:
>
> ```ts
> const jsm = await jetstreamManager(nc, { checkAPI: false });
> const msg = await jsm.direct.getMessage("MARKETDATA", {
>   last_by_subj: "marketdata.quote.deribit.BTC-PERPETUAL",
> });  // null when the stream has no message for that subject
> ```
>
> This form publishes to `$JS.API.DIRECT.GET.MARKETDATA.<subject>`, which the permission in section 9 allows. Do not use `getLastMessagesFor`. It publishes to `$JS.API.DIRECT.GET.MARKETDATA` with no suffix, which that permission does not cover.
- Loads chart history through `api.history.candles`
- Stores ticks outside React state and draws once per animation frame, so fast updates don't trigger constant re-rendering
- Shows a clear "stale" warning when `status.feed` stops or reports a disconnect

**Screens:** live prices with spread and funding, candle chart, trade list, alerts, signals and paper P&L, and pipeline health.

### 6.9 Later

- **Replay:** republish recorded data on `replay.…` subjects at any speed
- **Second exchange:** a new ingestion service for Binance or Bybit, with no changes to the others
- **Full order book:** depth ladder using `book.{symbol}.raw`

## 7. Database

```sql
CREATE EXTENSION IF NOT EXISTS timescaledb;

CREATE TABLE quotes (
  time     timestamptz NOT NULL,
  exchange text        NOT NULL,
  symbol   text        NOT NULL,
  run_id   bigint      NOT NULL,
  seq      bigint      NOT NULL,
  recv_ns  bigint      NOT NULL,
  bid_px   double precision,
  bid_sz   double precision,
  ask_px   double precision,
  ask_sz   double precision,
  PRIMARY KEY (exchange, symbol, run_id, seq, time)
);
SELECT create_hypertable('quotes', by_range('time', INTERVAL '1 day'));

CREATE TABLE trades (
  time     timestamptz      NOT NULL,
  exchange text             NOT NULL,
  symbol   text             NOT NULL,
  trade_id text             NOT NULL,
  price    double precision NOT NULL,
  amount   double precision NOT NULL,
  side     smallint         NOT NULL,
  PRIMARY KEY (exchange, symbol, trade_id, time)
);
SELECT create_hypertable('trades', by_range('time', INTERVAL '1 day'));

CREATE TABLE tickers (
  time            timestamptz NOT NULL,
  exchange        text        NOT NULL,
  symbol          text        NOT NULL,
  run_id          bigint      NOT NULL,
  seq             bigint      NOT NULL,
  mark_price      double precision,
  index_price     double precision,
  open_interest   double precision,
  current_funding double precision,
  volume_24h      double precision,
  PRIMARY KEY (exchange, symbol, run_id, seq, time)
);
SELECT create_hypertable('tickers', by_range('time', INTERVAL '1 day'));

CREATE TABLE candles (
  open_time timestamptz      NOT NULL,
  exchange  text             NOT NULL,
  symbol    text             NOT NULL,
  interval  text             NOT NULL,
  open      double precision NOT NULL,
  high      double precision NOT NULL,
  low       double precision NOT NULL,
  close     double precision NOT NULL,
  volume    double precision NOT NULL,
  trades    integer          NOT NULL,
  PRIMARY KEY (exchange, symbol, interval, open_time)
);
SELECT create_hypertable('candles', by_range('open_time', INTERVAL '30 days'));

CREATE TABLE alert_rules (
  id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  exchange   text             NOT NULL,
  symbol     text             NOT NULL,
  kind       text             NOT NULL CHECK (kind IN ('price_above', 'price_below', 'spread_above', 'pct_move')),
  threshold  double precision NOT NULL,
  window_s   integer,
  cooldown_s integer          NOT NULL DEFAULT 300,
  enabled    boolean          NOT NULL DEFAULT true
);

CREATE TABLE paper_fills (
  signal_id text        PRIMARY KEY,
  time      timestamptz NOT NULL,
  strategy  text        NOT NULL,
  exchange  text        NOT NULL,
  symbol    text        NOT NULL,
  side      smallint    NOT NULL,
  amount    numeric     NOT NULL,
  price     numeric     NOT NULL,
  fee       numeric     NOT NULL
);

CREATE TABLE paper_positions (
  strategy     text    NOT NULL,
  exchange     text    NOT NULL,
  symbol       text    NOT NULL,
  amount       numeric NOT NULL,
  avg_price    numeric NOT NULL,
  realized_pnl numeric NOT NULL,
  PRIMARY KEY (strategy, exchange, symbol)
);

SELECT add_retention_policy('quotes',  INTERVAL '30 days');
SELECT add_retention_policy('tickers', INTERVAL '30 days');
```

Trades and candles are kept indefinitely. Quotes and tickers are deleted after 30 days, which you can change.

> **[R7] Review, must fix.** Seven changes to the schema above. The plan has the full SQL.
>
> 1. **Compression is missing.** Add it for `quotes`, `trades` and `tickers`, starting 7 days after the data is written:
>    ```sql
>    ALTER TABLE quotes SET (timescaledb.enable_columnstore,
>                            timescaledb.segmentby = 'symbol',
>                            timescaledb.orderby   = 'time DESC');
>    CALL add_columnstore_policy('quotes', after => INTERVAL '7 days');
>    ```
>    Seven days is longer than the 24 hours JetStream keeps messages, so a redelivered row always lands in an uncompressed chunk. I could not confirm from the docs how `ON CONFLICT` behaves against compressed chunks, and this avoids the question.
> 2. **Keep `create_hypertable(…, by_range(…))`.** It is still supported. The newer `CREATE TABLE … WITH (tsdb.hypertable)` form adds a compression policy after one chunk interval by default, which would break point 1.
> 3. **Use the image `timescale/timescaledb:2.32.3-pg17`, not a tag ending in `-oss`.** Retention and compression policies are not in the Apache-only edition. Self-hosting the Community edition is free.
> 4. **Add columns:** `trades.trade_seq bigint`, `tickers.volume_24h_usd double precision` (see R3).
> 5. **Alerts and signals have no table.** They live in JetStream for 7 days and are then gone. Add `alert_events` and `signals`, written by the recorder.
> 6. **Rename `candles.interval` to `timeframe`.** `interval` is an SQL type name. It is legal as a column name, but the rename removes any chance of a parsing surprise.
> 7. **Migrations need a mechanism.** Numbered SQL files in `infra/db/migrations/` and a `schema_migrations` table, applied by `orderflow migrate`. No extra tool.
>
> The `time` column is the exchange timestamp (`exchange_ts_ms`), not arrival time. That keeps every primary key the same on redelivery.

## 8. Tech stack

Versions are the latest releases on 22 December 2026. "Tested" means I ran it with this design.

### Backend

| Tool | Version | Why |
|---|---|---|
| Python | 3.12 | Already used here, and fast enough at current volumes |
| uvloop | 0.24.0 (tested) | Faster event loop. In my test it cut NATS delay from 0.9 to 0.6 ms. Works on Linux, WSL and macOS. |
| websockets | 17.4 (tested) | Deribit connection |
| msgspec | 0.23.0 | Fast JSON decoding into typed objects |
| protobuf, grpcio-tools | 7.37.1, 1.86.1 | Message format and code generation |
| nats-py | 2.17.0 (tested) | NATS client |
| asyncpg | 0.32.0 | Fast async Postgres driver |
| httpx | 0.29.0 | Telegram calls |
| click | 8.3 or newer | Command line, already used here |
| prometheus-client | 0.27.0 | Metrics |

### Infrastructure

| Tool | Version | Why |
|---|---|---|
| NATS with JetStream | 2.15 (tested) | Fast messaging, storage and browser access in one server |
| TimescaleDB | 2.32.3 on PostgreSQL 17 | Time-based tables plus normal SQL for rules and positions |
| Prometheus, Grafana | 3.17.0, 13.3.3 | Latency and health dashboards |
| Docker Compose | v2 | Runs everything locally |
| uv, Task, Ruff | latest | Dependencies, commands and linting. The first two are already in the project. |

> **[R8] Review.** I checked every version in this section against PyPI, npm and GitHub on 22 December 2026. All match, with three small differences: the newest NATS patch is 2.15.4, Grafana is 13.4.0, and click is 8.5.1.
>
> - **`nats-py` only.** Its repository now also ships `nats-core` and `nats-jetstream`, which have a different API. For example, unlimited reconnects is `0` there and `-1` in `nats-py`. Do not mix them.
> - **One Python version.** `pyproject.toml` says 3.12 or newer, `uv.lock` says 3.13 or newer and is out of date, and `flake.nix` uses 3.13 packages. Pin 3.12 in all three and regenerate the lock.
> - **`websockets` stays.** `picows` claims up to twice the speed in its own loopback tests. Against a 95 ms network path that is not measurable, so it is not worth a second code path now. The `Feed` interface leaves room to swap it.
>
> **Database: TimescaleDB is confirmed.**
>
> | Option | Ingest speed | Fits this project |
> |---|---|---|
> | **TimescaleDB** | About 1 million rows a second in QuestDB's own tests | Yes. One database holds tick data and the transactional tables (rules, fills, positions), with primary keys and `ON CONFLICT` for exactly-once writes. |
> | QuestDB | About 6 to 8 times faster, by its own benchmark | Not yet. It would need a second database for the transactional tables. |
> | ClickHouse | About 1.7 million rows a second in the same tests | No. Built for large analytical scans, and the same second-database problem. |
>
> The database is on the stored path only, so this choice cannot change fast-path latency. OrderFlow writes about 18 rows a second today. Revisit QuestDB if the recorder ever needs more than about 100,000 rows a second, for example with full order-book data from many symbols. Most published comparisons come from QuestDB itself.

### Frontend

| Tool | Version | Why |
|---|---|---|
| React, TypeScript, Vite | 19.3.1, 7.1.2, 8.4.5 | Standard, well-supported setup |
| @nats-io/nats-core | 3.5.0 (tested) | Official client. The older `nats.ws` is deprecated. |
| @bufbuild/protobuf | 2.17.0 | Reads the same protobuf schema in the browser |
| lightweight-charts | 5.4.0 | Fast financial charts from TradingView |

### Considered and not used

| Option | Why not |
|---|---|
| Kafka | Heavier to run, and usually slower for small messages than core NATS |
| Redis | NATS already covers messaging and last values |
| FastAPI gateway | Adds a hop and another service. Reconsider when we need user logins or many public users. |
| Kubernetes | Too much for one machine |
| Rust or Go now | The network dominates. Protobuf and NATS let us rewrite just ingestion or strategy later. |
| QuickFIX | FIX is being retired |

## 9. Infrastructure setup

### NATS

The settings are in [`infra/nats/nats.conf`](../infra/nats/nats.conf). There are two accounts:

| Account | User | Can do |
|---|---|---|
| `SERVICES` | `svc` | Everything. JetStream belongs to this account. |
| `WEB` | `web` | Read market data, candles, alerts, signals, paper results and feed status. Ask for the last stored price and for history. Nothing else. |

Browsers connect over WebSocket, and only from the dashboard's own address.

Setting `store_dir` also fixes a current bug: Docker mounts `/data`, but NATS stores its data in `/tmp` by default.

> **[R5] Review.** The `web` permissions are right for the corrected dashboard call in section 6.8.

### Ports, open to this machine only

| Port | Use |
|---|---|
| 4222 | NATS for services |
| 8080 | NATS WebSocket for the dashboard |
| 5432 | TimescaleDB |
| 5173 | Dashboard in development |
| 9090, 3000 | Prometheus, Grafana |

### Configuration (`.env`, never committed)

| Variable | Purpose |
|---|---|
| `DERIBIT_WS_URL` | `wss://test.deribit.com/ws/api/v2` or `wss://www.deribit.com/ws/api/v2` |
| `DERIBIT_CLIENT_ID`, `DERIBIT_CLIENT_SECRET` | Only for `raw` channels |
| `SYMBOLS` | Comma-separated list |
| `METRICS_HOST`, `METRICS_PORT` | Where a service serves its metrics. Default `127.0.0.1:9100`; the image sets the host to `0.0.0.0`. |
| `NATS_URL`, `NATS_SVC_PASSWORD`, `NATS_WEB_PASSWORD` | NATS access |
| `DATABASE_URL` | TimescaleDB |
| `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` | Notifier |

## 10. Repository layout

The repository is a **monorepo**. Each service is its own Python package with its own dependencies, Docker image and tests, and all of them share one lockfile and one set of libraries.

```
OrderFlow/                       uv workspace, one lockfile
├── packages/                    shared libraries
│   ├── contracts/               orderflow.v1: .proto file and generated code
│   ├── common/                  orderflow.common: settings, subjects, streams, NATS, metrics, runtime
│   ├── database/                orderflow.database: connection, SQL migrations
│   └── cli/                     orderflow.cli: the `orderflow` command
├── services/                    one folder per microservice
│   ├── ingestion/  recorder/  candles/  history/
│   └── alerts/  notifier/  strategy/  paper/
│       ├── pyproject.toml       its own dependencies and version
│       ├── src/orderflow/<name>/
│       └── tests/
├── infra/                       configuration of NATS, Prometheus and Grafana
├── tests/integration/           tests with a real NATS and database
├── web/                         website and dashboard
├── Dockerfile                   one file, builds any service
├── docker-compose.yml
└── docs/
```

- A service may import `orderflow.common`, `orderflow.database` and `orderflow.v1`, never another service. Services talk only through NATS.
- `orderflow run <service>` starts any service. A service registers itself through the `orderflow.services` entry point, so the command line never imports one directly.
- A package can add commands to `orderflow` in the same way, through `orderflow.commands`: `orderflow migrate` and `orderflow alerts` work like that.

The FIX client, parser, `initiator.cfg`, `store/`, both `FIX44.xml` copies and the old `proto/` folder have been removed. They stay in git history.

> **[R13] Review.** Also found in the repository:
>
> - Nothing under `src/orderflow/cli/` is worth porting. `nats/consumer.py` has no imports and cannot run. `proto/fix_data.py` uses field names that are not in the schema and returns an undefined variable. `nats/publish.py` sends JSON from a function named `to_protobuf`.
> - `quickfix` is a dependency but no file imports it. Remove it. It needs a C++ build.
> - `uv.lock` lists only `click` and `nats-py`. Regenerate it.
> - `store/` files are tracked in git, and `task clean` deletes them. Remove them from git with the FIX code.
> - `README.md` tells the reader to run `task click`, which does not exist.
> - `docs/` is untracked. Commit it.
> - `myenv/` sits in the parent folder and is a Linux virtual environment. The new setup uses `.venv` inside the repository, created by `uv sync`.

## 11. What happens when something fails

| Failure | Result |
|---|---|
| Deribit disconnects | Ingestion reconnects. Status shows disconnected, strategies stop, and the dashboard shows "stale". Trades during the gap are missed. |
| Ingestion crashes | Docker restarts it. The new `run_id` makes strategies reset. |
| NATS restarts | Clients reconnect. JetStream data survives on disk. Live messages in between are lost: ingestion drops and counts them, so an old price is never sent as a live one. If NATS freezes without closing the connection, up to about 30 seconds' worth of prices can arrive when it resumes, each as old as the freeze was long, so consumers that act on prices check the age of `recv_ts_ns`. |
| Database is down | Recorder waits and catches up from JetStream within 24 hours. The fast path is unaffected. |
| Recorder, Candles or Notifier crashes | Resumes from JetStream |
| Strategy is too slow | Skips to the newest quote, and a counter shows how many were skipped |
| Telegram is down | Notifier retries. Alerts keep firing. |

`nats-py` stops reconnecting after 60 attempts by default. Services will be set to retry forever.

> **[R8] Review, confirmed.** The setting is `max_reconnect_attempts=-1`. The four connection callbacks must be `async def` functions, or `nats-py` raises `InvalidCallbackTypeError`.

## 12. Monitoring

Each service exposes Prometheus metrics:

- **Latency:** exchange to ingestion, ingestion to each consumer, and quote received to signal sent (p50, p99)
- **Volume:** messages per second by type and symbol
- **Health:** reconnects, sequence gaps, skipped quotes, late trades, stored messages waiting, database write time

Grafana warns when the feed is down, when p99 latency passes its target, or when the recorder falls more than a minute behind.

## 13. Security

- Secrets stay in `.env`, which git ignores
- All ports open to `127.0.0.1` only
- The dashboard's NATS user can't publish market data. I tested this, and NATS rejected the attempt.
- **The dashboard's password is visible to anyone who can open the page.** That is fine locally. Before going public it needs TLS, real user logins and private reply subjects per user.
- Deribit keys, if used, should be read-only with no trading or withdrawal rights

> **[R12] Review.**
>
> - Checked: `.env` is ignored and was never committed. I searched the history of every branch for the secret's value and found nothing.
> - The current `docker-compose.yml` publishes 4222, 8222 and 6222 on all network interfaces. Bind each to `127.0.0.1` and drop 6222, which is the cluster port and is unused.
> - R2 makes the Deribit key required for the raw trade feed. Create it with read-only scope.

## 14. Testing

| Type | Covers |
|---|---|
| Unit | Candle maths, alert crossing and cooldown, both P&L formulas, strategy logic |
| Recorded messages | Real Deribit messages saved as files, checked against expected protobuf |
| Integration | Real NATS and TimescaleDB in Docker: publish, store, restart, no loss or duplicates |
| Replay | The same recorded data gives exactly the same signals every time |
| Failure | Stop NATS, the database or the connection mid-run, and check section 11 holds |
| Latency | Benchmark compared with section 3, to catch slowdowns |

Tools: `pytest`, `pytest-asyncio`, and GitHub Actions on every pull request.

## 15. Build plan

Phase 1 must be finished **before 2 February 2027**.

| Phase | Build | Done when |
|---|---|---|
| **1. Ingestion** | New layout, NATS config, protobuf, WebSocket ingestion, metrics | Runs for 24 hours, survives a forced disconnect, and p99 to a test consumer is under 3 ms |
| **2. Recorder** | TimescaleDB, migrations, recorder | Killing it mid-run causes no lost or duplicate rows |
| **3. Candles and History** | Candles, history service | Candles match ones calculated by SQL from the trades table |
| **4. Dashboard** | Prices, chart, status | Shows prices immediately on load, and "stale" when ingestion stops |
| **5. Alerts** | Engine, notifier, command line | A crossing sends exactly one Telegram message in normal operation |
| **6. Strategy and paper trading** | First strategy, simulator, P&L screen | Live and replayed runs of the same data give the same signals |

The recorder comes early because data that isn't saved can't be recovered later.

## 16. Decisions for you

| # | Question | My recommendation |
|---|---|---|
| 1 | Move from FIX to WebSocket? | Yes. FIX stops working on 2 February 2027. |
| 2 | Testnet or production data? | Production. It needs no key for these channels, and testnet prices are unreliable: its SOL spread was over 4 USD, against 0.001 on production. |
| 2a | **[R2] Review:** create a production API key? | Yes, read-only. Without it trades arrive up to 100 ms late. |
| 3 | Where will it run? | Your machine for now. Rent a London server when latency starts to matter. |
| 4 | Where should alerts go? | Telegram |
| 5 | How long to keep quotes? | 30 days |

## 17. Sources

**Deribit**
- FIX retirement notice: <https://docs.deribit.com/fix-api/production/>
- Migration guide: <https://docs.deribit.com/articles/thunder-api-migration.md>
- Starbase overview: <https://docs.deribit.com/starbase/overview.md>
- Market data advice, including the FIX and WebSocket comparison: <https://docs.deribit.com/articles/market-data-collection-best-practices.md>
- Quote channel: <https://docs.deribit.com/subscriptions/market-data/quoteinstrument_name.md>
- Heartbeats: <https://docs.deribit.com/api-reference/session-management/public-set_heartbeat.md>
- Rate limits: <https://docs.deribit.com/articles/rate-limits.md>

**NATS**
- WebSocket setup: <https://docs.nats.io/learn/websocket/your-first-websocket-connection>
- JetStream publishing: <https://docs.nats.io/learn/jetstream/publishing>
- Permissions: <https://docs.nats.io/learn/security/authorization>
- JavaScript client: <https://github.com/nats-io/nats.js>
