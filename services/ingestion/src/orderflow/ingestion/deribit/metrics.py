"""Counters for the Deribit connection. The publisher counts messages and measures latency."""

from prometheus_client import Counter

RECONNECTS = Counter(
    "orderflow_ingestion_reconnects_total",
    "Attempts to reconnect to the exchange after a lost or failed connection",
)
DECODE_ERRORS = Counter(
    "orderflow_ingestion_decode_errors_total",
    "Messages from the exchange that could not be read and were skipped",
)
TRADE_SEQ_JUMPS = Counter(
    "orderflow_ingestion_trade_seq_jumps_total",
    "Trades whose exchange sequence number did not follow the previous one in the same session",
    ["symbol"],
)
EXCHANGE_REQUESTS = Counter(
    "orderflow_ingestion_exchange_requests_total",
    "Requests sent to the exchange",
    ["method"],
)
