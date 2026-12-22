import pytest
from orderflow.common.config import DEFAULT_NATS_URL, MissingSettingError, NatsSettings


def test_reads_values_and_defaults():
    settings = NatsSettings.from_env({"NATS_SVC_PASSWORD": " pw "})

    assert settings == NatsSettings(url=DEFAULT_NATS_URL, password="pw", user="svc")


@pytest.mark.parametrize("env", [{}, {"NATS_SVC_PASSWORD": "  "}])
def test_a_missing_or_blank_password_is_named_in_the_error(env):
    with pytest.raises(MissingSettingError, match="NATS_SVC_PASSWORD"):
        NatsSettings.from_env(env)


def test_the_password_is_not_in_the_repr():
    assert "hunter2" not in repr(NatsSettings(url="nats://x", password="hunter2"))
