-- `time` is the exchange's timestamp, not our arrival time, so a message that is delivered twice
-- gets the same primary key and is stored once.
CREATE EXTENSION IF NOT EXISTS timescaledb;

-- Market data, written by the recorder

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

CREATE TABLE trades (
  time      timestamptz      NOT NULL,
  exchange  text             NOT NULL,
  symbol    text             NOT NULL,
  trade_id  text             NOT NULL,
  trade_seq bigint           NOT NULL,
  price     double precision NOT NULL,
  amount    double precision NOT NULL,
  side      smallint         NOT NULL,
  PRIMARY KEY (exchange, symbol, trade_id, time)
);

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
  volume_24h_usd  double precision,
  PRIMARY KEY (exchange, symbol, run_id, seq, time)
);

CREATE TABLE candles (
  open_time timestamptz      NOT NULL,
  exchange  text             NOT NULL,
  symbol    text             NOT NULL,
  timeframe text             NOT NULL,
  open      double precision NOT NULL,
  high      double precision NOT NULL,
  low       double precision NOT NULL,
  close     double precision NOT NULL,
  volume    double precision NOT NULL,
  trades    integer          NOT NULL,
  PRIMARY KEY (exchange, symbol, timeframe, open_time)
);

SELECT create_hypertable('quotes',  by_range('time', INTERVAL '1 day'));
SELECT create_hypertable('trades',  by_range('time', INTERVAL '1 day'));
SELECT create_hypertable('tickers', by_range('time', INTERVAL '1 day'));
SELECT create_hypertable('candles', by_range('open_time', INTERVAL '30 days'));

-- Compress after 7 days. JetStream keeps market data for 1 day, so a late row never meets a
-- compressed chunk. A candle can, and ON CONFLICT still ignores a second copy.
ALTER TABLE quotes SET (timescaledb.enable_columnstore,
  timescaledb.segmentby = 'symbol', timescaledb.orderby = 'time DESC');
ALTER TABLE trades SET (timescaledb.enable_columnstore,
  timescaledb.segmentby = 'symbol', timescaledb.orderby = 'time DESC');
ALTER TABLE tickers SET (timescaledb.enable_columnstore,
  timescaledb.segmentby = 'symbol', timescaledb.orderby = 'time DESC');
ALTER TABLE candles SET (timescaledb.enable_columnstore,
  timescaledb.segmentby = 'symbol, timeframe', timescaledb.orderby = 'open_time DESC');
CALL add_columnstore_policy('quotes',  after => INTERVAL '7 days');
CALL add_columnstore_policy('trades',  after => INTERVAL '7 days');
CALL add_columnstore_policy('tickers', after => INTERVAL '7 days');
CALL add_columnstore_policy('candles', after => INTERVAL '7 days');

-- Trades and candles are kept.
SELECT add_retention_policy('quotes',  drop_after => INTERVAL '30 days');
SELECT add_retention_policy('tickers', drop_after => INTERVAL '30 days');

-- Alerts

CREATE TABLE alert_rules (
  id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  exchange   text             NOT NULL,
  symbol     text             NOT NULL,
  kind       text             NOT NULL
             CHECK (kind IN ('price_above', 'price_below', 'spread_above', 'pct_move')),
  threshold  double precision NOT NULL CHECK (threshold > 0),
  window_s   integer          CHECK (window_s > 0),
  cooldown_s integer          NOT NULL DEFAULT 300 CHECK (cooldown_s >= 0),
  enabled    boolean          NOT NULL DEFAULT true,
  CHECK ((kind = 'pct_move') = (window_s IS NOT NULL))
);

CREATE TABLE alert_events (  -- written by the recorder
  alert_id  text PRIMARY KEY,
  time      timestamptz      NOT NULL,
  rule_id   bigint           NOT NULL,
  kind      text             NOT NULL,
  exchange  text             NOT NULL,
  symbol    text             NOT NULL,
  value     double precision NOT NULL,
  threshold double precision NOT NULL
);
CREATE INDEX ON alert_events (time DESC);

-- Strategy and paper trading

CREATE TABLE signals (  -- written by the recorder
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
CREATE INDEX ON signals (time DESC);

-- Contract details from the exchange, saved so that a restart does not ask for them again.
CREATE TABLE instruments (
  exchange            text    NOT NULL,
  symbol              text    NOT NULL,
  inverse             boolean NOT NULL,
  settlement_currency text    NOT NULL,
  taker_fee           numeric NOT NULL,
  PRIMARY KEY (exchange, symbol)
);

CREATE TABLE paper_fills (
  signal_id    text        PRIMARY KEY,
  time         timestamptz NOT NULL,
  strategy     text        NOT NULL,
  exchange     text        NOT NULL,
  symbol       text        NOT NULL,
  side         smallint    NOT NULL,
  amount       numeric     NOT NULL,
  price        numeric     NOT NULL,
  fee          numeric     NOT NULL,
  realized_pnl numeric     NOT NULL,
  currency     text        NOT NULL
);
CREATE INDEX ON paper_fills (time DESC);

CREATE TABLE paper_positions (
  strategy     text        NOT NULL,
  exchange     text        NOT NULL,
  symbol       text        NOT NULL,
  amount       numeric     NOT NULL,
  avg_price    numeric     NOT NULL,
  realized_pnl numeric     NOT NULL,
  currency     text        NOT NULL,
  updated_at   timestamptz NOT NULL,
  PRIMARY KEY (strategy, exchange, symbol)
);
