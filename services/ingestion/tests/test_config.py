import pytest

from orderflow.common.config import SettingError
from orderflow.ingestion.config import (
    DEFAULT_WS_URL,
    Credentials,
    DeribitSettings,
    IngestionSettings,
)


def test_defaults_need_only_the_nats_password():
    settings = IngestionSettings.from_env({"NATS_SVC_PASSWORD": "pw"})

    assert settings.metrics.port == 9100
    assert settings.deribit.url == DEFAULT_WS_URL
    assert settings.deribit.symbols == ("BTC-PERPETUAL", "ETH-PERPETUAL", "SOL_USDC-PERPETUAL")
    assert settings.deribit.credentials is None


def test_the_nats_password_is_required():
    with pytest.raises(SettingError, match="NATS_SVC_PASSWORD"):
        IngestionSettings.from_env({})


def test_symbols_are_split_and_trimmed():
    assert DeribitSettings.from_env({"SYMBOLS": " A , B,,"}).symbols == ("A", "B")


@pytest.mark.parametrize(
    ("env", "credentials"),
    [
        ({"DERIBIT_CLIENT_ID": "id", "DERIBIT_CLIENT_SECRET": "s"}, Credentials("id", "s")),
        ({"DERIBIT_CLIENT_ID": "", "DERIBIT_CLIENT_SECRET": " "}, None),
    ],
)
def test_credentials_are_optional(env, credentials):
    assert DeribitSettings.from_env(env).credentials == credentials


@pytest.mark.parametrize(
    ("env", "problem"),
    [
        ({"DERIBIT_CLIENT_ID": "id"}, "DERIBIT_CLIENT_SECRET is required"),
        ({"DERIBIT_CLIENT_SECRET": "s"}, "DERIBIT_CLIENT_ID is required"),
        ({"SYMBOLS": " , "}, "SYMBOLS must name at least one instrument"),
        (
            {"DERIBIT_WS_URL": "https://www.deribit.com"},
            "DERIBIT_WS_URL must be a URL such as wss:",
        ),
    ],
)
def test_a_mistake_stops_the_service_before_it_calls_deribit(env, problem):
    with pytest.raises(SettingError, match=problem):
        DeribitSettings.from_env(env)


def test_secrets_are_not_in_the_repr():
    env = {
        "NATS_SVC_PASSWORD": "hunter2",
        "DERIBIT_CLIENT_ID": "id",
        "DERIBIT_CLIENT_SECRET": "hunter3",
    }
    text = repr(IngestionSettings.from_env(env))

    assert "hunter2" not in text
    assert "hunter3" not in text
