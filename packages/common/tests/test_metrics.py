from urllib.request import urlopen

from prometheus_client import REGISTRY

from orderflow.common import metrics
from orderflow.common.config import MetricsSettings


def test_latency_histogram_covers_50_microseconds_to_100_ms():
    histogram = metrics.latency_histogram("test_latency_seconds", "Test", ["type"])
    histogram.labels("quote").observe(0.00004)

    bounds = [
        sample.labels["le"]
        for sample in next(iter(histogram.collect())).samples
        if sample.name.endswith("_bucket")
    ]
    assert (bounds[0], bounds[-2], bounds[-1]) == ("5e-05", "0.1", "+Inf")
    fastest = {"type": "quote", "le": "5e-05"}
    assert REGISTRY.get_sample_value("test_latency_seconds_bucket", fastest) == 1


def test_start_metrics_serves_the_registry(unused_tcp_port):
    metrics.start_metrics(MetricsSettings(port=unused_tcp_port))

    with urlopen(f"http://127.0.0.1:{unused_tcp_port}/metrics", timeout=5) as response:
        assert b"python_info" in response.read()
