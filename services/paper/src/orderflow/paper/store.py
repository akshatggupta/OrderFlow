"""Fills and positions in the database, which is the truth about both.

One transaction holds the check for an earlier fill, the risk check, the fill and the position.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta

import asyncpg

from orderflow.paper.market import Instrument, Offer
from orderflow.paper.position import Contract, Position, execute, to_decimal
from orderflow.paper.risk import Breach, Exposure, Limits, check
from orderflow.v1 import orderflow_pb2 as pb

# Any fixed number. Fills are saved one at a time, so that each one sees the position and the
# losses the previous one left behind. It holds between processes too.
_LOCK = 7_231_906

_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)

_DAY_PNL_USD = """
SELECT coalesce(sum((realized_pnl - fee) * CASE WHEN inverse THEN price ELSE 1 END), 0)
FROM paper_fills JOIN instruments USING (exchange, symbol)
WHERE time >= $1 AND time < $2
"""

_INSERT_FILL = """
INSERT INTO paper_fills (signal_id, time, strategy, exchange, symbol, side, amount, price, fee,
                         realized_pnl, currency)
VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11)
RETURNING *
"""

_SAVE_POSITION = """
INSERT INTO paper_positions (strategy, exchange, symbol, amount, avg_price, realized_pnl, currency,
                             updated_at)
VALUES ($1, $2, $3, $4, $5, $6, $7, $8)
ON CONFLICT (strategy, exchange, symbol) DO UPDATE
SET amount = EXCLUDED.amount, avg_price = EXCLUDED.avg_price,
    realized_pnl = EXCLUDED.realized_pnl, updated_at = EXCLUDED.updated_at
"""


@dataclass(frozen=True, slots=True)
class Saved:
    """The one fill of a signal, and whether this call made it."""

    fill: pb.PaperFill
    new: bool


@dataclass(frozen=True, slots=True)
class OpenPosition:
    strategy: str
    instrument: Instrument
    position: Position


class Store:
    def __init__(self, pool: asyncpg.Pool, limits: Limits) -> None:
        self._pool = pool
        self._limits = limits

    async def find(self, signal_id: str) -> Saved | None:
        return await _find(self._pool, signal_id)

    async def fill(self, signal: pb.Signal, offer: Offer, contract: Contract) -> Saved | Breach:
        """Trade the signal at `offer`, unless it was traded before or breaks a limit."""
        async with self._pool.acquire() as connection, connection.transaction():
            await connection.execute("SELECT pg_advisory_xact_lock($1)", _LOCK)
            if earlier := await _find(connection, signal.signal_id):
                return earlier
            return await self._fill(connection, signal, offer, contract)

    async def _fill(
        self, connection: asyncpg.Connection, signal: pb.Signal, offer: Offer, contract: Contract
    ) -> Saved | Breach:
        key = (signal.strategy, signal.exchange, signal.symbol)
        filled_at = _EPOCH + timedelta(microseconds=offer.seen_ns // 1000)
        day = datetime.combine(filled_at.date(), time.min, UTC)

        row = await connection.fetchrow(
            "SELECT amount, avg_price, realized_pnl FROM paper_positions "
            "WHERE strategy = $1 AND exchange = $2 AND symbol = $3",
            *key,
        )
        position = Position(**row) if row else Position()
        exposure = Exposure(
            held=position.amount,
            held_by_others=await connection.fetchval(
                "SELECT coalesce(sum(abs(amount)), 0) FROM paper_positions "
                "WHERE strategy <> $1 AND exchange = $2 AND symbol = $3",
                *key,
            ),
            day_pnl_usd=await connection.fetchval(_DAY_PNL_USD, day, day + timedelta(days=1)),
        )
        amount = min(to_decimal(signal.amount), offer.amount)
        wanted = amount if signal.side == pb.SIDE_BUY else -amount
        change, breach = check(self._limits, exposure, contract, wanted, offer.price)
        if breach and not change:
            return breach

        execution = execute(position, contract, change, offer.price)
        fill = await connection.fetchrow(
            _INSERT_FILL,
            signal.signal_id,
            filled_at,
            *key,
            signal.side,
            abs(change),
            offer.price,
            execution.fee,
            execution.realized_pnl,
            contract.currency,
        )
        position = execution.position
        await connection.execute(
            _SAVE_POSITION,
            *key,
            position.amount,
            position.avg_price,
            position.realized_pnl,
            contract.currency,
            filled_at,
        )
        return Saved(_to_message(fill), new=True)

    async def positions(self) -> list[OpenPosition]:
        """Every position, including the ones that are flat now."""
        rows = await self._pool.fetch("SELECT * FROM paper_positions")
        return [
            OpenPosition(
                row["strategy"],
                (row["exchange"], row["symbol"]),
                Position(row["amount"], row["avg_price"], row["realized_pnl"]),
            )
            for row in rows
        ]


async def _find(source: asyncpg.Pool | asyncpg.Connection, signal_id: str) -> Saved | None:
    row = await source.fetchrow("SELECT * FROM paper_fills WHERE signal_id = $1", signal_id)
    return Saved(_to_message(row), new=False) if row else None


def _to_message(row: asyncpg.Record) -> pb.PaperFill:
    return pb.PaperFill(
        signal_id=row["signal_id"],
        strategy=row["strategy"],
        exchange=row["exchange"],
        symbol=row["symbol"],
        side=row["side"],
        amount=float(row["amount"]),
        price=float(row["price"]),
        fee=float(row["fee"]),
        realized_pnl=float(row["realized_pnl"]),
        currency=row["currency"],
        filled_ns=(row["time"] - _EPOCH) // timedelta(microseconds=1) * 1000,
    )
