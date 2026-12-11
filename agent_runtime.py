"""Small, dependency-injected boundary for per-cycle agent runtime setup."""

from dataclasses import dataclass
from typing import Any, Callable, Mapping


@dataclass
class AgentRuntimeContext:
    near_miss_tracker: Any
    signal_manager: Any
    timeframe_weights: Any
    feature_weights: Any
    adaptive_threshold: Any
    performance_stats: Any
    circuit_breaker: Any


def initialize_agent_runtime(
    *,
    state_paths: Mapping[str, str],
    model_factories: Mapping[str, Callable[[str], Any]],
    near_miss_tracker_factory: Callable[[], Any],
    signal_manager_factory: Callable[[], Any],
    should_update_weights: Callable[[], bool],
    evaluate_near_misses: Callable[[Any, Any], Any],
) -> AgentRuntimeContext:
    """Create one cycle's stateful collaborators and run position maintenance.

    The caller selects production or shadow paths and injects its existing
    factories/callbacks. This keeps this module independent of agent globals
    while preserving the original initialization and evaluation order.
    """
    near_miss_tracker = near_miss_tracker_factory()
    if near_miss_tracker.dirty:
        near_miss_tracker.save()

    signal_manager = signal_manager_factory()
    timeframe_weights = model_factories["timeframe_weights"](
        state_paths["timeframe_weights"]
    )
    feature_weights = model_factories["feature_weights"](
        state_paths["feature_weights"]
    )
    adaptive_threshold = model_factories["adaptive_threshold"](
        state_paths["adaptive_threshold"]
    )
    performance_stats = model_factories["performance_stats"](
        state_paths["performance_stats"]
    )
    circuit_breaker = model_factories["circuit_breaker"](
        state_paths["circuit_breaker"]
    )

    signal_manager.evaluate_open_signals(
        timeframe_weights,
        feature_weights,
        adaptive_threshold,
        performance_stats,
        circuit_breaker,
    )
    if should_update_weights():
        evaluate_near_misses(feature_weights, near_miss_tracker)

    return AgentRuntimeContext(
        near_miss_tracker=near_miss_tracker,
        signal_manager=signal_manager,
        timeframe_weights=timeframe_weights,
        feature_weights=feature_weights,
        adaptive_threshold=adaptive_threshold,
        performance_stats=performance_stats,
        circuit_breaker=circuit_breaker,
    )
