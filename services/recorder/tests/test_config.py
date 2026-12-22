import pytest

from orderflow.common.config import SettingError
from orderflow.recorder.config import RecorderSettings


def test_defaults_need_only_the_nats_password():
    settings = RecorderSettings.from_env({"NATS_SVC_PASSWORD": "pw"})

    assert settings.metrics.port == 9100
    assert settings.database.url.startswith("postgresql://")


def test_a_wrong_database_url_stops_the_service():
    with pytest.raises(SettingError, match="DATABASE_URL"):
        RecorderSettings.from_env({"NATS_SVC_PASSWORD": "pw", "DATABASE_URL": "mysql://x"})
