import asyncio

import pytest

from orderflow.common.config import SettingError
from orderflow.database.connection import DEFAULT_DATABASE_URL, DatabaseSettings, database


def test_the_default_is_the_local_database():
    assert DatabaseSettings.from_env({}).url == DEFAULT_DATABASE_URL


def test_an_unusable_url_is_named_without_showing_the_password():
    with pytest.raises(SettingError, match="DATABASE_URL") as caught:
        DatabaseSettings.from_env({"DATABASE_URL": "mysql://user:hunter2@host/db"})
    assert "hunter2" not in str(caught.value)


def test_the_password_is_not_in_the_repr():
    assert "orderflow:orderflow" not in repr(DatabaseSettings.from_env({}))


async def test_a_wrong_option_is_an_error_and_not_a_database_to_wait_for():
    settings = DatabaseSettings("postgresql://user:hunter2@127.0.0.1:1/db?sslmode=bogus")

    with pytest.raises(SettingError, match="DATABASE_URL has an option"):
        async with asyncio.timeout(5), database(settings):
            pass
