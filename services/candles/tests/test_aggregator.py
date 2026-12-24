import random
from itertools import pairwise

import pytest
from prometheus_client import REGISTRY

from orderflow.candles.aggregator import Aggregator
from orderflow.common.timeframes import SECONDS
from orderflow.v1 import orderflow_pb2 as pb

HOUR = 1_800_000_000_000  # the start of an hour, in milliseconds
assert HOUR % 3_600_000 == 0
BTC, ETH = "BTC-PERPETUAL", "ETH-PERPETUAL"


def trade(at, price=100.0, *, seq=None, amount=1.0, symbol=BTC):
    """A trade `at` milliseconds after HOUR. `seq` identifies it."""
    seq = at if seq is None else seq
    return pb.Trade(
        meta=pb.Meta(exchange="deribit", symbol=symbol, exchange_ts_ms=HOUR + at),
        trade_id=f"{symbol}-{seq}",
        trade_seq=max(seq, 0),
        price=price,
        amount=amount,
    )


class Candles:
    """Drives an aggregator with times relative to HOUR and collects what it publishes."""

    def __init__(self, start=0):
        self.aggregator = Aggregator(HOUR + start)
        self.published = []

    def trade(self, at, price=100.0, *, stored=None, **fields):
        stored = at if stored is None else stored
        self.published += self.aggregator.on_trade(trade(at, price, **fields), HOUR + stored)

    def time(self, now):
        candles = self.aggregator.on_time(HOUR + now)
        self.published += candles
        return candles

    def closed(self, interval, symbol=BTC):
        """(seconds after HOUR, open, high, low, close, volume, trades) of each closed candle."""
        return [
            (
                (c.open_time_us // 1000 - HOUR) / 1000,
                *(c.open, c.high, c.low, c.close, c.volume, c.trades),
            )
            for c in self.published
            if c.closed and c.interval == interval and c.symbol == symbol
        ]


@pytest.fixture
def candles():
    return Candles()


def late(interval):
    return REGISTRY.get_sample_value("orderflow_candles_late_trades_total", {"interval": interval})


def test_a_candle_summarises_the_trades_of_its_interval(candles):
    candles.trade(0, 100, amount=2)
    candles.trade(300, 105, amount=3)
    candles.trade(600, 95, amount=1)
    candles.trade(999, 101, amount=4)
    candles.trade(1000, 999)  # the next interval
    candles.time(2000)

    assert candles.closed("1s") == [(0, 100, 105, 95, 101, 10, 4)]


def test_every_timeframe_gets_the_trade(candles):
    candles.trade(5000, 100)
    candles.time(3_601_000)

    for interval in SECONDS:
        assert candles.closed(interval)[0][1:] == (100, 100, 100, 100, 1, 1)
    assert [candles.closed(interval)[0][0] for interval in SECONDS] == [5, 0, 0, 0]


def test_a_candle_closes_one_second_after_its_interval_and_only_once(candles):
    candles.trade(500)

    candles.time(1999)
    assert candles.closed("1s") == []
    candles.time(2000)
    candles.time(2000)
    candles.time(2500)
    assert len(candles.closed("1s")) == 1


def test_open_and_close_follow_the_exchange_not_the_arrival(candles):
    candles.trade(500, 102, seq=5, stored=900)
    candles.trade(800, 104, seq=9, stored=901)
    candles.trade(800, 103, seq=8, stored=902)  # same millisecond, earlier in the exchange
    candles.trade(100, 101, seq=2, stored=903)
    candles.trade(100, 100, seq=1, stored=904)
    candles.time(2000)

    assert candles.closed("1s") == [(0, 100, 104, 100, 104, 5, 5)]


def test_a_trade_delivered_twice_counts_once(candles):
    candles.trade(100, 100, seq=1)
    candles.trade(200, 101, seq=2)
    candles.trade(100, 100, seq=1, stored=300)
    candles.time(2000)

    assert candles.closed("1s") == [(0, 100, 101, 100, 101, 2, 2)]


def test_a_trade_in_the_grace_period_is_included_after_the_next_interval_began(candles):
    candles.trade(500, 100)
    candles.trade(1100, 200)
    candles.trade(900, 101, stored=1999)
    candles.time(3000)

    assert candles.closed("1s") == [(0, 100, 101, 100, 101, 2, 2), (1, 200, 200, 200, 200, 1, 1)]


def test_a_late_trade_is_counted_and_only_left_out_of_closed_candles(candles):
    before = {interval: late(interval) or 0 for interval in SECONDS}
    candles.trade(500, 100)
    candles.trade(900, 500, stored=2000)
    candles.time(61_000)

    assert candles.closed("1s")[0] == (0, 100, 100, 100, 100, 1, 1)
    assert candles.closed("1s")[1] == (1, 100, 100, 100, 100, 0, 0)
    assert candles.closed("1m") == [(0, 100, 500, 100, 500, 2, 2)]
    assert {i: late(i) - before[i] for i in SECONDS} == {"1s": 1, "1m": 0, "5m": 0, "1h": 0}


def test_empty_intervals_are_flat_at_the_last_close(candles):
    candles.trade(0, 100)
    candles.trade(500, 90)
    candles.time(4000)

    assert candles.closed("1s") == [
        (0, 100, 100, 90, 90, 2, 2),
        (1, 90, 90, 90, 90, 0, 0),
        (2, 90, 90, 90, 90, 0, 0),
    ]


def test_nothing_is_published_before_the_first_trade_of_a_symbol(candles):
    candles.trade(500, symbol=ETH)
    candles.time(10_000)
    candles.trade(10_500)
    candles.time(12_000)

    assert [candle[0] for candle in candles.closed("1s")] == [10]
    assert [candle[0] for candle in candles.closed("1s", ETH)] == list(range(11))


def test_the_first_two_trades_of_a_symbol_can_be_in_the_wrong_order(candles):
    candles.trade(3100, 200, stored=3200)
    candles.trade(2900, 101, stored=3300)
    candles.time(5000)

    assert [candle[0] for candle in candles.closed("1s")] == [2, 3]


def test_after_an_hour_without_trades_the_candles_have_a_hole(candles):
    back = 3 * 3600  # seconds
    candles.trade(1000, 100)
    candles.trade(back * 1000 + 1000, 200)
    candles.time(back * 1000 + 3000)

    seconds = candles.closed("1s")
    assert [candle[0] for candle in seconds] == [*range(1, 3602), back + 1]
    assert {candle[1:] for candle in seconds[1:-1]} == {(100, 100, 100, 100, 0, 0)}
    assert seconds[-1][1:] == (200, 200, 200, 200, 1, 1)
    assert [candle[0] for candle in candles.closed("1h")] == [0, 3600]


def test_waiting_and_catching_up_leave_the_same_hole(candles):
    """Time that passes in small steps, or in one jump as after the computer slept."""
    jumped = Candles()
    for run in (candles, jumped):
        run.trade(1000, 100)
    for minute in range(1, 180):
        candles.time(minute * 60_000)
    for run in (candles, jumped):
        run.trade(3 * 3_600_000, 200)
        run.time(4 * 3_600_000 + 2000)

    for interval in SECONDS:
        assert candles.closed(interval) == jumped.closed(interval)


def test_a_forming_candle_is_sent_at_most_every_250_ms_and_only_when_changed(candles):
    candles.trade(100, 100)
    assert [c.interval for c in candles.time(100)] == list(SECONDS)

    candles.trade(200, 101)
    assert candles.time(349) == []
    [second, *_] = candles.time(350)
    assert (second.closed, second.close, second.trades) == (False, 101, 2)

    assert candles.time(700) == []  # nothing changed
    candles.trade(200, 101, stored=800)  # a repeated trade is not a change
    assert candles.time(1000) == []


def test_an_older_candle_is_not_sent_as_forming_after_a_newer_one(candles):
    candles.trade(900, 100)
    candles.trade(1100, 101)
    candles.trade(950, 102, stored=1200)

    [second, *_] = candles.time(1300)
    assert second.open_time_us == (HOUR + 1000) * 1000


def test_time_going_back_changes_nothing(candles):
    candles.trade(500)
    candles.time(2000)
    candles.time(0)
    candles.trade(600, 999, stored=100)

    candles.time(2500)
    assert candles.closed("1s") == [(0, 100, 100, 100, 100, 1, 1)]


def test_an_interval_that_began_before_the_start_is_never_closed():
    candles = Candles(start=0)
    candles.trade(-30_000, 90)
    candles.trade(-500, 91)
    candles.trade(61_000, 100)
    candles.time(3_601_000)

    # No candle opens before the start, and the earlier price fills the time until the first trade.
    assert candles.closed("1s")[0] == (0, 91, 91, 91, 91, 0, 0)
    assert candles.closed("1m")[:2] == [
        (0, 91, 91, 91, 91, 0, 0),
        (60, 100, 100, 100, 100, 1, 1),
    ]
    assert candles.closed("1h") == [(0, 100, 100, 100, 100, 1, 1)]


def _random_stream(seed):
    """(exchange time, seq, stored time, price, amount) in stored order, with every fault."""
    rng = random.Random(seed)
    trades = []
    for seq in range(1500):
        at = rng.randrange(-60_000, 600_000)
        delay = rng.choice((5, 100, 100, 900, 1100, 5000))
        trades.append((at, seq, at + delay, rng.randrange(900, 1100) / 10, rng.random()))
    trades += [(at, seq, stored + 700, *rest) for at, seq, stored, *rest in trades[::20]]
    return sorted(trades, key=lambda item: item[2])


def _play(stream, ticks):
    candles = Candles()
    events = [(stored, 0, item) for item in stream for stored in [item[2]]]
    events += [(now, 1, None) for now in ticks]
    for now, _, item in sorted(events, key=lambda event: event[:2]):
        if item is None:
            candles.time(now)
        else:
            at, seq, stored, price, amount = item
            candles.trade(at, price, seq=seq, stored=stored, amount=amount)
    return [c.SerializeToString() for c in candles.published if c.closed]


@pytest.mark.parametrize("seed", range(5))
def test_a_replay_gives_exactly_the_candles_of_the_live_run(seed):
    """Live, time passes every 250 ms. After a restart it does not until all trades are read."""
    stream = _random_stream(seed)

    live = _play(stream, ticks=range(-59_000, 610_001, 250))
    replayed = _play(stream, ticks=[610_000])

    assert live
    assert sorted(live) == sorted(replayed)
    assert len(set(live)) == len(live)


@pytest.mark.parametrize("seed", range(5))
def test_candles_match_a_plain_calculation(seed):
    stream = _random_stream(seed)
    candles = Candles()
    for at, seq, stored, price, amount in stream:
        candles.trade(at, price, seq=seq, stored=stored, amount=amount)
    candles.time(700_000)

    for interval, length_s in list(SECONDS.items())[:3]:
        length = length_s * 1000
        expected = {}
        for at, seq, stored, price, amount in stream:
            opens = at // length * length
            if opens >= 0 and stored < opens + length + 1000:
                expected.setdefault(opens / 1000, {}).setdefault(seq, (at, seq, price, amount))
        closed = {c[0]: c[1:] for c in candles.closed(interval)}
        assert {at for at, c in closed.items() if c[-1]} == expected.keys()
        for opens, trades in expected.items():
            ordered = sorted(trades.values())
            prices = [price for _, _, price, _ in ordered]
            assert closed[opens] == (
                *(prices[0], max(prices), min(prices), prices[-1]),
                pytest.approx(sum(amount for *_, amount in ordered)),
                len(ordered),
            )
        opened = [c[0] for c in candles.closed(interval)]
        assert all(b - a == length_s for a, b in pairwise(opened))
