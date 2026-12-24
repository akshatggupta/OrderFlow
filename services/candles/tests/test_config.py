import pytest

from orderflow.candles.config import CandlesSettings
from orderflow.common.config import SettingError


def test_only_the_nats_password_is_needed():
    settings = CandlesSettings.from_env({"NATS_SVC_PASSWORD": "pw"})

    assert settings.metrics.port == 9100
    assert "pw" not in repr(settings)


def test_the_nats_password_is_required():
    with pytest.raises(SettingError, match="NATS_SVC_PASSWORD"):
        CandlesSettings.from_env({})
