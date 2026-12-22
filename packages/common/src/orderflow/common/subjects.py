"""Every NATS subject name. No other module writes a subject by hand."""

import re

ALL_MARKET_DATA = "marketdata.>"
ALL_QUOTES = "marketdata.quote.>"
ALL_TRADES = "marketdata.trade.>"
ALL_TICKERS = "marketdata.ticker.>"
ALL_FEED_STATUS = "status.feed.>"
ALL_CLOSED_CANDLES = "candles.closed.>"
ALL_ALERTS = "alerts.triggered.>"
ALL_SIGNALS = "signals.>"
ALL_PAPER = "paper.>"

# Request and reply
HISTORY_CANDLES = "api.history.candles"
HISTORY_ACTIVITY = "api.history.activity"

# Tells the alerts service to load its rules again
ALERTS_RELOAD = "control.alerts.reload"

# Dots, wildcards and whitespace have a meaning in NATS subjects.
TOKEN_PATTERN = r"\A[^\s.*>]+\Z"
_TOKEN = re.compile(TOKEN_PATTERN)


def _join(*tokens: str) -> str:
    for token in tokens:
        if not _TOKEN.match(token):
            raise ValueError(f"Not a valid NATS subject token: {token!r}")
    return ".".join(tokens)


def quote(exchange: str, symbol: str) -> str:
    return _join("marketdata", "quote", exchange, symbol)


def trade(exchange: str, symbol: str) -> str:
    return _join("marketdata", "trade", exchange, symbol)


def ticker(exchange: str, symbol: str) -> str:
    return _join("marketdata", "ticker", exchange, symbol)


def feed_status(exchange: str) -> str:
    return _join("status", "feed", exchange)


def candle_live(interval: str, exchange: str, symbol: str) -> str:
    return _join("candles", "live", interval, exchange, symbol)


def candle_closed(interval: str, exchange: str, symbol: str) -> str:
    return _join("candles", "closed", interval, exchange, symbol)


def alert(rule_id: int) -> str:
    return _join("alerts", "triggered", str(rule_id))


def signal(strategy: str, exchange: str, symbol: str) -> str:
    return _join("signals", strategy, exchange, symbol)


def paper_fill(strategy: str, exchange: str, symbol: str) -> str:
    return _join("paper", "fill", strategy, exchange, symbol)


def paper_position(strategy: str, exchange: str, symbol: str) -> str:
    return _join("paper", "position", strategy, exchange, symbol)
