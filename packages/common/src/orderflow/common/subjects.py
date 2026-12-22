"""Every NATS subject name. No other module writes a subject by hand."""

import re

ALL_MARKET_DATA = "marketdata.>"
ALL_CLOSED_CANDLES = "candles.closed.>"
ALL_ALERTS = "alerts.triggered.>"
ALL_SIGNALS = "signals.>"
ALL_PAPER = "paper.>"

# Dots, wildcards and whitespace have a meaning in NATS subjects.
_TOKEN = re.compile(r"[^\s.*>]+")


def _join(*tokens: str) -> str:
    for token in tokens:
        if not _TOKEN.fullmatch(token):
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
