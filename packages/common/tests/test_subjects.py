import pytest

from orderflow.common import subjects


@pytest.mark.parametrize(
    ("build", "expected"),
    [
        (subjects.quote, "marketdata.quote.deribit.BTC-PERPETUAL"),
        (subjects.trade, "marketdata.trade.deribit.BTC-PERPETUAL"),
        (subjects.ticker, "marketdata.ticker.deribit.BTC-PERPETUAL"),
    ],
)
def test_market_data_subjects(build, expected):
    assert build("deribit", "BTC-PERPETUAL") == expected


def test_feed_status_subject():
    assert subjects.feed_status("deribit") == "status.feed.deribit"


@pytest.mark.parametrize("symbol", ["", "BTC.PERP", "*", ">", "BTC>", "BTC PERP", "BTC\n"])
def test_symbols_that_would_change_the_subject_are_rejected(symbol):
    with pytest.raises(ValueError, match="subject token"):
        subjects.quote("deribit", symbol)
