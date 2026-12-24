"""Position and profit arithmetic. Pure, and in Decimal throughout.

An inverse contract (BTC-PERPETUAL) is sized in USD and pays in the coin. A linear contract
(SOL_USDC-PERPETUAL) is sized in the coin and pays in USDC. Amounts are signed: negative is short.
"""

from dataclasses import dataclass
from decimal import Decimal

ZERO = Decimal(0)
# Profit and fees are rounded once, here. The position's total is then exactly the sum of its fills.
_ROUNDING = Decimal("1e-12")


def to_decimal(value: float) -> Decimal:
    """The number a person would write: 0.1 stays 0.1, not 0.1000000000000000055."""
    return Decimal(repr(value))


@dataclass(frozen=True, slots=True)
class Contract:
    inverse: bool
    currency: str  # of profit and fees
    taker_fee: Decimal  # 0.0005 is 0.05%

    def pnl(self, amount: Decimal, entry: Decimal, exit_: Decimal) -> Decimal:
        """Profit of `amount` opened at `entry` and valued at `exit_`, in `currency`."""
        change = 1 / entry - 1 / exit_ if self.inverse else exit_ - entry
        return (amount * change).quantize(_ROUNDING)

    def fee(self, amount: Decimal, price: Decimal) -> Decimal:
        value = abs(amount) / price if self.inverse else abs(amount) * price
        return (value * self.taker_fee).quantize(_ROUNDING)

    def usd_value(self, amount: Decimal, price: Decimal) -> Decimal:
        """The size of a position in USD. A USD stablecoin counts as one dollar."""
        return abs(amount) if self.inverse else abs(amount) * price

    def average(
        self, held: Decimal, held_price: Decimal, added: Decimal, price: Decimal
    ) -> Decimal:
        """Entry price after adding on the same side: a harmonic mean for inverse contracts."""
        total = held + added
        if self.inverse:
            return total / (held / held_price + added / price)
        return (held * held_price + added * price) / total


@dataclass(frozen=True, slots=True)
class Position:
    amount: Decimal = ZERO
    avg_price: Decimal = ZERO  # 0 when flat
    realized_pnl: Decimal = ZERO  # after fees


@dataclass(frozen=True, slots=True)
class Execution:
    """What one fill did."""

    position: Position
    realized_pnl: Decimal  # before the fee
    fee: Decimal


def execute(position: Position, contract: Contract, change: Decimal, price: Decimal) -> Execution:
    """Trade `change` (negative to sell) at `price`: add, reduce, close or flip the position."""
    held = position.amount
    closed = closing_part(held, change)
    realized = contract.pnl(-closed, position.avg_price, price) if closed else ZERO
    fee = contract.fee(change, price)

    amount = held + change
    if amount == 0:
        avg_price = ZERO
    elif closed == change:  # reduced, so the rest keeps its entry price
        avg_price = position.avg_price
    elif closed or not held:  # flipped or newly opened: everything left was bought here
        avg_price = price
    else:
        avg_price = contract.average(held, position.avg_price, change, price)
    return Execution(
        Position(amount, avg_price, position.realized_pnl + realized - fee), realized, fee
    )


def closing_part(held: Decimal, change: Decimal) -> Decimal:
    """How much of `change` closes what is held, with the sign of `change`."""
    if held * change >= 0:
        return ZERO
    return change if abs(change) <= abs(held) else -held
