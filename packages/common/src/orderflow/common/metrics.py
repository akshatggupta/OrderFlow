"""Prometheus helpers, so every service measures latency the same way."""

from collections.abc import Sequence

from prometheus_client import Histogram, start_http_server

from orderflow.common.config import MetricsSettings

# 50 us to 100 ms: the range that matters inside the pipeline, whose p99 target is 3 ms.
_LATENCY_BUCKETS = (
    0.00005,
    0.0001,
    0.00025,
    0.0005,
    0.001,
    0.002,
    0.003,
    0.005,
    0.01,
    0.025,
    0.05,
    0.1,
)


def start_metrics(settings: MetricsSettings) -> None:
    """Serve /metrics from a background thread."""
    start_http_server(settings.port, addr=settings.host)


def latency_histogram(name: str, description: str, labels: Sequence[str] = ()) -> Histogram:
    """A histogram for latencies inside the pipeline, in seconds."""
    return Histogram(name, description, labels, buckets=_LATENCY_BUCKETS)
