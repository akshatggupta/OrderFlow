import asyncio
from decimal import Decimal as D

import pytest

from orderflow.paper.market import MAX_AGE_NS, Market, Offer, StalePrice
from orderflow.v1 import orderflow_pb2 as pb

BTC = ("deribit", "BTC-PERPETUAL")
NOW = 1_800_000_000_000_000_000


def quote(seen=NOW, bid=(100.0, 5.0), ask=(101.0, 7.0), symbol=BTC[1]):
    meta = pb.Meta(exchange=BTC[0], symbol=symbol, recv_ts_ns=seen)
    return pb.Quote(meta=meta, bid_px=bid[0], bid_sz=bid[1], ask_px=ask[0], ask_sz=ask[1])


def ticker(mark, seen=NOW):
    meta = pb.Meta(exchange=BTC[0], symbol=BTC[1], recv_ts_ns=seen)
    return pb.Ticker(meta=meta, mark_price=mark)


@pytest.fixture
def market():
    return Market()


async def waiting(market, side=pb.SIDE_BUY, after=NOW):
    task = asyncio.create_task(market.next_offer(BTC, side, after))
    await asyncio.sleep(0)
    return task


async def settled(task):
    for _ in range(3):
        await asyncio.sleep(0)
    return task.done()


async def test_a_buyer_takes_the_ask_and_a_seller_the_bid(market):
    buyer = await waiting(market, pb.SIDE_BUY)
    seller = await waiting(market, pb.SIDE_SELL)
    market.on_quote(quote(), NOW)

    assert await buyer == Offer(D(101), D(7), NOW)
    assert await seller == Offer(D(100), D(5), NOW)


async def test_only_a_quote_seen_after_the_delay_counts(market):
    order = await waiting(market, after=NOW)
    market.on_quote(quote(seen=NOW - 1, ask=(90.0, 1.0)), NOW)
    assert not await settled(order)

    market.on_quote(quote(seen=NOW), NOW)
    market.on_quote(quote(seen=NOW + 1, ask=(90.0, 1.0)), NOW)
    assert (await order).price == 101


@pytest.mark.parametrize(
    "useless",
    [
        quote(ask=(0.0, 0.0)),
        quote(ask=(101.0, 0.0)),
        quote(ask=(float("nan"), 1.0)),
        quote(ask=(101.0, float("inf"))),
        quote(symbol="ETH-PERPETUAL"),
    ],
)
async def test_an_empty_or_broken_side_is_skipped(market, useless):
    order = await waiting(market)
    market.on_quote(useless, NOW)
    assert not await settled(order)

    market.on_quote(quote(), NOW)
    assert (await order).price == 101


async def test_an_old_quote_is_never_used(market):
    order = await waiting(market, after=NOW)
    with pytest.raises(StalePrice):
        market.on_quote(quote(seen=NOW), NOW + MAX_AGE_NS + 1)

    assert not await settled(order)
    assert market.mark(BTC) is None
    order.cancel()


async def test_an_order_that_gave_up_leaves_nothing_behind(market):
    order = await waiting(market)
    order.cancel()
    assert await settled(order)
    market.on_quote(quote(), NOW)

    assert not market._waiters[BTC]


def test_the_mark_price_wins_over_the_middle(market):
    assert market.mark(BTC) is None
    market.on_quote(quote(), NOW)
    assert market.mark(BTC) == D("100.5")
    market.on_ticker(ticker(0.0), NOW)
    assert market.mark(BTC) == D("100.5")
    market.on_ticker(ticker(100.25), NOW)
    market.on_quote(quote(bid=(200.0, 1.0)), NOW)
    assert market.mark(BTC) == D("100.25")
    with pytest.raises(StalePrice):
        market.on_ticker(ticker(1.0), NOW + MAX_AGE_NS + 1)
    assert market.mark(BTC) == D("100.25")
