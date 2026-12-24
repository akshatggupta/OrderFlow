import pytest

from orderflow.common.config import SettingError
from orderflow.notifier.config import TELEGRAM_URL, NotifierSettings, TelegramSettings

TOKEN = "123456:ABC-def_7"


def test_telegram_is_off_without_settings():
    env = {"NATS_SVC_PASSWORD": "pw", "TELEGRAM_BOT_TOKEN": "", "TELEGRAM_CHAT_ID": " "}

    assert NotifierSettings.from_env(env).telegram is None


def test_both_settings_turn_telegram_on():
    env = {"TELEGRAM_BOT_TOKEN": TOKEN, "TELEGRAM_CHAT_ID": "-100123"}

    assert TelegramSettings.from_env(env) == TelegramSettings(TOKEN, "-100123", TELEGRAM_URL)


@pytest.mark.parametrize(
    ("env", "missing"),
    [
        ({"TELEGRAM_BOT_TOKEN": TOKEN}, "TELEGRAM_CHAT_ID is required"),
        ({"TELEGRAM_CHAT_ID": "1"}, "TELEGRAM_BOT_TOKEN is required"),
    ],
)
def test_one_setting_alone_is_a_mistake(env, missing):
    with pytest.raises(SettingError, match=missing):
        TelegramSettings.from_env(env)


@pytest.mark.parametrize("token", ["secret", "1:a/../b", "1:a b", "1:a?b", "1:a\nb"])
def test_a_malformed_token_is_rejected_without_showing_it(token):
    with pytest.raises(SettingError) as error:
        TelegramSettings.from_env({"TELEGRAM_BOT_TOKEN": token, "TELEGRAM_CHAT_ID": "1"})

    assert token not in str(error.value)


def test_secrets_are_not_in_the_repr():
    env = {"NATS_SVC_PASSWORD": "hunter2", "TELEGRAM_BOT_TOKEN": TOKEN, "TELEGRAM_CHAT_ID": "1"}
    text = repr(NotifierSettings.from_env(env))

    assert TOKEN not in text
    assert "hunter2" not in text
