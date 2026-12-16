"""Shared, side-effect-free contract for strategy signal and position logic."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from math import isfinite
from typing import Any, Mapping, Protocol, runtime_checkable


class Direction(str, Enum):
    LONG = 'LONG'
    SHORT = 'SHORT'


class ExitAction(str, Enum):
    HOLD = 'HOLD'
    CLOSE = 'CLOSE'


def _require_utc_timestamp(value: datetime, field_name: str) -> None:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f'{field_name} must be a timezone-aware datetime')


def _finite_positive(value: float, field_name: str) -> None:
    if not isfinite(float(value)) or float(value) <= 0:
        raise ValueError(f'{field_name} must be finite and positive')


@dataclass(frozen=True)
class MarketSnapshot:
    """Point-in-time market input shared by all strategies."""

    instrument: str
    timestamp: datetime
    timeframe: str
    price: float
    indicators: Mapping[str, Any] = field(default_factory=dict)
    features: Mapping[str, float] = field(default_factory=dict)
    context: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self):
        if not self.instrument.strip():
            raise ValueError('instrument is required')
        _require_utc_timestamp(self.timestamp, 'timestamp')
        _finite_positive(self.price, 'price')
        if not self.timeframe.strip():
            raise ValueError('timeframe is required')


@dataclass(frozen=True)
class PositionPlan:
    """Risk/exit plan attached to a strategy signal."""

    stop_loss: float
    take_profit: float
    risk_fraction: float = 0.01
    max_holding_bars: int | None = None

    def __post_init__(self):
        _finite_positive(self.stop_loss, 'stop_loss')
        _finite_positive(self.take_profit, 'take_profit')
        if not isfinite(float(self.risk_fraction)) or not 0 < self.risk_fraction <= 1:
            raise ValueError('risk_fraction must be in (0, 1]')
        if self.max_holding_bars is not None and self.max_holding_bars < 1:
            raise ValueError('max_holding_bars must be positive when provided')


@dataclass(frozen=True)
class StrategySignal:
    instrument: str
    strategy_id: str
    timestamp: datetime
    direction: Direction
    confidence: float
    entry: float
    position_plan: PositionPlan
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self):
        if not self.instrument.strip() or not self.strategy_id.strip():
            raise ValueError('instrument and strategy_id are required')
        _require_utc_timestamp(self.timestamp, 'timestamp')
        _finite_positive(self.entry, 'entry')
        if not isfinite(float(self.confidence)) or not 0 <= self.confidence <= 1:
            raise ValueError('confidence must be in [0, 1]')
        if self.direction == Direction.LONG:
            if not self.position_plan.stop_loss < self.entry < self.position_plan.take_profit:
                raise ValueError('LONG requires stop_loss < entry < take_profit')
        elif self.direction == Direction.SHORT:
            if not self.position_plan.take_profit < self.entry < self.position_plan.stop_loss:
                raise ValueError('SHORT requires take_profit < entry < stop_loss')
        else:
            raise ValueError('direction must be LONG or SHORT')


@dataclass(frozen=True)
class PositionState:
    """Minimal position state supplied to a strategy for exit management."""

    instrument: str
    strategy_id: str
    direction: Direction
    entry: float
    stop_loss: float
    take_profit: float
    opened_at: datetime
    bars_held: int = 0
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self):
        _require_utc_timestamp(self.opened_at, 'opened_at')
        for name in ('entry', 'stop_loss', 'take_profit'):
            _finite_positive(getattr(self, name), name)
        if self.bars_held < 0:
            raise ValueError('bars_held cannot be negative')


@dataclass(frozen=True)
class ExitDecision:
    action: ExitAction
    reason: str
    reference_price: float | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self):
        if not self.reason.strip():
            raise ValueError('exit decision reason is required')
        if self.reference_price is not None:
            _finite_positive(self.reference_price, 'reference_price')


@dataclass(frozen=True)
class StrategyContext:
    """Immutable per-call policy/configuration; no global mutable strategy state."""

    parameters: Mapping[str, Any] = field(default_factory=dict)
    account_equity: float | None = None
    risk_fraction: float = 0.01

    def __post_init__(self):
        if self.account_equity is not None:
            _finite_positive(self.account_equity, 'account_equity')
        if not isfinite(float(self.risk_fraction)) or not 0 < self.risk_fraction <= 1:
            raise ValueError('risk_fraction must be in (0, 1]')


@dataclass(frozen=True)
class StrategyEvaluation:
    """Common, inspectable outcome of evaluating any strategy."""

    signal: StrategySignal | None
    diagnostics: Mapping[str, Any] = field(default_factory=dict)
    rejection_stage: str | None = None
    rejection_reason: str | None = None


@runtime_checkable
class Strategy(Protocol):
    """A strategy proposes signals and manages its own position exit policy.

    Implementations must be deterministic for the same snapshot/context and
    must not fetch data, persist state, send notifications, or place orders.
    """

    strategy_id: str

    def generate_signal(
        self, snapshot: MarketSnapshot, context: StrategyContext
    ) -> StrategySignal | None:
        ...

    def evaluate(
        self, snapshot: MarketSnapshot, context: StrategyContext
    ) -> StrategyEvaluation:
        ...

    def manage_position(
        self, position: PositionState, snapshot: MarketSnapshot, context: StrategyContext
    ) -> ExitDecision:
        ...
