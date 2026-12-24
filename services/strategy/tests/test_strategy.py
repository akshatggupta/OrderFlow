import pytest

from orderflow.strategy.strategy import ImbalanceStrategy
from orderflow.v1 import orderflow_pb2 as pb

SECOND = 1_000_000_000
START = 1_800_000_000 * SECOND
WARM_UP_TRADES = 50


@pytest.fixture
def strategy():
    """Warmed up, with a moving average of 100."""
    strategy = ImbalanceStrategy(amount=10, cooldown_s=60)
    warm_up(strategy)
    return strategy


def warm_up(strategy, count=WARM_UP_TRADES):
    for _ in range(count):
        assert strategy.on_trade(pb.Trade(price=100)) is None


def quote(bid=101.0, ask=102.0, bid_sz=9.0, ask_sz=1.0, at_s=0.0):
    meta = pb.Meta(recv_ts_ns=START + int(at_s * SECOND))
    return pb.Quote(meta=meta, bid_px=bid, ask_px=ask, bid_sz=bid_sz, ask_sz=ask_sz)


def test_buys_at_the_ask_when_the_bid_is_heavy_and_the_price_is_above_average(strategy):
    assert strategy.on_quote(quote()) == pb.Signal(side=pb.SIDE_BUY, amount=10, ref_price=102)


def test_sells_at_the_bid_when_the_ask_is_heavy_and_the_price_is_below_average(strategy):
    signal = strategy.on_quote(quote(bid=98, ask=99, bid_sz=1, ask_sz=9))

    assert signal == pb.Signal(side=pb.SIDE_SELL, amount=10, ref_price=98)


@pytest.mark.parametrize(
    "unusable",
    [
        quote(bid=98, ask=99),  # heavy bid, but the price is falling
        quote(bid_sz=1, ask_sz=9),  # heavy ask, but the price is rising
        quote(bid_sz=5, ask_sz=5),  # balanced
        quote(bid=0, bid_sz=0),  # no bids
        quote(ask=0, ask_sz=0),  # no asks
        quote(bid=0, ask=0, bid_sz=0, ask_sz=0),
        quote(bid_sz=0, ask_sz=0),
        quote(bid=103, ask=102),  # crossed
    ],
)
def test_no_signal(strategy, unusable):
    assert strategy.on_quote(unusable) is None


def test_nothing_happens_before_enough_trades():
    strategy = ImbalanceStrategy(amount=10, cooldown_s=60)
    warm_up(strategy, WARM_UP_TRADES - 1)
    assert strategy.on_quote(quote()) is None

    warm_up(strategy, 1)
    assert strategy.on_quote(quote())


def test_signals_are_at_least_the_cooldown_apart(strategy):
    signals = [at for at in range(181) if strategy.on_quote(quote(at_s=at))]

    assert signals == [0, 60, 120, 180]


def test_a_reset_needs_a_new_warm_up_but_keeps_the_cooldown(strategy):
    assert strategy.on_quote(quote())
    strategy.reset()
    assert strategy.on_quote(quote(at_s=100)) is None

    warm_up(strategy)
    assert strategy.on_quote(quote(at_s=59)) is None
    assert strategy.on_quote(quote(at_s=60))


def test_the_average_follows_recent_trades(strategy):
    for _ in range(200):
        strategy.on_trade(pb.Trade(price=110))

    assert strategy.on_quote(quote(bid=109, ask=109.5)) is None
    assert strategy.on_quote(quote(bid=110, ask=110.5))
