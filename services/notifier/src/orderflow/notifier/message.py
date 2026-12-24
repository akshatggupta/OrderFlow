"""The text of an alert. No I/O and no clock."""

from orderflow.v1 import orderflow_pb2 as pb

_NS_PER_S = 1_000_000_000
# An older alert says its age, because the price has probably moved on.
_OLD_S = 180
_UNITS = (("day", 86_400), ("hour", 3600), ("minute", 60))


def alert_text(alert: pb.AlertTriggered, now_ns: int) -> str:
    """For example "BTC-PERPETUAL is above 50,000 (now 50,012.5)"."""
    text = f"{alert.symbol} {_event(alert)}"
    age_s = (now_ns - alert.triggered_ns) // _NS_PER_S
    return f"{text}. This happened {_duration(age_s)} ago." if age_s >= _OLD_S else text


def _event(alert: pb.AlertTriggered) -> str:
    value, threshold = _number(alert.value), _number(alert.threshold)
    match alert.kind:
        case "price_above":
            return f"is above {threshold} (now {value})"
        case "price_below":
            return f"is below {threshold} (now {value})"
        case "spread_above":
            return f"spread is above {threshold} (now {value})"
        case "pct_move":
            direction = "up" if alert.value >= 0 else "down"
            return f"moved {direction} {abs(alert.value):.2f}% (limit {threshold}%)"
        case kind:  # a rule newer than this service is still worth sending
            return f"alert {kind}: {value} (limit {threshold})"


def _number(value: float) -> str:
    """Grouped, and without the noise of binary fractions."""
    text = f"{value:,.8f}"
    return text.rstrip("0").rstrip(".")


def _duration(seconds: int) -> str:
    """In the largest unit that fits."""
    name, length = next(unit for unit in _UNITS if seconds >= unit[1])
    count = seconds // length
    return f"{count} {name}{'s' if count > 1 else ''}"
