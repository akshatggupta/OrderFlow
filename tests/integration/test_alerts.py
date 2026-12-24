"""The real alerts service and commands with a real NATS and database."""

import asyncio
import contextlib
import logging
import os
import random
import subprocess
import sys
import time
from collections.abc import AsyncIterator, Callable
from pathlib import Path

import asyncpg
import pytest
from nats.aio.client import Client
from nats.js import JetStreamContext
from prometheus_client import REGISTRY

from orderflow.alerts import service
from orderflow.alerts.config import AlertsSettings
from orderflow.alerts.sender import AlertSender
from orderflow.common import subjects
from orderflow.common.config import MetricsSettings
from orderflow.common.natsio import nats_connection
from orderflow.ingestion.publisher import NatsPublisher
from orderflow.v1 import orderflow_pb2 as pb

from .conftest import DatabaseServer, NatsServer

pytestmark = pytest.mark.integration

BTC = "BTC-PERPETUAL"
CHECKED = "orderflow_alerts_receive_to_check_seconds_count"
RULES = "orderflow_alerts_rules"


def _metric(name: str) -> float:
    return REGISTRY.get_sample_value(name) or 0


async def _until(condition: Callable[[], bool]) -> None:
    async with asyncio.timeout(20):
        while not condition():  # noqa: ASYNC110 - polls metrics and connection states
            await asyncio.sleep(0.01)


class RunningAlerts:
    """The service, and an ingestion publisher that sends it prices."""

    def __init__(self, nc: Client, settings: AlertsSettings) -> None:
        self._nc = nc
        self._publisher = NatsPublisher(nc, "deribit")
        self.task = asyncio.create_task(service.run(settings))

    async def watching(self, rules: int) -> None:
        await _until(lambda: _metric(RULES) == rules)

    async def price(self, price: float) -> None:
        meta = pb.Meta(exchange="deribit", symbol=BTC, recv_ts_ns=time.time_ns())
        await self._publisher.on_quote(pb.Quote(meta=meta, bid_px=price, ask_px=price))

    async def prices(self, *prices: float) -> None:
        """Send prices and wait until the service has checked them all."""
        checked = _metric(CHECKED)
        for price in prices:
            await self.price(price)
        await self._nc.flush()
        await _until(lambda: _metric(CHECKED) >= checked + len(prices))

    async def reload(self) -> None:
        await self._nc.publish(subjects.ALERTS_RELOAD)

    async def stop(self) -> None:
        self.task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await self.task


@pytest.fixture
async def running(
    nc: Client, db: asyncpg.Pool, nats_server: NatsServer, database_server: DatabaseServer
) -> AsyncIterator[RunningAlerts]:
    """Watching one rule: price above 100, without a cooldown."""
    await _add_rule(db, threshold=100)
    service._RULES.set(-1)
    alerts = RunningAlerts(
        nc,
        AlertsSettings(
            nats=nats_server.svc,
            database=database_server.settings,
            metrics=MetricsSettings(port=0),  # any free port
        ),
    )
    await alerts.watching(1)
    yield alerts
    await alerts.stop()


async def _add_rule(db: asyncpg.Pool, threshold: float) -> None:
    await db.execute(
        "INSERT INTO alert_rules (exchange, symbol, kind, threshold, cooldown_s) "
        "VALUES ('deribit', $1, 'price_above', $2, 0)",
        BTC,
        threshold,
    )


async def _stored(js: JetStreamContext) -> list[pb.AlertTriggered]:
    """Everything in the ALERTS stream."""
    state = (await js.stream_info("ALERTS")).state
    messages = [
        await js.get_msg("ALERTS", seq) for seq in range(state.first_seq, state.last_seq + 1)
    ]
    return [pb.AlertTriggered.FromString(msg.data) for msg in messages]


async def test_one_crossing_is_stored_once_however_much_the_price_jitters(
    running: RunningAlerts, js: JetStreamContext
) -> None:
    rng = random.Random(1)
    await running.prices(99, *(100 + rng.uniform(-0.09, 0.09) for _ in range(2000)), 101)
    await running.stop()

    [alert] = await _stored(js)
    assert (alert.rule_id, alert.kind, alert.threshold) == (1, "price_above", 100)
    assert 100 < alert.value < 100.1


async def test_a_second_crossing_is_a_second_alert(
    running: RunningAlerts, js: JetStreamContext
) -> None:
    await running.prices(99, 101, 99, 102)
    await running.stop()

    assert [alert.value for alert in await _stored(js)] == [101, 102]


async def test_an_alert_that_is_sent_twice_is_stored_once(nc: Client, js: JetStreamContext) -> None:
    sender = AlertSender(nc)
    alert = pb.AlertTriggered(alert_id="1:7:1", rule_id=1, kind="price_above")
    sender.send(alert)
    sender.send(alert)
    sender.finish()
    await sender.run()

    assert await _stored(js) == [alert]


async def test_stopping_right_after_a_crossing_loses_nothing(
    running: RunningAlerts, js: JetStreamContext
) -> None:
    await running.prices(*(price for _ in range(100) for price in (99, 101)))
    await running.stop()

    assert len(await _stored(js)) == 100


async def test_an_alert_fired_during_a_nats_restart_is_stored_once(
    nc: Client, js: JetStreamContext, nats_server: NatsServer
) -> None:
    alert = pb.AlertTriggered(alert_id="1:7:1", rule_id=1, kind="price_above")
    async with nats_connection(nats_server.svc, "test-sender") as connection:
        sender = AlertSender(connection)
        sending = asyncio.create_task(sender.run())
        restart = asyncio.create_task(asyncio.to_thread(nats_server.restart))
        await _until(lambda: not connection.is_connected)
        sender.send(alert)
        sender.finish()
        await asyncio.wait_for(sending, 30)
        await restart
    await _until(lambda: nc.is_connected)

    assert await _stored(js) == [alert]


async def test_alerts_continue_after_a_nats_restart(
    running: RunningAlerts, nc: Client, js: JetStreamContext, nats_server: NatsServer
) -> None:
    await running.prices(99)
    restart = asyncio.create_task(asyncio.to_thread(nats_server.restart))
    await _until(lambda: not nc.is_connected)
    checked = _metric(CHECKED)
    async with asyncio.timeout(20):
        while _metric(CHECKED) == checked:  # crosses while the service is not connected
            await running.price(105)
            await asyncio.sleep(0.01)
    await restart
    await running.prices(99, 106)
    await running.stop()

    # 105 is reported too: the price was below before the break, so it really crossed.
    assert [alert.value for alert in await _stored(js)] == [105, 106]


async def test_rules_survive_a_database_restart(
    running: RunningAlerts,
    db: asyncpg.Pool,
    js: JetStreamContext,
    database_server: DatabaseServer,
    caplog: pytest.LogCaptureFixture,
) -> None:
    await running.prices(99)
    await asyncio.to_thread(database_server.stop)
    with caplog.at_level(logging.WARNING, logger=service.__name__):
        await running.reload()
        await _until(lambda: "keeping the old ones" in caplog.text)
    await running.prices(101)

    await asyncio.to_thread(database_server.start)
    await _add_rule(db, threshold=200)
    await running.reload()
    await running.watching(2)
    await running.prices(199, 201)
    await running.stop()

    assert [(alert.rule_id, alert.value) for alert in await _stored(js)] == [(1, 101), (2, 201)]


async def test_the_commands_manage_a_running_service(
    running: RunningAlerts,
    js: JetStreamContext,
    nats_server: NatsServer,
    database_server: DatabaseServer,
) -> None:
    async def orderflow(*args: str, exit_code: int = 0) -> str:
        """Run the installed command, as a user would."""
        result = await asyncio.to_thread(
            subprocess.run,
            [Path(sys.executable).with_name("orderflow"), "alerts", *args],
            env={
                **os.environ,
                "NATS_URL": nats_server.svc.url,
                "NATS_SVC_PASSWORD": nats_server.svc.password,
                "DATABASE_URL": database_server.settings.url,
            },
            capture_output=True,
            text=True,
        )
        assert result.returncode == exit_code, result.stderr
        return result.stdout or result.stderr

    output = await orderflow("add", BTC, "price_below", "50", "--cooldown", "0")
    assert output == f"Added rule 2: {BTC} price_below 50\n"
    await running.watching(2)
    await running.prices(51, 49)

    assert await orderflow("disable", "2") == "Disabled rule 2\n"
    await running.watching(1)
    await running.prices(51, 49)

    assert (await orderflow("list")).splitlines() == [
        "ID  STATUS    EXCHANGE  SYMBOL         RULE             COOLDOWN",
        "1   enabled   deribit   BTC-PERPETUAL  price_above 100  0 s",
        "2   disabled  deribit   BTC-PERPETUAL  price_below 50   0 s",
    ]

    assert await orderflow("enable", "2") == "Enabled rule 2\n"
    await running.watching(2)
    assert await orderflow("remove", "2") == "Removed rule 2\n"
    await running.watching(1)
    output = await orderflow("remove", "2", exit_code=1)
    assert output == "Error: There is no rule 2. See them with: orderflow alerts list\n"

    output = await orderflow("add", "BTC\udcff", "price_above", "1", exit_code=1)  # not UTF-8
    assert output.startswith("Error: The database cannot hold this value: ")

    await running.stop()
    assert [alert.rule_id for alert in await _stored(js)] == [2]
