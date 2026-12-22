"""Starts and stops a service process."""

import asyncio
import contextlib
import logging
import signal
from collections.abc import Awaitable, Callable

try:
    from uvloop import run as _run
except ImportError:  # uvloop does not support native Windows
    from asyncio import run as _run

log = logging.getLogger(__name__)


def run_service(main: Callable[[], Awaitable[None]]) -> None:
    """Run `main` until it ends, or until SIGINT or SIGTERM cancels it.

    A signal is a normal stop, so this returns. Any other failure is raised.
    """
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    _run(_run_until_stopped(main))


async def _run_until_stopped(main: Callable[[], Awaitable[None]]) -> None:
    task = asyncio.ensure_future(main())
    loop = asyncio.get_running_loop()
    for stop_signal in (signal.SIGINT, signal.SIGTERM):
        with contextlib.suppress(NotImplementedError):  # native Windows
            loop.add_signal_handler(stop_signal, task.cancel)
    try:
        await task
    except asyncio.CancelledError:
        if not task.cancelling():  # nobody asked it to stop, so this is a bug in `main`
            raise
        log.info("Stopped")
