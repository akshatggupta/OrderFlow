"""Decides when an alert fires. Everything is in memory, and time is an argument.

What each rule compares with its threshold:

| Rule           | Value                                                                   |
|----------------|-------------------------------------------------------------------------|
| `price_above`  | the middle of the best bid and ask                                      |
| `price_below`  | the same                                                                |
| `spread_above` | best ask minus best bid, in the price's own unit                        |
| `pct_move`     | percent between the middle price and its lowest or highest value within |
|                | the window, whichever is further away. Negative for a fall.             |

The middle price is used because the last trade jumps between bid and ask while the market stands
still. A rule fires when its value goes past the threshold, not when it only reaches it.
"""

from collections import deque
from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum

from prometheus_client import Counter

from orderflow.v1 import orderflow_pb2 as pb

_NS_PER_S = 1_000_000_000

# Prices can arrive this late when NATS freezes and resumes. Nothing fires on an older one.
_MAX_AGE_NS = 5 * _NS_PER_S
# The window of a `pct_move` rule moves in steps of this fraction.
_WINDOW_SLOTS = 100
# Removes floating-point noise: 57.603 - 57.602 is not exactly 0.001.
_SPREAD_DECIMALS = 9

_STALE = Counter("orderflow_alerts_stale_quotes_total", "Quotes ignored because they were too old")


class Kind(StrEnum):
    PRICE_ABOVE = "price_above"
    PRICE_BELOW = "price_below"
    SPREAD_ABOVE = "spread_above"
    PCT_MOVE = "pct_move"


# How far back past its threshold a value must go before the rule can fire again, as a share of
# the threshold. Prices are large numbers that move little, so they need a smaller share.
_MARGINS = {
    Kind.PRICE_ABOVE: 0.001,
    Kind.PRICE_BELOW: 0.001,
    Kind.SPREAD_ABOVE: 0.1,
    Kind.PCT_MOVE: 0.1,
}


@dataclass(frozen=True, slots=True)
class Rule:
    id: int
    exchange: str
    symbol: str
    kind: Kind
    threshold: float
    window_s: int | None  # only for pct_move
    cooldown_s: int


class PriceWindow:
    """The largest move within the last `window_s` seconds.

    Time is cut into slots, and each slot keeps at most one low and one high, so memory does not
    grow with the number of quotes. A price is added and removed at most once: amortised O(1).
    """

    def __init__(self, window_s: int) -> None:
        self._slot_ns = window_s * _NS_PER_S // _WINDOW_SLOTS
        # (slot, price), oldest first. Lows only rise and highs only fall from left to right.
        self._lows: deque[tuple[int, float]] = deque()
        self._highs: deque[tuple[int, float]] = deque()

    def clear(self) -> None:
        self._lows.clear()
        self._highs.clear()

    def move_pct(self, price: float, now_ns: int) -> float:
        """Add a price and return its distance from the low or the high, whichever is further."""
        slot = now_ns // self._slot_ns
        lows, highs = self._lows, self._highs
        while lows and lows[-1][1] >= price:
            lows.pop()
        while highs and highs[-1][1] <= price:
            highs.pop()
        for extremes in (lows, highs):
            if not extremes or extremes[-1][0] != slot:
                extremes.append((slot, price))
            while extremes[0][0] <= slot - _WINDOW_SLOTS:
                extremes.popleft()
        rise = (price / lows[0][1] - 1) * 100
        fall = (price / highs[0][1] - 1) * 100
        return rise if rise >= -fall else fall


class _RuleState:
    """Fires once per crossing."""

    def __init__(self, rule: Rule) -> None:
        self.rule = rule
        self._margin = rule.threshold * _MARGINS[rule.kind]
        self._window = PriceWindow(rule.window_s) if rule.window_s else None
        # True: a crossing fires. False: the value must first go back past the margin.
        # None: no value seen yet, so we cannot tell a crossing from an old state.
        self._armed: bool | None = None
        self._quiet_until_ns = 0

    def interrupt(self) -> None:
        """Quotes were missed. The next value may be past the threshold without us having seen it
        cross, so it counts as the first one again."""
        if self._armed:
            self._armed = None
        if self._window:
            self._window.clear()

    def update(self, mid: float, spread: float, now_ns: int) -> float | None:
        """Take in new prices. Returns the value if the rule fires."""
        rule = self.rule
        if self._window:
            value = self._window.move_pct(mid, now_ns)
            excess = abs(value) - rule.threshold
        elif rule.kind == Kind.SPREAD_ABOVE:
            value = spread
            excess = value - rule.threshold
        else:
            value = mid
            above = rule.kind == Kind.PRICE_ABOVE
            excess = value - rule.threshold if above else rule.threshold - value

        if excess <= 0:
            if self._armed is None or excess < -self._margin:
                self._armed = True
            return None
        crossed = self._armed
        self._armed = False
        if not crossed or now_ns < self._quiet_until_ns:
            return None
        self._quiet_until_ns = now_ns + rule.cooldown_s * _NS_PER_S
        return value


class AlertEngine:
    """Checks each quote against the rules of its symbol.

    It looks at every quote, also when it falls behind: a skipped quote could hide a crossing.
    """

    def __init__(self) -> None:
        self._states: dict[tuple[str, str], list[_RuleState]] = {}
        self._expected: dict[tuple[str, str], tuple[int, int]] = {}  # run_id and seq

    def set_rules(self, rules: Iterable[Rule]) -> None:
        """Replace the rules. One that did not change keeps its state."""
        known = {state.rule: state for states in self._states.values() for state in states}
        self._states = {}
        for rule in rules:
            states = self._states.setdefault((rule.exchange, rule.symbol), [])
            states.append(known.get(rule) or _RuleState(rule))

    def on_feed_status(self, status: pb.FeedStatus) -> None:
        if not status.connected:
            for (exchange, _), states in self._states.items():
                if exchange == status.exchange:
                    _interrupt(states)

    def on_quote(self, quote: pb.Quote, now_ns: int) -> list[pb.AlertTriggered]:
        """The alerts this quote causes, usually none."""
        meta = quote.meta
        key = (meta.exchange, meta.symbol)
        states = self._states.get(key)
        if not states:
            return []
        run_id, seq = meta.run_id, meta.seq
        if self._expected.get(key) != (run_id, seq):
            _interrupt(states)
        self._expected[key] = (run_id, seq + 1)

        recv_ns = meta.recv_ts_ns
        if now_ns - recv_ns > _MAX_AGE_NS:
            _STALE.inc()
            return []
        bid, ask = quote.bid_px, quote.ask_px
        if not 0 < bid <= ask:  # an empty or crossed book has no usable price
            return []
        mid = (bid + ask) / 2
        spread = round(ask - bid, _SPREAD_DECIMALS)
        return [
            _alert(state.rule, value, meta)
            for state in states
            if (value := state.update(mid, spread, recv_ns)) is not None
        ]


def _interrupt(states: Iterable[_RuleState]) -> None:
    for state in states:
        state.interrupt()


def _alert(rule: Rule, value: float, meta: pb.Meta) -> pb.AlertTriggered:
    """The id names the rule and the quote, so it stays the same however often it is sent."""
    return pb.AlertTriggered(
        alert_id=f"{rule.id}:{meta.run_id}:{meta.seq}",
        rule_id=rule.id,
        exchange=rule.exchange,
        symbol=rule.symbol,
        value=value,
        threshold=rule.threshold,
        triggered_ns=meta.recv_ts_ns,
        kind=rule.kind,
    )
