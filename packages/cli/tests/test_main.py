import pytest
from click.testing import CliRunner

from orderflow.cli import main as cli
from orderflow.common import natsio
from orderflow.common.config import NatsSettings


@pytest.fixture
def invoke(monkeypatch):
    monkeypatch.setenv("NATS_SVC_PASSWORD", "pw")
    return lambda *args: CliRunner().invoke(cli.main, args)


class FakeNats:
    is_connected = True
    drained = False

    def jetstream(self):
        return self

    async def drain(self):
        self.drained = True


@pytest.fixture
def nc(monkeypatch):
    client = FakeNats()

    async def connect(settings, name):
        return client

    monkeypatch.setattr(natsio, "connect_nats", connect)
    return client


def test_help_lists_every_command(invoke):
    output = invoke("--help").output

    assert all(command in output for command in ("setup", "run", "probe", "migrate"))


def test_setup_creates_the_streams_and_disconnects(invoke, nc, monkeypatch):
    calls = []

    async def ensure(js):
        calls.append(js)

    monkeypatch.setattr(cli, "ensure_streams", ensure)

    result = invoke("setup")

    assert result.exit_code == 0
    assert "MARKETDATA" in result.output
    assert calls == [nc]
    assert nc.drained


def test_setup_fails_and_disconnects_when_nats_refuses(invoke, nc, monkeypatch):
    async def ensure(js):
        raise RuntimeError("no JetStream")

    monkeypatch.setattr(cli, "ensure_streams", ensure)

    result = invoke("setup")

    assert result.exit_code == 1
    assert "Streams ready" not in result.output
    assert nc.drained


def test_an_unknown_service_lists_the_available_ones(invoke):
    result = invoke("run", "nope")

    assert result.exit_code == 2
    assert "Unknown service 'nope'. Available: alerts, candles, " in result.output


@pytest.mark.parametrize("command", [("setup",), ("run", "ingestion"), ("probe",)])
def test_a_missing_setting_is_one_line_without_a_traceback(invoke, monkeypatch, command):
    monkeypatch.delenv("NATS_SVC_PASSWORD")

    result = invoke(*command)

    assert result.exit_code == 1
    assert isinstance(result.exception, SystemExit)
    assert result.output.splitlines() == [
        "Error: Environment variable NATS_SVC_PASSWORD is required. See .env.example."
    ]


def test_probe_passes_its_options_and_prints_the_report(invoke, monkeypatch):
    calls = []

    async def measure(*args):
        calls.append(args)
        return "p99 1.2 ms"

    monkeypatch.setattr(cli, "measure_latency", measure)

    result = invoke("probe", "--count", "5", "--timeout", "2")

    assert result.output == "p99 1.2 ms\n"
    [(settings, count, timeout)] = calls
    assert isinstance(settings, NatsSettings)
    assert (count, timeout) == (5, 2.0)
