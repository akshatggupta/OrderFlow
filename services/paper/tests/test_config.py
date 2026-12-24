from decimal import Decimal as D

import pytest

from orderflow.common.config import SettingError
from orderflow.paper.config import PaperSettings
from orderflow.paper.risk import Limits

REQUIRED = {"NATS_SVC_PASSWORD": "pw"}


def test_defaults():
    settings = PaperSettings.from_env(REQUIRED)

    assert settings.api_url == "https://www.deribit.com/api/v2"
    assert settings.fill_delay_ms == 100
    assert settings.limits == Limits(max_position_usd=D(10_000), daily_loss_usd=D(500))


def test_values_from_the_environment():
    settings = PaperSettings.from_env(
        REQUIRED
        | {
            "DERIBIT_API_URL": "http://127.0.0.1:1234/api/v2/",
            "PAPER_FILL_DELAY_MS": "0",
            "PAPER_MAX_POSITION_USD": "2500.50",
            "PAPER_DAILY_LOSS_LIMIT_USD": "0.1",
        }
    )

    assert settings.api_url == "http://127.0.0.1:1234/api/v2"
    assert settings.fill_delay_ms == 0
    assert settings.limits == Limits(max_position_usd=D("2500.50"), daily_loss_usd=D("0.1"))


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("PAPER_FILL_DELAY_MS", "-1"),
        ("PAPER_FILL_DELAY_MS", "0.5"),
        ("PAPER_FILL_DELAY_MS", "10001"),
        ("PAPER_MAX_POSITION_USD", "0"),
        ("PAPER_MAX_POSITION_USD", "lots"),
        ("PAPER_DAILY_LOSS_LIMIT_USD", "-500"),
        ("PAPER_DAILY_LOSS_LIMIT_USD", "NaN"),
        ("PAPER_DAILY_LOSS_LIMIT_USD", "Infinity"),
        ("DERIBIT_API_URL", "ftp://example.com"),
    ],
)
def test_unusable_values_are_refused(name, value):
    with pytest.raises(SettingError, match=name):
        PaperSettings.from_env(REQUIRED | {name: value})
