"""How often we may call Deribit, and how long we wait for it.

Deribit charges every request against a budget, closes the session when the budget runs out,
and can ban an IP address that keeps causing errors. So we send as little as possible and slow
down when something is wrong.
"""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Limits:
    # Deribit recommends 30 to 60 s. Each heartbeat costs us one request.
    heartbeat_s: int = 30

    # The channels deliver several messages a second, so this much silence means a dead feed.
    silence_s: float = 15

    # Waits between connections double from the first to the longest, plus up to 50% jitter.
    # Data must be back 15 s after an outage ends, so the longest wait with jitter stays below.
    first_wait_s: float = 0.5
    longest_wait_s: float = 7
    jitter: float = 0.5

    # The waits start over only after a session this long. Resetting sooner would let a
    # connection that keeps dropping reconnect twice a second.
    healthy_after_s: float = 60

    # Used after error 10028 or HTTP 429, to give the request budget time to refill.
    rate_limited_wait_s: float = 60

    # A dead connection never confirms the close, so do not wait long before reconnecting.
    close_s: float = 1
