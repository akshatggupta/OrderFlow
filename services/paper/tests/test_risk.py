from decimal import Decimal as D

import pytest

from orderflow.paper.position import Contract
from orderflow.paper.risk import Breach, Exposure, Limits, check

BTC = Contract(inverse=True, currency="BTC", taker_fee=D(0))
SOL = Contract(inverse=False, currency="USDC", taker_fee=D(0))
LIMITS = Limits(max_position_usd=D(1_000), daily_loss_usd=D(50))


def allowed(change, held=0, others=0, day_pnl=0, contract=BTC, price=50_000):
    exposure = Exposure(D(held), D(others), D(day_pnl))
    return check(LIMITS, exposure, contract, D(change), D(price))


@pytest.mark.parametrize("sign", [1, -1])
@pytest.mark.parametrize(
    ("change", "held", "others", "expected"),
    [
        (1_000, 0, 0, (1_000, None)),  # exactly the limit
        (1_010, 0, 0, (0, Breach.POSITION)),
        (500, 600, 0, (0, Breach.POSITION)),
        (400, 600, 0, (400, None)),
        (500, 0, 600, (0, Breach.POSITION)),  # another strategy uses the room
        (-600, 600, 5_000, (-600, None)),  # closing needs no room
        (-1_600, 600, 0, (-1_600, None)),  # flips to -1000
        (-1_700, 600, 0, (-600, Breach.POSITION)),  # would flip to -1100, so only closes
        (-100, 1_500, 0, (-100, None)),  # over the limit already, and shrinking
    ],
)
def test_position_limit(sign, change, held, others, expected):
    amount, breach = expected
    assert allowed(sign * change, sign * held, others) == (sign * amount, breach)


def test_a_linear_position_is_measured_at_its_price():
    assert allowed(10, contract=SOL, price=100) == (10, None)
    assert allowed("10.001", contract=SOL, price=100) == (0, Breach.POSITION)


@pytest.mark.parametrize(
    ("day_pnl", "change", "held", "expected"),
    [
        ("-49.99", 100, 0, (100, None)),
        (-50, 100, 0, (0, Breach.DAILY_LOSS)),
        (-50, -100, 0, (0, Breach.DAILY_LOSS)),
        (-50, -100, 100, (-100, None)),  # getting out is always allowed
        (-50, -200, 100, (-100, Breach.DAILY_LOSS)),
        (50, 100, 0, (100, None)),  # a profit is not a loss
    ],
)
def test_daily_loss_limit(day_pnl, change, held, expected):
    assert allowed(change, held, day_pnl=day_pnl) == expected
