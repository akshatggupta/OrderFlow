"""Every expected number here can be checked by hand."""

import random
from decimal import Decimal as D

import pytest

from orderflow.paper.position import Contract, Position, execute, to_decimal

BTC = Contract(inverse=True, currency="BTC", taker_fee=D("0.0005"))
SOL = Contract(inverse=False, currency="USDC", taker_fee=D("0.0005"))
FLAT = Position()


def trade(contract, *trades, start=FLAT):
    """Run (change, price) pairs and return the last execution."""
    position = start
    for change, price in trades:
        execution = execute(position, contract, D(change), D(price))
        position = execution.position
    return execution


def test_floats_become_the_number_a_person_would_write():
    assert to_decimal(0.1) == D("0.1")
    assert to_decimal(84123.5) == D("84123.5")
    assert to_decimal(1e-07) == D("0.0000001")


@pytest.mark.parametrize(
    ("contract", "change", "price", "fee"),
    [
        (BTC, 10_000, 50_000, "0.0001"),  # 0.2 BTC x 0.05%
        (BTC, -10_000, 50_000, "0.0001"),
        (SOL, 10, 100, "0.5"),  # 1000 USDC x 0.05%
        (SOL, -10, 100, "0.5"),
    ],
)
def test_opening_costs_the_fee(contract, change, price, fee):
    result = trade(contract, (change, price))

    assert result.fee == D(fee)
    assert result.realized_pnl == 0
    assert result.position == Position(D(change), D(price), -D(fee))


@pytest.mark.parametrize(
    ("contract", "first", "second", "average"),
    [
        # 30000/60000 + 30000/30000 = 1.5 BTC for 60000 USD. A plain mean would say 45000.
        (BTC, (30_000, 60_000), (30_000, 30_000), 40_000),
        (BTC, (-30_000, 60_000), (-30_000, 30_000), 40_000),
        # (10 x 100 + 30 x 120) / 40
        (SOL, (10, 100), (30, 120), 115),
        (SOL, (-10, 100), (-30, 120), 115),
    ],
)
def test_adding_averages_the_entry_price(contract, first, second, average):
    result = trade(contract, first, second)

    assert result.position.amount == first[0] + second[0]
    assert result.position.avg_price == average
    assert result.realized_pnl == 0


@pytest.mark.parametrize(
    ("contract", "opened", "closed", "pnl"),
    [
        (BTC, (10_000, 50_000), (-10_000, 62_500), "0.04"),  # 0.20 - 0.16
        (BTC, (10_000, 50_000), (-10_000, 40_000), "-0.05"),  # 0.20 - 0.25
        (BTC, (-10_000, 50_000), (10_000, 40_000), "0.05"),
        (BTC, (-10_000, 50_000), (10_000, 62_500), "-0.04"),
        (SOL, (10, 100), (-10, 125), "250"),
        (SOL, (10, 100), (-10, 90), "-100"),
        (SOL, (-10, 100), (10, 90), "100"),
        (SOL, (-10, 100), (10, 125), "-250"),
    ],
)
def test_closing_realizes_the_profit_and_leaves_nothing(contract, opened, closed, pnl):
    opening = trade(contract, opened)
    result = trade(contract, closed, start=opening.position)

    assert result.realized_pnl == D(pnl)
    assert result.position == Position(D(0), D(0), D(pnl) - opening.fee - result.fee)


@pytest.mark.parametrize(
    ("contract", "opened", "reduced", "pnl", "left"),
    [
        (BTC, (10_000, 50_000), (-2_500, 62_500), "0.01", 7_500),
        (BTC, (-10_000, 50_000), (2_500, 40_000), "0.0125", -7_500),
        (SOL, (10, 100), (-4, 125), "100", 6),
        (SOL, (-10, 100), (4, 125), "-100", -6),
    ],
)
def test_reducing_keeps_the_entry_price(contract, opened, reduced, pnl, left):
    result = trade(contract, opened, reduced)

    assert result.realized_pnl == D(pnl)
    assert (result.position.amount, result.position.avg_price) == (left, opened[1])


@pytest.mark.parametrize(
    ("contract", "opened", "flipped", "pnl", "fee", "left"),
    [
        # Closes 10000 and opens 15000 the other way. The fee is on all 25000: 0.4 BTC x 0.05%.
        (BTC, (10_000, 50_000), (-25_000, 62_500), "0.04", "0.0002", -15_000),
        (BTC, (-10_000, 50_000), (25_000, 62_500), "-0.04", "0.0002", 15_000),
        (SOL, (10, 100), (-14, 125), "250", "0.875", -4),
        (SOL, (-10, 100), (14, 125), "-250", "0.875", 4),
    ],
)
def test_flipping_closes_everything_and_opens_at_the_new_price(
    contract, opened, flipped, pnl, fee, left
):
    result = trade(contract, opened, flipped)

    assert result.realized_pnl == D(pnl)
    assert result.fee == D(fee)
    assert (result.position.amount, result.position.avg_price) == (left, flipped[1])


def test_unrealized_profit_uses_the_same_formula():
    assert BTC.pnl(D(10_000), D(50_000), D(62_500)) == D("0.04")
    assert BTC.pnl(D(-10_000), D(50_000), D(62_500)) == D("-0.04")
    assert SOL.pnl(D(-10), D(100), D("99.5")) == D(5)


def test_the_value_of_a_position_in_usd():
    assert BTC.usd_value(D(-10_000), D(50_000)) == 10_000
    assert SOL.usd_value(D(-10), D("85.5")) == 855


@pytest.mark.parametrize("contract", [BTC, SOL])
def test_a_long_history_adds_up_exactly(contract):
    """No cent is lost to rounding, and splitting trades does not change the profit."""
    rng = random.Random(7)
    position, amount, net, cash = FLAT, D(0), D(0), D(0)
    for _ in range(2_000):
        change = D(rng.choice([-1, 1]) * rng.randrange(10, 5_000, 10))
        price = D(rng.randrange(100_000, 200_000)) / 2
        result = execute(position, contract, change, price)
        position = result.position
        amount += change
        net += result.realized_pnl - result.fee
        cash += change / price if contract.inverse else -change * price
        cash -= result.fee
        assert (position.avg_price == 0) == (amount == 0)
    assert (position.amount, position.realized_pnl) == (amount, net)

    # Closing it all must leave the money that went in and out.
    last = D(75_000)
    unrealized = contract.pnl(position.amount, position.avg_price, last)
    cash += -amount / last if contract.inverse else amount * last
    assert abs(position.realized_pnl + unrealized - cash) < D("1e-8")
