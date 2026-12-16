"""Strategy-neutral construction of point-in-time market snapshots."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Callable, Mapping, Sequence

from strategies.interface import MarketSnapshot


def build_market_snapshot(
    *,
    instrument: str,
    timestamp: datetime,
    timeframe: str,
    price: float,
    indicators: dict,
    combined: Mapping[str, Any],
    regime: str,
    divergences: Sequence[Any],
    news_analysis,
    macro_analysis,
    chart_ai_analysis,
    feature_weights,
    entry_opens,
    entry_closes,
    feature_builder: Callable,
    support_resistance_classifier: Callable,
    entry_highs=(),
    entry_lows=(),
    timeframe_indicators: Mapping[str, Mapping[str, Any]] | None = None,
    regime_strength: float | None = None,
) -> MarketSnapshot:
    """Package acquired data and derived features; performs no I/O or mutation of strategy state."""
    indicators["active_sr_direction"] = support_resistance_classifier(indicators)
    features = feature_builder(
        indicators, combined, news_analysis, divergences,
        macro_analysis, chart_ai_analysis,
    )
    return MarketSnapshot(
        instrument=instrument,
        timestamp=timestamp,
        timeframe=timeframe,
        price=price,
        indicators=indicators,
        features=features,
        context={
            "combined": combined,
            "regime": regime,
            "divergences": divergences,
            "news_analysis": news_analysis,
            "macro_analysis": macro_analysis,
            "chart_ai_analysis": chart_ai_analysis,
            "features": features,
            "feature_weights": feature_weights,
            "support_resistance_direction": indicators["active_sr_direction"],
            "entry_opens": entry_opens,
            "entry_closes": entry_closes,
            "entry_highs": entry_highs,
            "entry_lows": entry_lows,
            "timeframes": {
                str(name): dict(values)
                for name, values in (timeframe_indicators or {}).items()
            },
            "regime_strength": regime_strength,
        },
    )
