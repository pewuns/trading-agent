"""Explicit, isolated strategy assignment registry keyed by instrument."""

from __future__ import annotations

from types import MappingProxyType
from typing import Callable, Mapping

from strategies.interface import Strategy


class StrategyRegistry:
    """Resolve one independently-instantiated strategy per instrument.

    Assignments are static configuration. This registry deliberately contains
    no automatic selector, promotion logic, persistence, or cross-instrument
    optimization. A research/promotion workflow may produce a revised registry
    after explicit validation and approval.
    """

    def __init__(
        self,
        *,
        strategy_factories: Mapping[str, Callable[[], Strategy]],
        assignments: Mapping[str, str],
    ):
        self._factories = dict(strategy_factories)
        self._assignments = dict(assignments)
        self._instances: dict[tuple[str, str], Strategy] = {}
        if not self._factories:
            raise ValueError("at least one strategy factory is required")
        for instrument, strategy_id in self._assignments.items():
            if not instrument or strategy_id not in self._factories:
                raise ValueError(
                    f"unknown strategy {strategy_id!r} assigned to {instrument!r}"
                )

    @property
    def assignments(self):
        """Read-only snapshot of instrument-to-strategy assignments."""
        return MappingProxyType(dict(self._assignments))

    def strategy_id_for(self, instrument: str) -> str:
        try:
            return self._assignments[instrument]
        except KeyError as error:
            raise KeyError(f"unknown instrument assignment: {instrument}") from error

    def resolve(self, instrument: str) -> Strategy:
        """Resolve the strategy currently assigned to an instrument."""
        return self.resolve_by_id(instrument, self.strategy_id_for(instrument))

    def resolve_by_id(self, instrument: str, strategy_id: str) -> Strategy:
        """Resolve a persisted strategy version independently of current assignment.

        Open positions must continue to use the strategy that created them even
        if a future, explicitly approved registry changes an instrument mapping.
        """
        if not instrument:
            raise ValueError("instrument is required")
        if strategy_id not in self._factories:
            raise KeyError(f"unknown strategy: {strategy_id}")
        key = (instrument, strategy_id)
        if key not in self._instances:
            strategy = self._factories[strategy_id]()
            if getattr(strategy, "strategy_id", None) != strategy_id:
                raise ValueError(
                    f"factory for {strategy_id!r} returned a mismatched strategy"
                )
            if not isinstance(strategy, Strategy):
                raise TypeError(f"factory for {strategy_id!r} did not return a Strategy")
            self._instances[key] = strategy
        return self._instances[key]

    def with_assignment(self, instrument: str, strategy_id: str) -> "StrategyRegistry":
        if instrument not in self._assignments:
            raise KeyError(f"unknown instrument assignment: {instrument}")
        if strategy_id not in self._factories:
            raise ValueError(f"unknown strategy: {strategy_id}")
        assignments = dict(self._assignments)
        assignments[instrument] = strategy_id
        return StrategyRegistry(
            strategy_factories=self._factories,
            assignments=assignments,
        )
