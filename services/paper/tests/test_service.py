"""The parts of the service that need neither NATS nor a database."""

import asyncio
from decimal import Decimal as D
from decimal import InvalidOperation

import asyncpg
import pytest
from google.protobuf.message import DecodeError

from orderflow.paper import service
from orderflow.paper.instruments import Instruments
from orderflow.paper.market import Market, Offer
from orderflow.paper.position import Contract, Position
from orderflow.paper.service import parse_signal, position_message
from orderflow.paper.store import OpenPosition, Saved
from orderflow.v1 import orderflow_pb2 as pb

BTC = Contract(inverse=True, currency="BTC", taker_fee=D(0))


def signal(**changes):
    fields = {
        "signal_id": "s1",
        "strategy": "imbalance",
        "exchange": "deribit",
        "symbol": "BTC-PERPETUAL",
        "side": pb.SIDE_BUY,
        "amount": 10.0,
        "created_ns": 1,
        "expires_ns": 2,
    }
    return pb.Signal(**fields | changes).SerializeToString()


def test_a_complete_signal_is_accepted():
    assert parse_signal(signal()).signal_id == "s1"


@pytest.mark.parametrize(
    "changes",
    [
        {"signal_id": ""},
        {"signal_id": "a\x00b"},
        {"signal_id": "a" * 201},
        {"signal_id": "a\r\nNats-Expected-Stream: X"},
        {"strategy": ""},
        {"strategy": "two.parts"},
        {"strategy": "nul\x00"},
        {"symbol": "*"},
        {"exchange": "a b"},
        {"side": pb.SIDE_UNSPECIFIED},
        {"side": 7},
        {"amount": 0.0},
        {"amount": -1.0},
        {"amount": float("nan")},
        {"amount": float("inf")},
        {"created_ns": 0},
    ],
)
def test_an_unusable_signal_is_refused(changes):
    with pytest.raises(ValueError):
        parse_signal(signal(**changes))


def test_bytes_that_are_no_signal_are_refused():
    with pytest.raises(DecodeError):
        parse_signal(b"\xff\xff\xff")


class FakeMsg:
    subject = "signals.imbalance.deribit.BTC-PERPETUAL"

    def __init__(self, data):
        self.data = data
        self.calls = []

    async def ack(self):
        self.calls.append("ack")

    async def term(self):
        self.calls.append("term")

    async def in_progress(self):
        self.calls.append("in_progress")


class FakeStore:
    """Raises each error in turn, then knows of no earlier fill."""

    def __init__(self, *errors):
        self.errors = list(errors)

    async def find(self, signal_id):
        if self.errors:
            raise self.errors.pop(0)


async def handle(monkeypatch, *errors):
    """Handle an expired signal, which only looks for an earlier fill."""
    monkeypatch.setattr(service, "_DATABASE_RETRY_S", 0)
    store = FakeStore(*errors)
    instruments = Instruments(pool=None, api_url="")
    msg = FakeMsg(signal())
    await service.Trader(None, store, Market(), instruments, fill_delay_ns=0).handle(msg)
    return msg.calls


async def test_the_database_being_away_is_waited_out(monkeypatch):
    away = asyncpg.CannotConnectNowError("starting up"), asyncpg.InterfaceError("closed")

    assert await handle(monkeypatch, *away) == ["ack"]


async def test_the_signal_stays_ours_while_the_database_is_away(monkeypatch):
    monkeypatch.setattr(service, "_REMIND_S", 0.01)
    msg = FakeMsg(signal())

    async with service._kept_from_others(msg):
        await asyncio.sleep(0.05)
    reminders = len(msg.calls)
    await asyncio.sleep(0.03)

    assert reminders >= 2
    assert len(msg.calls) == reminders


class FillingStore:
    """Saves fills, but only once the database is back."""

    def __init__(self):
        self.back = asyncio.Event()
        self.saved = []

    async def fill(self, signal, offer, contract):
        if not self.back.is_set():
            raise asyncpg.InterfaceError("closed")
        self.saved.append(signal.signal_id)
        return Saved(pb.PaperFill(signal_id=signal.signal_id, exchange="e", symbol="s"), new=True)


class FakeStream:
    def __init__(self, *errors):
        self.errors = list(errors)

    async def publish(self, *args, **kwargs):
        if self.errors:
            raise self.errors.pop(0)


def trader(monkeypatch, stream, store):
    monkeypatch.setattr(service, "_DATABASE_RETRY_S", 0.01)
    monkeypatch.setattr(service.subjects, "paper_fill", lambda *names: "paper.fill")

    async def next_offer(self, signal):
        return Offer(D(1), D(1), seen_ns=1)

    monkeypatch.setattr(service.Trader, "_next_offer", next_offer)
    instruments = Instruments(pool=None, api_url="")
    monkeypatch.setattr(instruments, "get", lambda instrument: BTC)
    return service.Trader(stream, store, Market(), instruments, fill_delay_ns=0)


async def test_fills_that_wait_for_the_database_are_saved_in_order(monkeypatch):
    store = FillingStore()
    trades = trader(monkeypatch, FakeStream(), store)
    names = [f"s{number}" for number in range(20)]

    async with asyncio.TaskGroup() as tasks:
        for name in names:
            msg = FakeMsg(signal(signal_id=name, expires_ns=2**62))
            tasks.create_task(trades.handle(msg))
            await asyncio.sleep(0.001)
        store.back.set()

    assert store.saved == names


async def test_a_fill_that_was_not_sent_is_not_acked(monkeypatch):
    store = FillingStore()
    store.back.set()
    trades = trader(monkeypatch, FakeStream(TimeoutError()), store)
    first, again = (FakeMsg(signal(expires_ns=2**62)) for _ in range(2))

    await trades.handle(first)
    await trades.handle(again)

    assert first.calls == []
    assert again.calls == ["ack"]


@pytest.mark.parametrize(
    "refused",
    [
        asyncpg.exceptions._base.DataError("does not fit"),  # is an InterfaceError as well
        asyncpg.CharacterNotInRepertoireError("NUL"),
        InvalidOperation(),
    ],
)
async def test_a_signal_the_database_refuses_is_given_up(monkeypatch, refused):
    assert await handle(monkeypatch, refused) == ["term"]


def held(amount, avg_price):
    position = Position(D(amount), D(avg_price), D("-0.001"))
    return OpenPosition("imbalance", ("deribit", "BTC-PERPETUAL"), position)


def test_an_open_position_is_valued_at_the_mark_price():
    message = position_message(held(-10_000, 50_000), BTC, D(40_000))

    assert (message.amount, message.avg_price) == (-10_000, 50_000)
    assert message.unrealized_pnl == 0.05
    assert message.mark_price == 40_000
    assert message.realized_pnl == -0.001
    assert message.currency == "BTC"


@pytest.mark.parametrize("position", [held(0, 0), held(100, 50_000)])
def test_without_a_position_or_a_price_nothing_is_valued(position):
    mark = D(40_000) if position.position.amount == 0 else None
    message = position_message(position, BTC, mark)

    assert (message.unrealized_pnl, message.mark_price) == (0, 0)
