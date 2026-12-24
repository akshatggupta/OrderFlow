import random

import pytest

from orderflow.alerts.engine import AlertEngine, Kind, PriceWindow, Rule
from orderflow.v1 import orderflow_pb2 as pb

SECOND = 1_000_000_000
START = 1_800_000_000 * SECOND


def rule(kind=Kind.PRICE_ABOVE, threshold=100.0, window_s=None, cooldown_s=0, **changes):
    fields = {"id": 1, "exchange": "deribit", "symbol": "BTC", **changes}
    return Rule(kind=kind, threshold=threshold, window_s=window_s, cooldown_s=cooldown_s, **fields)


class Market:
    """Sends numbered quotes to an engine, one second apart unless told otherwise."""

    def __init__(self, *rules):
        self.engine = AlertEngine()
        self.engine.set_rules(rules)
        self.now_ns = START
        self.run_id = 7
        self.seq = 0

    def book(self, bid, ask, symbol="BTC", late_s=0.0, after_s=1.0):
        self.now_ns += int(after_s * SECOND)
        self.seq += 1
        meta = pb.Meta(
            exchange="deribit",
            symbol=symbol,
            run_id=self.run_id,
            seq=self.seq,
            recv_ts_ns=self.now_ns - int(late_s * SECOND),
        )
        return self.engine.on_quote(pb.Quote(meta=meta, bid_px=bid, ask_px=ask), self.now_ns)

    def price(self, price, **kwargs):
        return self.book(price, price, **kwargs)

    def fired(self, *prices):
        """The prices at which an alert fired."""
        return [price for price in prices if self.price(price)]


def test_an_alert_describes_what_happened():
    market = Market(rule(id=5))
    market.price(99)

    assert market.book(100, 101) == [
        pb.AlertTriggered(
            alert_id="5:7:2",
            rule_id=5,
            exchange="deribit",
            symbol="BTC",
            value=100.5,
            threshold=100,
            triggered_ns=START + 2 * SECOND,
            kind="price_above",
        )
    ]


@pytest.mark.parametrize(
    ("kind", "prices", "fired"),
    [
        (Kind.PRICE_ABOVE, (99, 100, 101, 102, 99, 103), [101, 103]),
        (Kind.PRICE_BELOW, (101, 100, 99, 98, 101, 97), [99, 97]),
    ],
)
def test_a_price_rule_fires_when_it_goes_past_the_threshold(kind, prices, fired):
    assert Market(rule(kind)).fired(*prices) == fired


def test_jitter_around_the_threshold_fires_once():
    rng = random.Random(1)
    jitter = [100 + rng.uniform(-0.09, 0.09) for _ in range(1000)]

    assert len(Market(rule()).fired(99, *jitter)) == 1


def test_the_value_must_go_back_past_the_margin():
    assert Market(rule()).fired(99, 101, 99.95, 101.5, 99.89, 102) == [101, 102]


def test_a_rule_that_is_already_true_waits_for_a_real_crossing():
    assert Market(rule()).fired(105, 106, 99.95, 107, 99, 108) == [108]


def test_no_alert_during_the_cooldown_or_when_it_ends():
    market = Market(rule(cooldown_s=60))
    assert market.fired(99, 101, 99, 102) == [101]  # the second crossing is too soon

    assert market.price(103, after_s=100) == []  # still past the threshold, but no crossing
    assert market.fired(99, 104) == [104]


@pytest.mark.parametrize("book", [(0, 101), (101, 0), (0, 0), (102, 101)])
def test_an_empty_or_crossed_book_changes_nothing(book):
    market = Market(rule(), rule(Kind.PRICE_BELOW, 90, id=2), rule(Kind.SPREAD_ABOVE, 5, id=3))
    market.price(99)
    assert market.book(*book) == []

    assert [alert.rule_id for alert in market.price(101)] == [1]


def test_spread_above_fires_when_the_spread_widens():
    market = Market(rule(Kind.SPREAD_ABOVE, 0.001))
    assert market.book(57.602, 57.603) == []  # 0.001, plus floating-point noise
    assert market.book(1.001, 1.002) == []

    [alert] = market.book(57.602, 57.604)
    assert alert.value == 0.002


@pytest.mark.parametrize(
    ("last", "value"), [(102.5, (102.5 / 99.5 - 1) * 100), (98, (98 / 101 - 1) * 100)]
)
def test_pct_move_measures_from_the_furthest_price_in_the_window(last, value):
    market = Market(rule(Kind.PCT_MOVE, 2, window_s=60))
    assert market.fired(100, 101, 99.5) == []

    [alert] = market.price(last)
    assert alert.value == pytest.approx(value)


def test_pct_move_ignores_a_move_slower_than_the_window():
    market = Market(rule(Kind.PCT_MOVE, 2, window_s=10))

    assert market.fired(*(100 + 0.1 * step for step in range(200))) == []


def test_pct_move_can_fire_again_after_the_window_has_passed():
    market = Market(rule(Kind.PCT_MOVE, 2, window_s=10))
    assert market.fired(100, 103) == [103]
    assert market.price(103, after_s=20) == []

    assert market.fired(106) == [106]


@pytest.mark.parametrize("seed", range(5))
def test_the_window_agrees_with_a_full_search_and_stays_small(seed):
    rng = random.Random(seed)
    window = PriceWindow(10)
    slot_ns = SECOND // 10
    seen = []
    now_ns, price = START, 100.0
    for _ in range(3000):
        now_ns += rng.choice((0, 1_000_000, 30_000_000, 400_000_000))
        price *= 1 + rng.gauss(0, 0.001)
        seen.append((now_ns // slot_ns, price))
        recent = [p for slot, p in seen if slot > now_ns // slot_ns - 100]
        rise = (price / min(recent) - 1) * 100
        fall = (price / max(recent) - 1) * 100

        assert window.move_pct(price, now_ns) == (rise if rise >= -fall else fall)
        assert len(window._lows) <= 100
        assert len(window._highs) <= 100


def lose_a_quote(market):
    market.seq += 1


def restart_ingestion(market):
    market.run_id, market.seq = 8, 0


def disconnect_the_exchange(market):
    market.engine.on_feed_status(pb.FeedStatus(exchange="deribit", connected=False))


BREAKS = [lose_a_quote, restart_ingestion, disconnect_the_exchange]


@pytest.mark.parametrize("interrupt", BREAKS)
def test_a_crossing_during_a_break_still_fires(interrupt):
    market = Market(rule())
    market.price(99)
    interrupt(market)

    assert market.fired(105, 106) == [105]


@pytest.mark.parametrize("interrupt", BREAKS)
def test_a_break_does_not_turn_an_old_state_into_a_crossing(interrupt):
    market = Market(rule())
    market.price(105)  # already above when we first looked
    interrupt(market)

    assert market.fired(106, 99, 107) == [107]


@pytest.mark.parametrize("interrupt", BREAKS)
def test_a_move_is_not_measured_across_a_break(interrupt):
    market = Market(rule(Kind.PCT_MOVE, 2, window_s=60))
    market.price(99)
    interrupt(market)

    assert market.fired(105, 106, 108) == [108]


@pytest.mark.parametrize("interrupt", BREAKS)
def test_a_break_does_not_make_a_rule_fire_twice_for_one_crossing(interrupt):
    market = Market(rule())
    assert market.fired(99, 101) == [101]
    interrupt(market)

    assert market.fired(99.95, 101) == []


def test_a_healthy_status_or_another_exchange_changes_nothing():
    market = Market(rule())
    market.price(99)
    market.engine.on_feed_status(pb.FeedStatus(exchange="deribit", connected=True))
    market.engine.on_feed_status(pb.FeedStatus(exchange="other", connected=False))

    assert market.fired(101) == [101]


def test_old_prices_do_not_fire_but_the_next_fresh_one_does():
    market = Market(rule())
    market.price(99)

    assert market.price(101, late_s=5.1) == []
    assert len(market.price(102)) == 1


def test_a_reload_keeps_the_state_of_an_unchanged_rule():
    market = Market(rule(cooldown_s=60))
    market.price(99)
    market.engine.set_rules([rule(cooldown_s=60), rule(id=2, threshold=200)])
    assert market.fired(101) == [101]

    market.engine.set_rules([rule(cooldown_s=60)])
    assert market.fired(99, 101) == []  # still cooling down


def test_a_new_or_changed_rule_that_is_already_true_does_not_fire():
    market = Market(rule(threshold=200))
    market.price(150)
    market.engine.set_rules([rule(threshold=120), rule(id=2, threshold=130)])

    assert market.fired(151) == []


def test_a_removed_rule_stops():
    market = Market(rule())
    market.price(99)
    market.engine.set_rules([])

    assert market.fired(101) == []


def test_rules_only_see_their_own_symbol():
    market = Market(rule(), rule(id=2, symbol="ETH"))
    market.price(99)
    market.seq = 0
    market.price(50, symbol="ETH")
    market.seq = 1

    assert [alert.rule_id for alert in market.price(101)] == [1]
