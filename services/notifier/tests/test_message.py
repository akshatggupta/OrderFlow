import pytest

from orderflow.notifier.message import alert_text
from orderflow.v1 import orderflow_pb2 as pb

NOW_NS = 1_800_000_000 * 1_000_000_000


def text(kind="price_above", value=50_012.5, threshold=50_000, age_s=0):
    alert = pb.AlertTriggered(
        symbol="BTC-PERPETUAL",
        kind=kind,
        value=value,
        threshold=threshold,
        triggered_ns=NOW_NS - age_s * 1_000_000_000,
    )
    return alert_text(alert, NOW_NS)


@pytest.mark.parametrize(
    ("kind", "value", "threshold", "expected"),
    [
        ("price_above", 50_012.5, 50_000, "is above 50,000 (now 50,012.5)"),
        ("price_below", 49_999.5, 50_000, "is below 50,000 (now 49,999.5)"),
        ("spread_above", 0.1 + 0.2, 0.25, "spread is above 0.25 (now 0.3)"),
        ("pct_move", 2.534, 2.5, "moved up 2.53% (limit 2.5%)"),
        ("pct_move", -3, 2, "moved down 3.00% (limit 2%)"),
        ("price_above", 0.00001234, 0.00001, "is above 0.00001 (now 0.00001234)"),
        ("volume_above", 7, 5, "alert volume_above: 7 (limit 5)"),
    ],
)
def test_each_kind_reads_like_a_sentence(kind, value, threshold, expected):
    assert text(kind, value, threshold) == f"BTC-PERPETUAL {expected}"


@pytest.mark.parametrize(
    ("age_s", "age"),
    [
        (180, "3 minutes"),
        (3599, "59 minutes"),
        (3600, "1 hour"),
        (7300, "2 hours"),
        (90_000, "1 day"),
    ],
)
def test_an_old_alert_says_how_old_it_is(age_s, age):
    assert text(age_s=age_s).endswith(f"(now 50,012.5). This happened {age} ago.")


@pytest.mark.parametrize("age_s", [-5, 0, 179])
def test_a_fresh_alert_does_not_mention_time(age_s):
    assert text(age_s=age_s).endswith("(now 50,012.5)")
