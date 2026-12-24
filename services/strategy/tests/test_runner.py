import pytest
from prometheus_client import REGISTRY

from orderflow.strategy.runner import LiveChecks, SymbolRunner
from orderflow.v1 import orderflow_pb2 as pb

NOW = 1_800_000_000_000_000_000
MS = 1_000_000


class FakeStrategy:
    """Signals on every message, and remembers what happened."""

    name = "fake"

    def __init__(self):
        self.calls = []

    def on_quote(self, quote):
        self.calls.append(("quote", quote.meta.seq))
        return pb.Signal(side=pb.SIDE_BUY, amount=1, ref_price=5)

    def on_trade(self, trade):
        self.calls.append(("trade", trade.meta.seq))
        return pb.Signal(side=pb.SIDE_SELL, amount=1, ref_price=5)

    def reset(self):
        self.calls.append("reset")


@pytest.fixture
def strategy():
    return FakeStrategy()


@pytest.fixture
def runner(strategy):
    return SymbolRunner(strategy)


def meta(seq, run_id=7, age_ms=0):
    return pb.Meta(
        exchange="deribit", symbol="BTC", run_id=run_id, seq=seq, recv_ts_ns=NOW - age_ms * MS
    )


def quote(seq, **kwargs):
    return pb.Quote(meta=meta(seq, **kwargs))


def trade(seq, **kwargs):
    return pb.Trade(meta=meta(seq, **kwargs))


def resets(reason):
    return REGISTRY.get_sample_value("orderflow_strategy_resets_total", {"reason": reason}) or 0


def test_a_signal_is_completed_from_the_message_that_caused_it(runner):
    assert runner.handle(quote(3)) == pb.Signal(
        signal_id="fake:deribit:BTC:quote:7:3",
        strategy="fake",
        exchange="deribit",
        symbol="BTC",
        side=pb.SIDE_BUY,
        amount=1,
        ref_price=5,
        source_recv_ns=NOW,
        expires_ns=NOW + 1000 * MS,
    )


def test_a_quote_and_a_trade_with_the_same_number_have_different_ids(runner):
    assert runner.handle(quote(3)).signal_id != runner.handle(trade(3)).signal_id


def test_trades_in_sequence_do_not_reset_even_when_they_start_midway(runner, strategy):
    for seq in (50, 51, 52):
        runner.handle(trade(seq))

    assert "reset" not in strategy.calls


@pytest.mark.parametrize("seq", [12, 10, 9])  # missed, repeated, out of order
def test_a_break_in_the_trades_resets_before_the_trade_is_used(runner, strategy, seq):
    runner.handle(trade(10))
    runner.handle(trade(seq))

    assert strategy.calls == [("trade", 10), "reset", ("trade", seq)]


def test_missing_quotes_do_not_matter(runner, strategy):
    runner.handle(quote(1))
    runner.handle(quote(9))

    assert "reset" not in strategy.calls


def test_a_new_run_resets_once_and_starts_counting_again(runner, strategy):
    runner.handle(trade(10))
    runner.handle(quote(1, run_id=8))
    runner.handle(trade(1, run_id=8))
    runner.handle(trade(2, run_id=8))

    assert strategy.calls.count("reset") == 1
    assert strategy.calls[1] == "reset"


def test_a_problem_resets_and_hides_the_message(runner, strategy):
    before = resets("late_message")
    runner.handle(quote(1))

    assert runner.handle(quote(2), problem="late_message") is None
    assert runner.handle(quote(3), problem="late_message") is None

    assert strategy.calls == [("quote", 1), "reset"]
    assert resets("late_message") == before + 1  # one reset, however long the problem lasts


def test_a_trade_with_a_problem_still_counts_in_the_sequence(runner, strategy):
    runner.handle(trade(1))
    runner.handle(trade(2), problem="late_message")
    runner.handle(trade(3))

    assert strategy.calls == [("trade", 1), "reset", ("trade", 3)]


def status(age_ms=0, connected=True, run_id=7):
    return pb.FeedStatus(
        exchange="deribit", connected=connected, run_id=run_id, sent_ns=NOW - age_ms * MS
    )


@pytest.mark.parametrize(
    ("latest", "age_ms", "problem"),
    [
        (None, 0, "no_feed_status"),
        (status(age_ms=2999), 49, None),
        (status(age_ms=3000), 0, "no_feed_status"),
        (status(connected=False), 0, "feed_disconnected"),
        (status(run_id=8), 0, "feed_restarted"),
        (status(), 50, "late_message"),
    ],
)
def test_live_checks(latest, age_ms, problem):
    checks = LiveChecks(max_age_ms=50)
    if latest:
        checks.on_status(latest)

    assert checks.problem(meta(1, age_ms=age_ms), NOW) == problem


def test_the_status_of_another_exchange_does_not_count():
    checks = LiveChecks(max_age_ms=50)
    checks.on_status(pb.FeedStatus(exchange="other", connected=True, run_id=7, sent_ns=NOW))

    assert checks.problem(meta(1), NOW) == "no_feed_status"
