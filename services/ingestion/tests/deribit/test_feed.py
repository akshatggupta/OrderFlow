"""DeribitFeed against a local fake server."""

import asyncio
import logging
import time
from dataclasses import replace
from unittest.mock import AsyncMock

import pytest
from prometheus_client import REGISTRY
from websockets.exceptions import ConnectionClosedOK

from orderflow.ingestion.config import DeribitSettings
from orderflow.ingestion.deribit.feed import Backoff, DeribitFeed
from orderflow.ingestion.deribit.limits import Limits
from orderflow.ingestion.deribit.session import DeribitSession, RateLimited
from orderflow.ingestion.publisher import NatsPublisher

HEARTBEAT, AUTH, SUBSCRIBE, TEST = (
    "public/set_heartbeat",
    "public/auth",
    "public/subscribe",
    "public/test",
)
BATCHED_CHANNELS = [
    "quote.BTC-PERPETUAL",
    "trades.BTC-PERPETUAL.100ms",
    "ticker.BTC-PERPETUAL.100ms",
    "quote.ETH-PERPETUAL",
    "trades.ETH-PERPETUAL.100ms",
    "ticker.ETH-PERPETUAL.100ms",
]
RAW_CHANNELS = [
    channel.replace(".100ms", ".raw") if channel.startswith("trades.") else channel
    for channel in BATCHED_CHANNELS
]


def metric(name: str, **labels: str) -> float:
    return REGISTRY.get_sample_value(f"orderflow_ingestion_{name}_total", labels) or 0


# A normal session


async def test_session_without_credentials_makes_two_requests(harness):
    started_ns = time.time_ns()
    async with harness.running():
        await harness.until(lambda: harness.sink.tickers)

        assert harness.sink.states == ["batched"]
        assert harness.server.sessions == [
            [(HEARTBEAT, {"interval": 30}), (SUBSCRIBE, {"channels": BATCHED_CHANNELS})]
        ]
        assert harness.sink.quotes[0].bid_px == 57.602
        assert [trade.trade_seq for trade in harness.sink.trades] == [
            346277666,
            346277667,
            346277668,
        ]
        assert started_ns < harness.sink.quotes[0].meta.recv_ts_ns <= time.time_ns()


async def test_session_with_credentials_makes_three_requests(harness, credentials):
    async with harness.running(credentials):
        await harness.until(lambda: harness.sink.tickers)

        assert harness.sink.states == ["raw"]
        assert harness.server.methods == [[HEARTBEAT, AUTH, SUBSCRIBE]]
        assert harness.server.subscriptions() == [RAW_CHANNELS]
        assert harness.server.sessions[0][1][1] == {
            "grant_type": "client_credentials",
            "client_id": credentials.client_id,
            "client_secret": credentials.client_secret,
            "scope": "connection",
        }


async def test_each_test_request_is_answered_once(harness, frames):
    harness.server.frames = [*frames("test_request") * 2, *frames("ticker")[:1]]
    before = metric("exchange_requests", method=TEST)
    async with harness.running():
        await harness.until(lambda: harness.sink.tickers)
        await harness.until(lambda: harness.server.methods[0].count(TEST) == 2)

        assert harness.server.methods == [[HEARTBEAT, SUBSCRIBE, TEST, TEST]]
        assert metric("exchange_requests", method=TEST) == before + 2


# Falling back to batched trades


async def test_failed_login_falls_back_to_batched_trades(harness, credentials, refuse):
    harness.server.replies[AUTH] = lambda params: refuse(13009)
    async with harness.running(credentials):
        await harness.until(lambda: harness.sink.tickers)

        assert harness.sink.states == ["batched"]
        assert harness.server.methods == [[HEARTBEAT, AUTH, SUBSCRIBE]]
        assert harness.server.subscriptions() == [BATCHED_CHANNELS]


async def test_refused_raw_subscribe_falls_back_once(harness, credentials, refuse):
    harness.server.replies[SUBSCRIBE] = lambda params: (
        refuse(13778) if RAW_CHANNELS[1] in params["channels"] else {"result": params["channels"]}
    )
    async with harness.running(credentials):
        await harness.until(lambda: harness.sink.tickers)

        assert harness.sink.states == ["batched"]
        assert harness.server.methods == [[HEARTBEAT, AUTH, SUBSCRIBE, SUBSCRIBE]]
        assert harness.server.subscriptions() == [RAW_CHANNELS, BATCHED_CHANNELS]


async def test_raw_channels_left_out_of_the_result_are_replaced(harness, credentials):
    harness.server.replies[SUBSCRIBE] = lambda params: {
        "result": [channel for channel in params["channels"] if not channel.endswith(".raw")]
    }
    async with harness.running(credentials):
        await harness.until(lambda: harness.sink.states)

        assert harness.sink.states == ["batched"]
        assert harness.server.subscriptions() == [
            RAW_CHANNELS,
            ["trades.BTC-PERPETUAL.100ms", "trades.ETH-PERPETUAL.100ms"],
        ]


async def test_one_symbol_without_raw_trades_counts_as_batched(harness, credentials):
    harness.server.replies[SUBSCRIBE] = lambda params: {
        "result": [channel for channel in params["channels"] if channel != RAW_CHANNELS[1]]
    }
    async with harness.running(credentials):
        await harness.until(lambda: harness.sink.states)

        assert harness.sink.states == ["batched"]
        assert harness.server.subscriptions() == [RAW_CHANNELS, [BATCHED_CHANNELS[1]]]


@pytest.mark.parametrize("reply", [{"result": []}, {"error": {"code": 11050, "message": ""}}])
async def test_session_with_no_channels_ends(harness, caplog, reply):
    harness.server.replies[SUBSCRIBE] = lambda params: reply
    async with harness.running():
        await harness.until(lambda: len(harness.server.sessions) >= 2)

    assert "raw" not in harness.sink.states
    assert "batched" not in harness.sink.states
    assert harness.server.methods[0] == [HEARTBEAT, SUBSCRIBE]
    assert "Deribit session ended" in caplog.text


async def test_missing_channel_is_logged_and_the_rest_keep_working(harness, caplog):
    harness.server.replies[SUBSCRIBE] = lambda params: {"result": params["channels"][:-1]}
    async with harness.running():
        await harness.until(lambda: harness.sink.tickers)

    assert "did not accept these channels: ticker.ETH-PERPETUAL.100ms" in caplog.text


# Bad messages and sink errors


async def test_malformed_frames_are_counted_and_skipped(harness, frames):
    bad_number = (
        b'{"method":"subscription","params":{"channel":"quote.X","data":{"timestamp":"x"}}}'
    )
    too_big = frames("quote")[0].replace(b"1797929869631", b"9" * 19)  # does not fit an int64
    harness.server.frames = [b"{not json", bad_number, too_big, *frames("ticker")[:1]]
    before = metric("decode_errors")
    async with harness.running():
        await harness.until(lambda: harness.sink.tickers)

        assert metric("decode_errors") == before + 3
        assert harness.sink.quotes == []
        assert len(harness.server.sessions) == 1


@pytest.mark.parametrize("name", [b"", b"BTC.PERP", b"BTC PERP", b">", b"BTC\\n"])
async def test_a_name_that_cannot_be_a_subject_does_not_stop_the_feed(harness, frames, name):
    """Uses the real publisher, because building the subject is what fails."""
    bad_name = frames("quote")[0].replace(b'"SOL_USDC-PERPETUAL"', b'"' + name + b'"')
    harness.server.frames = [bad_name, *frames("ticker")[:1]]
    harness.sink = NatsPublisher(nc := AsyncMock(is_connected=True, pending_data_size=0), "deribit")
    before = metric("decode_errors")
    async with harness.running() as feed:
        await harness.until(lambda: nc.publish.called or feed.done())

        assert not feed.done()
        assert metric("decode_errors") == before + 1
        assert nc.publish.call_args.args[0].startswith("marketdata.ticker.")


@pytest.mark.parametrize("problem", [ValueError("sink"), OSError("sink"), TimeoutError("sink")])
async def test_sink_error_stops_the_feed(harness, monkeypatch, problem):
    async def fail(quote):
        raise problem

    monkeypatch.setattr(harness.sink, "on_quote", fail)
    before = metric("decode_errors")
    async with harness.running() as task:
        await harness.until(task.done)

        assert task.exception() is problem
        assert metric("decode_errors") == before
        assert harness.sink.states == ["batched", "disconnected"]


async def test_trade_seq_jump_is_counted(harness, frames):
    first, *_ = frames("trades")
    harness.server.frames = [first, first, *frames("ticker")[:1]]  # the repeat goes back by two
    before = metric("trade_seq_jumps", symbol="BTC-PERPETUAL")
    async with harness.running():
        await harness.until(lambda: harness.sink.tickers)

        assert len(harness.sink.trades) == 6
        assert metric("trade_seq_jumps", symbol="BTC-PERPETUAL") == before + 1


# Reconnecting


async def test_reconnects_and_subscribes_again_after_a_drop(harness):
    harness.server.drops = 1
    before = metric("reconnects")
    async with harness.running():
        await harness.until(lambda: len(harness.sink.tickers) >= 2)

        assert harness.sink.states == ["batched", "disconnected", "batched"]
        assert harness.server.methods == [[HEARTBEAT, SUBSCRIBE]] * 2
        assert metric("reconnects") == before + 1


async def test_silence_ends_the_session(harness, fast, caplog):
    async with harness.running(limits=replace(fast, silence_s=0.1)):
        await harness.until(lambda: len(harness.sink.tickers) >= 2)

    assert harness.sink.states[:3] == ["batched", "disconnected", "batched"]
    assert "nothing received for 0.1 s" in caplog.text


async def test_waits_grow_while_the_connection_keeps_dropping(harness, fast):
    harness.server.drops = 100
    limits = replace(fast, first_wait_s=0.05, longest_wait_s=1)
    async with harness.running(limits=limits):
        await harness.until(lambda: len(harness.server.handshakes) >= 5)

    assert len(harness.sink.tickers) >= 4  # every session delivered data, and it still slowed down
    for gap, wait in zip(harness.server.gaps, [0.05, 0.1, 0.2, 0.4], strict=False):
        assert gap >= wait


async def test_waits_start_over_after_a_healthy_session(harness, fast):
    harness.server.drops = 100
    limits = replace(fast, first_wait_s=0.1, longest_wait_s=60, healthy_after_s=0)
    async with harness.running(limits=limits):
        # Without the reset, eight waits would add up to 25 seconds.
        await harness.until(lambda: len(harness.server.handshakes) >= 9)


async def test_a_redirect_to_a_web_page_is_retried(harness, monkeypatch):
    def redirect(connection, request):
        harness.server.handshakes.append(0)
        response = connection.respond(302, "")
        response.headers["Location"] = "https://127.0.0.1/maintenance"
        return response

    monkeypatch.setattr(harness.server, "_handshake", redirect)
    async with harness.running() as feed:
        await harness.until(lambda: len(harness.server.handshakes) >= 2)

        assert not feed.done()


async def test_connection_options_suit_low_latency(harness, monkeypatch):
    calls = []

    async def connect(url, **options):
        calls.append(options)
        raise OSError("not needed")

    monkeypatch.setattr("orderflow.ingestion.deribit.feed.connect", connect)
    async with harness.running():
        await harness.until(lambda: calls)

    assert calls[0]["compression"] is None
    assert calls[0]["ping_interval"] is None  # Deribit ignores WebSocket pings
    assert calls[0]["close_timeout"] == 0.2
    assert calls[0]["max_size"] >= 4 * 1024 * 1024


async def test_failed_handshake_is_retried(harness):
    harness.server.reject_with = 503
    async with harness.running():
        await harness.until(lambda: len(harness.server.handshakes) >= 2)
        harness.server.reject_with = None
        await harness.until(lambda: harness.sink.tickers)


async def test_http_429_waits_longer(harness, fast):
    harness.server.reject_with = 429
    async with harness.running(limits=replace(fast, rate_limited_wait_s=0.4)):
        await harness.until(lambda: len(harness.server.handshakes) >= 2)

    assert harness.server.gaps[0] >= 0.4


@pytest.mark.parametrize("method", [HEARTBEAT, AUTH, SUBSCRIBE])
async def test_error_10028_ends_the_session_and_waits_longer(
    harness, fast, credentials, refuse, method
):
    harness.server.replies[method] = lambda params: refuse(10028)
    async with harness.running(credentials, replace(fast, rate_limited_wait_s=0.4)):
        await harness.until(lambda: len(harness.server.handshakes) >= 2)

    assert harness.server.gaps[0] >= 0.4
    assert harness.server.methods[0].count(method) == 1


async def test_error_10028_is_seen_when_the_server_closes_at_once(credentials, fast):
    """The server has closed, so our next send fails while its reason is still unread."""
    ws = AsyncMock()
    ws.recv.side_effect = [
        b'{"id":2,"result":{"expires_in":900}}',
        b'{"id":null,"error":{"code":10028,"message":"too_many_requests"}}',
    ]
    ws.send.side_effect = [None, None, ConnectionClosedOK(None, None)]

    with pytest.raises(RateLimited):
        await DeribitSession(ws, ["BTC-PERPETUAL"], credentials, AsyncMock(), fast).run()


async def test_invalid_credentials_are_never_sent_again(harness, credentials, refuse, caplog):
    harness.server.replies[AUTH] = lambda params: refuse(13004)
    harness.server.drops = 100
    async with harness.running(credentials):
        await harness.until(lambda: len(harness.sink.tickers) >= 3)

    assert harness.server.methods[:3] == [
        [HEARTBEAT, AUTH, SUBSCRIBE],
        [HEARTBEAT, SUBSCRIBE],
        [HEARTBEAT, SUBSCRIBE],
    ]
    assert caplog.text.count("login failed: error 13004") == 1


async def test_other_login_errors_are_tried_again_next_session(harness, credentials, refuse):
    harness.server.replies[AUTH] = lambda params: refuse(11094)
    harness.server.drops = 100
    async with harness.running(credentials):
        await harness.until(lambda: len(harness.sink.tickers) >= 2)

    assert harness.server.methods[:2] == [[HEARTBEAT, AUTH, SUBSCRIBE]] * 2


def test_default_limits_respect_deribit():
    limits = Limits()
    assert 30 <= limits.heartbeat_s <= 60
    assert limits.healthy_after_s >= 60
    assert limits.rate_limited_wait_s >= 60
    assert limits.silence_s <= 15  # a dead feed must be noticed quickly

    backoff = Backoff(limits)
    for expected in (0.5, 1, 2, 4, 7, 7):
        assert expected <= backoff.next_wait() <= expected * 1.5
    assert backoff.next_wait(at_least_s=60) >= 60


# Shutdown and secrets


async def test_cancelling_marks_the_feed_disconnected(harness):
    async with harness.running() as task:
        await harness.until(lambda: harness.sink.tickers)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

        assert harness.sink.states == ["batched", "disconnected"]


@pytest.mark.parametrize("login_works", [True, False])
async def test_secrets_never_reach_the_log(harness, credentials, refuse, caplog, login_works):
    if not login_works:
        harness.server.replies[AUTH] = lambda params: refuse(13004)
    with caplog.at_level(logging.DEBUG):
        async with harness.running(credentials):
            await harness.until(lambda: harness.sink.tickers)

    assert "Subscribed to 6 channels" in caplog.text
    assert credentials.client_secret not in caplog.text
    assert "TEXT" not in caplog.text  # how websockets logs a frame, often cut short
    assert "access_token" not in caplog.text


@pytest.mark.parametrize(("host", "expected"), [("test", True), ("www", False)])
def test_the_test_exchange_is_known_by_its_address(host, expected):
    settings = DeribitSettings(f"wss://{host}.deribit.com/ws/api/v2", ("BTC-PERPETUAL",), None)

    assert DeribitFeed(settings).test_exchange is expected
