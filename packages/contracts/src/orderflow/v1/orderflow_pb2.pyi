from google.protobuf.internal import enum_type_wrapper as _enum_type_wrapper
from google.protobuf import descriptor as _descriptor
from google.protobuf import message as _message
from collections.abc import Mapping as _Mapping
from typing import ClassVar as _ClassVar, Optional as _Optional, Union as _Union

DESCRIPTOR: _descriptor.FileDescriptor

class Side(int, metaclass=_enum_type_wrapper.EnumTypeWrapper):
    __slots__ = ()
    SIDE_UNSPECIFIED: _ClassVar[Side]
    SIDE_BUY: _ClassVar[Side]
    SIDE_SELL: _ClassVar[Side]
SIDE_UNSPECIFIED: Side
SIDE_BUY: Side
SIDE_SELL: Side

class Meta(_message.Message):
    __slots__ = ("exchange", "symbol", "exchange_ts_ms", "recv_ts_ns", "pub_ts_ns", "run_id", "seq")
    EXCHANGE_FIELD_NUMBER: _ClassVar[int]
    SYMBOL_FIELD_NUMBER: _ClassVar[int]
    EXCHANGE_TS_MS_FIELD_NUMBER: _ClassVar[int]
    RECV_TS_NS_FIELD_NUMBER: _ClassVar[int]
    PUB_TS_NS_FIELD_NUMBER: _ClassVar[int]
    RUN_ID_FIELD_NUMBER: _ClassVar[int]
    SEQ_FIELD_NUMBER: _ClassVar[int]
    exchange: str
    symbol: str
    exchange_ts_ms: int
    recv_ts_ns: int
    pub_ts_ns: int
    run_id: int
    seq: int
    def __init__(self, exchange: _Optional[str] = ..., symbol: _Optional[str] = ..., exchange_ts_ms: _Optional[int] = ..., recv_ts_ns: _Optional[int] = ..., pub_ts_ns: _Optional[int] = ..., run_id: _Optional[int] = ..., seq: _Optional[int] = ...) -> None: ...

class Quote(_message.Message):
    __slots__ = ("meta", "bid_px", "bid_sz", "ask_px", "ask_sz")
    META_FIELD_NUMBER: _ClassVar[int]
    BID_PX_FIELD_NUMBER: _ClassVar[int]
    BID_SZ_FIELD_NUMBER: _ClassVar[int]
    ASK_PX_FIELD_NUMBER: _ClassVar[int]
    ASK_SZ_FIELD_NUMBER: _ClassVar[int]
    meta: Meta
    bid_px: float
    bid_sz: float
    ask_px: float
    ask_sz: float
    def __init__(self, meta: _Optional[_Union[Meta, _Mapping]] = ..., bid_px: _Optional[float] = ..., bid_sz: _Optional[float] = ..., ask_px: _Optional[float] = ..., ask_sz: _Optional[float] = ...) -> None: ...

class Trade(_message.Message):
    __slots__ = ("meta", "trade_id", "price", "amount", "side", "trade_seq", "match_ts_ns")
    META_FIELD_NUMBER: _ClassVar[int]
    TRADE_ID_FIELD_NUMBER: _ClassVar[int]
    PRICE_FIELD_NUMBER: _ClassVar[int]
    AMOUNT_FIELD_NUMBER: _ClassVar[int]
    SIDE_FIELD_NUMBER: _ClassVar[int]
    TRADE_SEQ_FIELD_NUMBER: _ClassVar[int]
    MATCH_TS_NS_FIELD_NUMBER: _ClassVar[int]
    meta: Meta
    trade_id: str
    price: float
    amount: float
    side: Side
    trade_seq: int
    match_ts_ns: int
    def __init__(self, meta: _Optional[_Union[Meta, _Mapping]] = ..., trade_id: _Optional[str] = ..., price: _Optional[float] = ..., amount: _Optional[float] = ..., side: _Optional[_Union[Side, str]] = ..., trade_seq: _Optional[int] = ..., match_ts_ns: _Optional[int] = ...) -> None: ...

class Ticker(_message.Message):
    __slots__ = ("meta", "mark_price", "index_price", "open_interest", "current_funding", "volume_24h", "volume_24h_usd")
    META_FIELD_NUMBER: _ClassVar[int]
    MARK_PRICE_FIELD_NUMBER: _ClassVar[int]
    INDEX_PRICE_FIELD_NUMBER: _ClassVar[int]
    OPEN_INTEREST_FIELD_NUMBER: _ClassVar[int]
    CURRENT_FUNDING_FIELD_NUMBER: _ClassVar[int]
    VOLUME_24H_FIELD_NUMBER: _ClassVar[int]
    VOLUME_24H_USD_FIELD_NUMBER: _ClassVar[int]
    meta: Meta
    mark_price: float
    index_price: float
    open_interest: float
    current_funding: float
    volume_24h: float
    volume_24h_usd: float
    def __init__(self, meta: _Optional[_Union[Meta, _Mapping]] = ..., mark_price: _Optional[float] = ..., index_price: _Optional[float] = ..., open_interest: _Optional[float] = ..., current_funding: _Optional[float] = ..., volume_24h: _Optional[float] = ..., volume_24h_usd: _Optional[float] = ...) -> None: ...

class FeedStatus(_message.Message):
    __slots__ = ("exchange", "connected", "last_msg_ns", "sent_ns", "run_id", "raw_trades")
    EXCHANGE_FIELD_NUMBER: _ClassVar[int]
    CONNECTED_FIELD_NUMBER: _ClassVar[int]
    LAST_MSG_NS_FIELD_NUMBER: _ClassVar[int]
    SENT_NS_FIELD_NUMBER: _ClassVar[int]
    RUN_ID_FIELD_NUMBER: _ClassVar[int]
    RAW_TRADES_FIELD_NUMBER: _ClassVar[int]
    exchange: str
    connected: bool
    last_msg_ns: int
    sent_ns: int
    run_id: int
    raw_trades: bool
    def __init__(self, exchange: _Optional[str] = ..., connected: _Optional[bool] = ..., last_msg_ns: _Optional[int] = ..., sent_ns: _Optional[int] = ..., run_id: _Optional[int] = ..., raw_trades: _Optional[bool] = ...) -> None: ...

class Candle(_message.Message):
    __slots__ = ("exchange", "symbol", "interval", "open_time_us", "open", "high", "low", "close", "volume", "trades", "closed")
    EXCHANGE_FIELD_NUMBER: _ClassVar[int]
    SYMBOL_FIELD_NUMBER: _ClassVar[int]
    INTERVAL_FIELD_NUMBER: _ClassVar[int]
    OPEN_TIME_US_FIELD_NUMBER: _ClassVar[int]
    OPEN_FIELD_NUMBER: _ClassVar[int]
    HIGH_FIELD_NUMBER: _ClassVar[int]
    LOW_FIELD_NUMBER: _ClassVar[int]
    CLOSE_FIELD_NUMBER: _ClassVar[int]
    VOLUME_FIELD_NUMBER: _ClassVar[int]
    TRADES_FIELD_NUMBER: _ClassVar[int]
    CLOSED_FIELD_NUMBER: _ClassVar[int]
    exchange: str
    symbol: str
    interval: str
    open_time_us: int
    open: float
    high: float
    low: float
    close: float
    volume: float
    trades: int
    closed: bool
    def __init__(self, exchange: _Optional[str] = ..., symbol: _Optional[str] = ..., interval: _Optional[str] = ..., open_time_us: _Optional[int] = ..., open: _Optional[float] = ..., high: _Optional[float] = ..., low: _Optional[float] = ..., close: _Optional[float] = ..., volume: _Optional[float] = ..., trades: _Optional[int] = ..., closed: _Optional[bool] = ...) -> None: ...

class AlertTriggered(_message.Message):
    __slots__ = ("alert_id", "rule_id", "exchange", "symbol", "value", "threshold", "triggered_ns")
    ALERT_ID_FIELD_NUMBER: _ClassVar[int]
    RULE_ID_FIELD_NUMBER: _ClassVar[int]
    EXCHANGE_FIELD_NUMBER: _ClassVar[int]
    SYMBOL_FIELD_NUMBER: _ClassVar[int]
    VALUE_FIELD_NUMBER: _ClassVar[int]
    THRESHOLD_FIELD_NUMBER: _ClassVar[int]
    TRIGGERED_NS_FIELD_NUMBER: _ClassVar[int]
    alert_id: str
    rule_id: int
    exchange: str
    symbol: str
    value: float
    threshold: float
    triggered_ns: int
    def __init__(self, alert_id: _Optional[str] = ..., rule_id: _Optional[int] = ..., exchange: _Optional[str] = ..., symbol: _Optional[str] = ..., value: _Optional[float] = ..., threshold: _Optional[float] = ..., triggered_ns: _Optional[int] = ...) -> None: ...

class Signal(_message.Message):
    __slots__ = ("signal_id", "strategy", "exchange", "symbol", "side", "amount", "ref_price", "source_recv_ns", "created_ns", "expires_ns")
    SIGNAL_ID_FIELD_NUMBER: _ClassVar[int]
    STRATEGY_FIELD_NUMBER: _ClassVar[int]
    EXCHANGE_FIELD_NUMBER: _ClassVar[int]
    SYMBOL_FIELD_NUMBER: _ClassVar[int]
    SIDE_FIELD_NUMBER: _ClassVar[int]
    AMOUNT_FIELD_NUMBER: _ClassVar[int]
    REF_PRICE_FIELD_NUMBER: _ClassVar[int]
    SOURCE_RECV_NS_FIELD_NUMBER: _ClassVar[int]
    CREATED_NS_FIELD_NUMBER: _ClassVar[int]
    EXPIRES_NS_FIELD_NUMBER: _ClassVar[int]
    signal_id: str
    strategy: str
    exchange: str
    symbol: str
    side: Side
    amount: float
    ref_price: float
    source_recv_ns: int
    created_ns: int
    expires_ns: int
    def __init__(self, signal_id: _Optional[str] = ..., strategy: _Optional[str] = ..., exchange: _Optional[str] = ..., symbol: _Optional[str] = ..., side: _Optional[_Union[Side, str]] = ..., amount: _Optional[float] = ..., ref_price: _Optional[float] = ..., source_recv_ns: _Optional[int] = ..., created_ns: _Optional[int] = ..., expires_ns: _Optional[int] = ...) -> None: ...
