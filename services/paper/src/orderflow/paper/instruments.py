"""Contract details. Deribit is asked once per symbol, ever: the answer stays in the database.

To pick up a changed fee, update the row in `instruments` and restart the service.
"""

import asyncio
import json
import logging
from decimal import Decimal

import asyncpg
import httpx
from prometheus_client import Counter

from orderflow.database.connection import UNAVAILABLE, stop_if_cancelled
from orderflow.paper.market import Instrument
from orderflow.paper.position import Contract

EXCHANGE = "deribit"
METHOD = "public/get_instrument"

_TIMEOUT_S = 10
_SAVE_RETRY_S = 1
_FIRST_DELAY_S = 5
_RATE_LIMITED_DELAY_S = 60
_MAX_DELAY_S = 900
_TOO_MANY_REQUESTS = 10028

_REQUESTS = Counter(
    "orderflow_paper_exchange_requests_total", "Requests sent to the exchange", ["method"]
)

log = logging.getLogger(__name__)


class NoDetails(Exception):
    """The exchange did not answer, or not with an instrument we can trade."""

    def __init__(self, reason: str, *, rate_limited: bool = False) -> None:
        super().__init__(reason)
        self.rate_limited = rate_limited


class Instruments:
    def __init__(self, pool: asyncpg.Pool, api_url: str) -> None:
        self._pool = pool
        self._api_url = api_url
        self._contracts: dict[Instrument, Contract] = {}
        self._requested: set[str] = set()
        self._missing: asyncio.Queue[str] = asyncio.Queue()

    async def load(self) -> None:
        """Read what is already saved. Call it before anything else."""
        for row in await self._pool.fetch("SELECT * FROM instruments"):
            self._contracts[row["exchange"], row["symbol"]] = Contract(
                row["inverse"], row["settlement_currency"], row["taker_fee"]
            )

    def get(self, instrument: Instrument) -> Contract | None:
        return self._contracts.get(instrument)

    def want(self, instrument: Instrument) -> None:
        """Have the details of this instrument fetched, unless we know or already asked."""
        exchange, symbol = instrument
        if instrument in self._contracts or symbol in self._requested or exchange != EXCHANGE:
            return
        self._requested.add(symbol)
        self._missing.put_nowait(symbol)

    async def fetch_missing(self) -> None:
        """Ask for the wanted instruments, one at a time, for as long as the service runs."""
        failures = 0
        async with httpx.AsyncClient(timeout=_TIMEOUT_S) as client:
            while True:
                symbol = await self._missing.get()
                try:
                    contract = await self._fetch(client, symbol)
                except NoDetails as error:
                    delay = retry_delay_s(failures, error.rate_limited)
                    failures += 1
                    log.warning("No details for %s, next try in %d s: %s", symbol, delay, error)
                    self._missing.put_nowait(symbol)  # last in line, so others get their turn
                    await asyncio.sleep(delay)
                else:
                    failures = 0
                    await self._save(symbol, contract)
                    self._contracts[EXCHANGE, symbol] = contract

    async def _fetch(self, client: httpx.AsyncClient, symbol: str) -> Contract:
        _REQUESTS.labels(METHOD).inc()
        try:
            response = await client.get(
                f"{self._api_url}/{METHOD}", params={"instrument_name": symbol}
            )
        except httpx.HTTPError as error:
            raise NoDetails(repr(error)) from None
        if response.status_code == httpx.codes.TOO_MANY_REQUESTS:
            raise NoDetails("too many requests", rate_limited=True)
        return parse_instrument(response.text)

    async def _save(self, symbol: str, contract: Contract) -> None:
        while True:
            try:
                await self._pool.execute(
                    "INSERT INTO instruments "
                    "(exchange, symbol, inverse, settlement_currency, taker_fee) "
                    "VALUES ($1, $2, $3, $4, $5) ON CONFLICT DO NOTHING",
                    EXCHANGE,
                    symbol,
                    contract.inverse,
                    contract.currency,
                    contract.taker_fee,
                )
            except UNAVAILABLE as error:
                stop_if_cancelled()
                log.warning("Cannot save %s, trying again: %s", symbol, type(error).__name__)
                await asyncio.sleep(_SAVE_RETRY_S)
            else:
                return


def retry_delay_s(failures: int, rate_limited: bool) -> int:
    """Doubles with each failure in a row, and starts higher when we asked too often."""
    first = _RATE_LIMITED_DELAY_S if rate_limited else _FIRST_DELAY_S
    return min(first * 2 ** min(failures, 10), _MAX_DELAY_S)


def parse_instrument(body: str) -> Contract:
    """Numbers are read as Decimal, so the fee is exactly what the exchange wrote."""
    try:
        reply = json.loads(body, parse_float=Decimal, parse_int=Decimal)
        if error := reply.get("error"):
            code = int(error["code"])
            raise NoDetails(f"error {code}", rate_limited=code == _TOO_MANY_REQUESTS)
        result = reply["result"]
        kind = (result["kind"], result["instrument_type"])
        if kind not in (("future", "reversed"), ("future", "linear")):
            raise NoDetails(f"cannot trade a contract of type {kind}")
        fee = result["taker_commission"]
        if not isinstance(fee, Decimal):
            raise NoDetails("the fee is not a number")
        return Contract(kind[1] == "reversed", str(result["settlement_currency"]), fee)
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        raise NoDetails(f"unreadable reply: {error!r}") from None
