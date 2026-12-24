"""Answers requests for stored candles and recent activity, so the browser needs no database."""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

import asyncpg
from google.protobuf.message import DecodeError
from nats.aio.client import Client
from prometheus_client import Counter, Histogram

from orderflow.common import subjects
from orderflow.common.metrics import start_metrics
from orderflow.common.natsio import nats_connection
from orderflow.database.connection import UNAVAILABLE, database, stop_if_cancelled
from orderflow.history import queries
from orderflow.history.config import HistorySettings
from orderflow.v1 import orderflow_pb2 as pb

_QUEUE = "history"  # with several copies of this service, one of them answers
# Below the 2 seconds after which the dashboard stops waiting.
_TIME_LIMIT_S = 1.5

_REQUESTS = Counter(
    "orderflow_history_requests_total",
    "Requests by result: ok, refused (bad request) or failed",
    ["subject", "result"],
)
_SECONDS = Histogram(
    "orderflow_history_request_seconds",
    "Time from receiving a request to its reply",
    ["subject"],
    buckets=(0.001, 0.0025, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2),
)

log = logging.getLogger(__name__)

Reply = pb.HistoryReply | pb.ActivityReply


@dataclass(frozen=True, slots=True)
class Endpoint:
    subject: str
    reply: type[Reply]
    answer: Callable[[asyncpg.Pool, bytes], Awaitable[Reply]]


async def run(settings: HistorySettings) -> None:
    """Answer requests until cancelled."""
    start_metrics(settings.metrics)
    async with (
        nats_connection(settings.nats, "history") as nc,
        database(settings.database) as pool,
        asyncio.TaskGroup() as tasks,
    ):
        for endpoint in ENDPOINTS:
            tasks.create_task(_serve(nc, pool, endpoint))


async def main() -> None:
    """Entry point for `orderflow run history`."""
    await run(HistorySettings.from_env())


async def _serve(nc: Client, pool: asyncpg.Pool, endpoint: Endpoint) -> None:
    subscription = await nc.subscribe(endpoint.subject, queue=_QUEUE)
    async for msg in subscription.messages:
        if not msg.reply:
            _REQUESTS.labels(endpoint.subject, "refused").inc()
            continue
        with _SECONDS.labels(endpoint.subject).time():
            reply = (await _reply(pool, endpoint, msg.data)).SerializeToString()
            if len(reply) > nc.max_payload:
                log.error("The answer to %s is too large: %d bytes", endpoint.subject, len(reply))
                error = "the answer is too large, ask for less"
                reply = endpoint.reply(error=error).SerializeToString()
            # Not msg.respond: it would also send back the headers of the request.
            await nc.publish(msg.reply, reply)


async def _reply(pool: asyncpg.Pool, endpoint: Endpoint, request: bytes) -> Reply:
    """Always returns a reply, because the browser would otherwise wait for nothing."""
    try:
        async with asyncio.timeout(_TIME_LIMIT_S):
            reply = await endpoint.answer(pool, request)
    except queries.BadRequest as error:
        result, reply = "refused", endpoint.reply(error=str(error))
    except DecodeError:
        result, reply = "refused", endpoint.reply(error="the request is not readable")
    except UNAVAILABLE as error:
        stop_if_cancelled()
        log.warning("Cannot answer %s: %r", endpoint.subject, error)
        result, reply = "failed", endpoint.reply(error="history is unavailable, try again")
    except Exception:
        log.exception("Cannot answer %s", endpoint.subject)
        result, reply = "failed", endpoint.reply(error="history failed to answer")
    else:
        result = "ok"
    _REQUESTS.labels(endpoint.subject, result).inc()
    return reply


async def _candles(pool: asyncpg.Pool, data: bytes) -> pb.HistoryReply:
    request = pb.HistoryRequest.FromString(data)
    arguments = queries.candle_arguments(request)
    # The time limit here also covers giving the connection back.
    async with pool.acquire(timeout=_TIME_LIMIT_S) as connection:
        rows = await connection.fetch(queries.CANDLES_SQL, *arguments)
    return queries.candles_reply(request, rows)


async def _activity(pool: asyncpg.Pool, data: bytes) -> pb.ActivityReply:
    limit = queries.activity_limit(pb.ActivityRequest.FromString(data))
    async with pool.acquire(timeout=_TIME_LIMIT_S) as connection:
        return queries.activity_reply(
            alerts=await connection.fetch(queries.ALERTS_SQL, limit),
            signals=await connection.fetch(queries.SIGNALS_SQL, limit),
            fills=await connection.fetch(queries.FILLS_SQL, limit),
            positions=await connection.fetch(queries.POSITIONS_SQL, limit),
        )


ENDPOINTS = (
    Endpoint(subjects.HISTORY_CANDLES, pb.HistoryReply, _candles),
    Endpoint(subjects.HISTORY_ACTIVITY, pb.ActivityReply, _activity),
)
