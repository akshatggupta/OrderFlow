import pytest

from orderflow.common.config import (
    DEFAULT_NATS_URL,
    MetricsSettings,
    NatsSettings,
    SettingError,
)


def test_reads_values_and_defaults():
    settings = NatsSettings.from_env({"NATS_SVC_PASSWORD": " pw "})

    assert settings == NatsSettings(url=DEFAULT_NATS_URL, password="pw", user="svc")


@pytest.mark.parametrize("env", [{}, {"NATS_SVC_PASSWORD": "  "}])
def test_a_missing_or_blank_password_is_named_in_the_error(env):
    with pytest.raises(SettingError, match="NATS_SVC_PASSWORD is required"):
        NatsSettings.from_env(env)


def test_the_password_is_not_in_the_repr():
    assert "hunter2" not in repr(NatsSettings(url="nats://x", password="hunter2"))


def test_metrics_are_local_unless_told_otherwise():
    assert MetricsSettings.from_env({}) == MetricsSettings(host="127.0.0.1", port=9100)

    env = {"METRICS_HOST": "0.0.0.0", "METRICS_PORT": "9200"}
    assert MetricsSettings.from_env(env) == MetricsSettings(host="0.0.0.0", port=9200)


@pytest.mark.parametrize("port", ["abc", "-1", "70000"])
def test_an_unusable_port_is_named_in_the_error(port):
    with pytest.raises(SettingError, match=f"METRICS_PORT must be a port number, not '{port}'"):
        MetricsSettings.from_env({"METRICS_PORT": port})


@pytest.mark.parametrize("address", ["nats:4222", "nats://", "nats://svc:hunter2@x:99999"])
def test_an_unusable_url_is_named_without_showing_it(address):
    with pytest.raises(SettingError, match="NATS_URL must be a URL such as") as caught:
        NatsSettings.from_env({"NATS_URL": address, "NATS_SVC_PASSWORD": "pw"})
    assert "hunter2" not in str(caught.value)
