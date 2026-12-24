"""Position and loss limits. Pure.

Closing is always allowed, whole. The part of an order that opens or adds is allowed whole or not
at all. An order that flips a position past a limit therefore only closes it.

Both limits are in USD. Profit in BTC and profit in USDC cannot be added together, so each fill's
profit is converted at the fill's own price, which is the USD price of the coin it was paid in.
"""

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

from orderflow.paper.position import Contract, closing_part


class Breach(StrEnum):
    POSITION = "position_limit"
    DAILY_LOSS = "loss_limit"


@dataclass(frozen=True, slots=True)
class Limits:
    max_position_usd: Decimal  # per symbol, over all strategies, longs and shorts added up
    daily_loss_usd: Decimal  # realized, after fees, all symbols, per UTC day


@dataclass(frozen=True, slots=True)
class Exposure:
    """What is at risk before the order."""

    held: Decimal  # by this strategy in this symbol, signed
    held_by_others: Decimal  # by other strategies in this symbol, unsigned
    day_pnl_usd: Decimal


def check(
    limits: Limits, exposure: Exposure, contract: Contract, change: Decimal, price: Decimal
) -> tuple[Decimal, Breach | None]:
    """The part of `change` that may be traded, and the limit that stopped the rest."""
    closing = closing_part(exposure.held, change)
    if closing == change:
        return change, None
    if exposure.day_pnl_usd <= -limits.daily_loss_usd:
        return closing, Breach.DAILY_LOSS
    size = exposure.held_by_others + abs(exposure.held + change)
    if contract.usd_value(size, price) > limits.max_position_usd:
        return closing, Breach.POSITION
    return change, None
