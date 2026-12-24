import pytest

from orderflow.common.config import SettingError
from orderflow.strategy.config import StrategySettings

PASSWORD = {"NATS_SVC_PASSWORD": "pw"}


def test_defaults_need_only_the_nats_password():
    settings = StrategySettings.from_env(PASSWORD)

    assert settings.amounts == {
        "BTC-PERPETUAL": 100,
        "ETH-PERPETUAL": 100,
        "SOL_USDC-PERPETUAL": 1,
    }
    assert settings.max_age_ms == 50
    assert settings.cooldown_s == 600


def test_every_value_can_be_changed():
    settings = StrategySettings.from_env(
        {
            **PASSWORD,
            "STRATEGY_AMOUNTS": " A = 10 ,B=0.5",
            "STRATEGY_MAX_AGE_MS": "200",
            "STRATEGY_COOLDOWN_S": "1.5",
        }
    )

    assert settings.amounts == {"A": 10, "B": 0.5}
    assert settings.max_age_ms == 200
    assert settings.cooldown_s == 1.5


@pytest.mark.parametrize("value", ["A", "A=", "=5", "A=x", "A=0", "A=-1", "A=nan", "A=inf", "A=1,"])
def test_unusable_amounts_are_refused(value):
    with pytest.raises(SettingError, match="STRATEGY_AMOUNTS must look like BTC-PERPETUAL=100"):
        StrategySettings.from_env({**PASSWORD, "STRATEGY_AMOUNTS": value})


@pytest.mark.parametrize("name", ["STRATEGY_MAX_AGE_MS", "STRATEGY_COOLDOWN_S"])
@pytest.mark.parametrize("value", ["0", "-1", "soon", "nan", "inf"])
def test_unusable_numbers_are_refused(name, value):
    with pytest.raises(SettingError, match=f"{name} must be a number above 0"):
        StrategySettings.from_env({**PASSWORD, name: value})
