"""The strategies. They have no clock, network or database, so the same messages always give
the same signals, live or in a replay."""

from typing import Protocol

from orderflow.v1 import orderflow_pb2 as pb

_NS_PER_S = 1_000_000_000

# Share of the size at the best prices that one side needs over the other, from 0 to 1.
_MIN_IMBALANCE = 0.6
# Length of the moving average, and the trades it needs before it is used.
_AVERAGE_TRADES = 50


class Strategy(Protocol):
    """Watches one symbol. It fills in `side`, `amount` and `ref_price` of a signal, and the
    runner fills in the rest."""

    name: str

    def on_quote(self, quote: pb.Quote) -> pb.Signal | None: ...

    def on_trade(self, trade: pb.Trade) -> pb.Signal | None: ...

    def reset(self) -> None:
        """Forget the market data seen so far, because some of it was missed."""


class ImbalanceStrategy(Strategy):
    """Follows the heavier side of the book when the price is already moving that way.

    Buys when most of the size is on the bid and the price is above the moving average of
    recent trades, and sells in the opposite case. It proves that the pipeline works and is not
    expected to make money.
    """

    name = "imbalance"

    def __init__(self, amount: float, cooldown_s: float) -> None:
        self._amount = amount
        self._cooldown_ns = int(cooldown_s * _NS_PER_S)
        # Kept by reset(), so that a feed that breaks often cannot cause extra signals.
        self._quiet_until_ns = 0
        self.reset()

    def reset(self) -> None:
        self._average = 0.0
        self._trades = 0

    def on_trade(self, trade: pb.Trade) -> pb.Signal | None:
        """Update an exponential average, which starts as the plain mean of the first trades."""
        self._trades += 1
        weight = max(1 / self._trades, 2 / (_AVERAGE_TRADES + 1))
        self._average += (trade.price - self._average) * weight
        return None

    def on_quote(self, quote: pb.Quote) -> pb.Signal | None:
        now_ns = quote.meta.recv_ts_ns
        if self._trades < _AVERAGE_TRADES or now_ns < self._quiet_until_ns:
            return None
        bid, ask = quote.bid_px, quote.ask_px
        size = quote.bid_sz + quote.ask_sz
        if not (0 < bid <= ask and size > 0):  # an empty or crossed book
            return None

        imbalance = (quote.bid_sz - quote.ask_sz) / size
        mid = (bid + ask) / 2
        # The reference is the price a market order would get.
        if imbalance >= _MIN_IMBALANCE and mid > self._average:
            side, ref_price = pb.SIDE_BUY, ask
        elif imbalance <= -_MIN_IMBALANCE and mid < self._average:
            side, ref_price = pb.SIDE_SELL, bid
        else:
            return None
        self._quiet_until_ns = now_ns + self._cooldown_ns
        return pb.Signal(side=side, amount=self._amount, ref_price=ref_price)
