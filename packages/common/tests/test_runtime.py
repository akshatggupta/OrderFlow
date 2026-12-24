import asyncio
import os
import signal

import pytest

from orderflow.common.runtime import run_service


@pytest.mark.parametrize("stop_signal", [signal.SIGINT, signal.SIGTERM])
def test_a_stop_signal_cancels_main_and_lets_it_clean_up(stop_signal):
    events = []

    async def main():
        try:
            os.kill(os.getpid(), stop_signal)
            await asyncio.sleep(5)
            events.append("not cancelled")
        finally:
            await asyncio.sleep(0)  # clean-up can still await
            events.append("cleaned up")

    run_service(main)

    assert events == ["cleaned up"]


def test_a_crash_is_raised():
    async def main():
        raise RuntimeError("boom")

    with pytest.raises(RuntimeError, match="boom"):
        run_service(main)


def test_a_crash_while_stopping_is_raised():
    async def main():
        try:
            os.kill(os.getpid(), signal.SIGTERM)
            await asyncio.sleep(5)
        finally:
            raise RuntimeError("clean-up failed")

    with pytest.raises(RuntimeError, match="clean-up failed"):
        run_service(main)


def test_a_cancellation_nobody_asked_for_is_not_a_clean_stop():
    async def main():
        raise asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        run_service(main)
