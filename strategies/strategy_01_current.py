"""Extracted deterministic scoring core of the pre-existing live strategy.

This module deliberately has no market-data, network, persistence, or order
execution side effects. Keep scoring semantics aligned with agent.py until the
strategy interface migration is complete.
"""

from __future__ import annotations

from dataclasses import dataclass
from math import isfinite
from typing import Any, Mapping, Protocol, runtime_checkable

from strategies.interface import (
    Direction, ExitAction, ExitDecision, MarketSnapshot, PositionPlan,
    PositionState, StrategyContext, StrategyEvaluation, StrategySignal,
)
from signals.lifecycle import evaluate_bar


def classify_support_resistance_reaction(indicators, max_distance_atr=1.0):
    """Return LONG/SHORT only for a nearby, confirmed S/R reaction or retest."""
    if not isinstance(indicators, dict):
        return None
    behavior = indicators.get('price_behavior')
    support_distance = indicators.get('support_distance_atr')
    resistance_distance = indicators.get('resistance_distance_atr')
    if behavior in ('rejection_support', 'retest_support'):
        if (isinstance(support_distance, (int, float))
                and not isinstance(support_distance, bool)
                and isfinite(support_distance)
                and 0 <= support_distance <= max_distance_atr):
            return 'LONG'
    if behavior in ('rejection_resistance', 'retest_resistance'):
        if (isinstance(resistance_distance, (int, float))
                and not isinstance(resistance_distance, bool)
                and isfinite(resistance_distance)
                and 0 <= resistance_distance <= max_distance_atr):
            return 'SHORT'
    return None


def validate_pullback_entry(direction, price, sma20, atr, rsi, opens, closes,
                            max_extension_atr=1.5, long_rsi_max=70.0,
                            short_rsi_min=30.0):
    """Require proximity to SMA20 and a two-candle pullback/reversal trigger.

    Arrays must contain completed candles only.
    """
    try:
        price, sma20, atr, rsi = map(float, (price, sma20, atr, rsi))
        if not all(isfinite(value) for value in (price, sma20, atr, rsi, max_extension_atr)):
            return False
        if atr <= 0 or max_extension_atr <= 0 or abs(price - sma20) / atr > max_extension_atr:
            return False
        if len(opens) < 2 or len(closes) < 2:
            return False
        previous_open, latest_open = float(opens[-2]), float(opens[-1])
        previous_close, latest_close = float(closes[-2]), float(closes[-1])
        if not all(isfinite(value) for value in (previous_open, latest_open, previous_close, latest_close)):
            return False
    except (TypeError, ValueError, IndexError):
        return False

    if direction == 'LONG':
        return (rsi < long_rsi_max and previous_close < previous_open
                and latest_close > latest_open and latest_close > previous_close
                and latest_close == price)
    if direction == 'SHORT':
        return (rsi > short_rsi_min and previous_close > previous_open
                and latest_close < latest_open and latest_close < previous_close
                and latest_close == price)
    return False


def passes_spread_cost_filters(
    stop_distance, target_distance, spread_abs, *,
    min_stop_spread_multiple=4.0, min_tp_spread_multiple=3.0,
):
    """Apply the incumbent MTF stop/target distance checks against spread."""
    if spread_abs is None or spread_abs <= 0:
        return False
    return (
        stop_distance >= min_stop_spread_multiple * spread_abs
        and target_distance >= min_tp_spread_multiple * spread_abs
    )


def patterns_directional_bias(patterns):
    """Return bull/bear/None, counting pattern direction once per candle."""
    has_bull = any('bycz' in p.lower() or 'hossy' in p.lower() for p in patterns)
    has_bear = any('niedźwiedzi' in p.lower() or 'bessy' in p.lower() for p in patterns)
    if has_bull and not has_bear:
        return 'bull'
    if has_bear and not has_bull:
        return 'bear'
    return None


def calculate_current_strategy_scores(
    *, indicators: dict, combined: Mapping[str, Any], regime: str,
    divergences, news_analysis, macro_analysis, chart_ai_analysis,
    features: Mapping[str, float], feature_weights=None,
    support_resistance_direction=None, total_score_points=10.0,
    mtf_bullish_threshold=0.55, mtf_bearish_threshold=0.45,
    chart_ai_min_confidence=0.5, feature_weights_prediction=None,
):
    """Reproduce the legacy agent.py scoring/blending rules without I/O."""
    long_score = 0.0
    short_score = 0.0
    components = {
        name: {"long": 0.0, "short": 0.0}
        for name in (
            "sma20", "sma50", "rsi", "vwap", "support_resistance",
            "candlestick", "order_flow", "volume_profile", "mtf",
            "divergence", "news", "macro", "chart_ai",
        )
    }
    p = indicators['price']

    if indicators['sma20']:
        if p > indicators['sma20']:
            long_score += 1
            components['sma20']['long'] += 1
        else:
            short_score += 1
            components['sma20']['short'] += 1
    if indicators['sma50']:
        if p > indicators['sma50']:
            long_score += 1
            components['sma50']['long'] += 1
        else:
            short_score += 1
            components['sma50']['short'] += 1
    if indicators['rsi'] > 50:
        long_score += 1
        components['rsi']['long'] += 1
    else:
        short_score += 1
        components['rsi']['short'] += 1
    if indicators['vwap']:
        if p > indicators['vwap']:
            long_score += 1
            components['vwap']['long'] += 1
        else:
            short_score += 1
            components['vwap']['short'] += 1

    sr_weight = 1.0 if regime == 'RANGE' else 0.5
    indicators['active_sr_direction'] = support_resistance_direction
    if support_resistance_direction == 'LONG':
        long_score += sr_weight
        components['support_resistance']['long'] += sr_weight
    elif support_resistance_direction == 'SHORT':
        short_score += sr_weight
        components['support_resistance']['short'] += sr_weight

    bias = patterns_directional_bias(indicators['candlestick_patterns'])
    if bias == 'bull':
        long_score += 0.5
        components['candlestick']['long'] += 0.5
    elif bias == 'bear':
        short_score += 0.5
        components['candlestick']['short'] += 0.5

    if indicators['order_flow']:
        if indicators['order_flow']['delta_percent'] > 0:
            long_score += 0.5
            components['order_flow']['long'] += 0.5
        elif indicators['order_flow']['delta_percent'] < 0:
            short_score += 0.5
            components['order_flow']['short'] += 0.5

    if indicators['volume_profile']:
        poc = indicators['volume_profile']['poc']
        if p > poc:
            long_score += 0.5
            components['volume_profile']['long'] += 0.5
        else:
            short_score += 0.5
            components['volume_profile']['short'] += 0.5

    mtf_bonus = 1.5 if regime != 'RANGE' else 0.75
    if combined['trend_score'] > mtf_bullish_threshold:
        long_score += mtf_bonus
        components['mtf']['long'] += mtf_bonus
    elif combined['trend_score'] < mtf_bearish_threshold:
        short_score += mtf_bonus
        components['mtf']['short'] += mtf_bonus

    if divergences:
        before_long, before_short = long_score, short_score
        long_score = max(0, long_score - 0.5)
        short_score = max(0, short_score - 0.5)
        components['divergence']['long'] += long_score - before_long
        components['divergence']['short'] += short_score - before_short

    sentiment = news_analysis.get('sentiment', 0) if news_analysis else 0
    if news_analysis and news_analysis.get('impact') == 'high':
        components['news']['long'] += max(0, sentiment) * 2
        components['news']['short'] += max(0, -sentiment) * 2
        long_score += components['news']['long']
        short_score += components['news']['short']

    macro_sentiment = 0.0
    if macro_analysis and macro_analysis.get('impact') in ('high', 'medium'):
        macro_sentiment = macro_analysis.get('sentiment', 0.0)
        macro_weight = 1.0 if macro_analysis.get('impact') == 'high' else 0.5
        components['macro']['long'] += max(0, macro_sentiment) * macro_weight
        components['macro']['short'] += max(0, -macro_sentiment) * macro_weight
        long_score += components['macro']['long']
        short_score += components['macro']['short']

    chart_ai_sentiment = 0.0
    chart_ai_impact = 'low'
    if chart_ai_analysis and chart_ai_analysis.get('confidence', 0) >= chart_ai_min_confidence:
        conf = chart_ai_analysis.get('confidence', 0)
        pred = chart_ai_analysis.get('prediction_30min')
        chart_ai_sentiment = conf if pred == 'up' else (-conf if pred == 'down' else 0.0)
        chart_ai_weight = 1.5 if chart_ai_analysis.get('reversal_expected') else 1.0
        chart_ai_impact = 'high' if chart_ai_analysis.get('reversal_expected') else 'medium'
        components['chart_ai']['long'] += max(0, chart_ai_sentiment) * chart_ai_weight
        components['chart_ai']['short'] += max(0, -chart_ai_sentiment) * chart_ai_weight
        long_score += components['chart_ai']['long']
        short_score += components['chart_ai']['short']

    long_conf = min(1.0, max(0.0, long_score / total_score_points))
    short_conf = min(1.0, max(0.0, short_score / total_score_points))
    model_used = False
    model_probability_up = None
    if feature_weights is not None and feature_weights.is_ready():
        model_probability_up = float(feature_weights.predict_proba_up(features))
    elif feature_weights_prediction is not None:
        model_probability_up = float(feature_weights_prediction)
        if not isfinite(model_probability_up) or not 0.0 <= model_probability_up <= 1.0:
            raise ValueError("feature_weights_prediction must be finite and in [0, 1]")
    if model_probability_up is not None:
        long_conf = 0.5 * long_conf + 0.5 * model_probability_up
        short_conf = 0.5 * short_conf + 0.5 * (1 - model_probability_up)
        model_used = True

    return {
        'long_score': long_score,
        'short_score': short_score,
        'long_confidence': long_conf,
        'short_confidence': short_conf,
        'direction': 'LONG' if long_conf >= short_conf else 'SHORT',
        'confidence': max(long_conf, short_conf),
        'model_used': model_used,
        'feature_weights_prediction': model_probability_up,
        'components': components,
        'macro_sentiment': macro_sentiment,
        'chart_ai_sentiment': chart_ai_sentiment,
        'chart_ai_impact': chart_ai_impact,
    }



@dataclass(frozen=True)
class CurrentStrategyEvaluation(StrategyEvaluation):
    """V1-compatible specialization of the shared evaluation result."""

    score_result: Mapping[str, Any] = None
    threshold: float = 0.0
    stop_distance: float | None = None
    target_distance: float | None = None
    spread_abs: float | None = None


@runtime_checkable
class CurrentStrategyRuntime(Protocol):
    """Live-agent adapter contract layered on top of the shared Strategy API.

    These preparation/evaluation methods are intentionally specific to the
    incumbent MTF orchestration. Candidate strategies implement only the
    portable generate_signal/manage_position contract.
    """

    strategy_id: str

    def prepare_snapshot(self, **kwargs: Any) -> MarketSnapshot: ...

    def build_context(self, **kwargs: Any) -> StrategyContext: ...

    def evaluate(
        self, snapshot: MarketSnapshot, context: StrategyContext
    ) -> CurrentStrategyEvaluation: ...


class CurrentStrategy:
    """Adapter for the existing MTF strategy behind the shared strategy contract.

    Market data, AI calls, learning-state persistence, notifications and
    portfolio sizing remain outside this class. Its evaluation is deterministic
    for a supplied snapshot/context and preserves the legacy score and entry
    gates. The live agent can inspect rejection details for its near-miss log.
    """

    # Permanent chronological catalog number; strategy_id remains stable.
    strategy_number = 1
    strategy_id = "current_mtf_v1"

    def __init__(
        self, *, entry_validator, spread_filter,
        feature_builder=None, support_resistance_classifier=None,
    ):
        self._entry_validator = entry_validator
        self._spread_filter = spread_filter
        self._feature_builder = feature_builder
        self._support_resistance_classifier = support_resistance_classifier

    def prepare_snapshot(
        self, *, instrument, timestamp, timeframe, price, indicators,
        combined, regime, divergences, news_analysis, macro_analysis,
        chart_ai_analysis, feature_weights, entry_opens, entry_closes,
    ) -> MarketSnapshot:
        """Build the incumbent MTF strategy's derived inputs without I/O.

        Data retrieval and AI analysis are performed by the agent. This method
        owns only the MTF-specific feature/SR preparation and packages the
        already acquired entry bars into the shared snapshot contract.
        """
        if self._feature_builder is None or self._support_resistance_classifier is None:
            raise RuntimeError("MTF snapshot preparation dependencies are not configured")
        indicators["active_sr_direction"] = self._support_resistance_classifier(
            indicators
        )
        features = self._feature_builder(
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
            },
        )

    def build_context(
        self, *, confidence_threshold, total_score_points,
        mtf_bullish_threshold, mtf_bearish_threshold,
        chart_ai_min_confidence, stop_atr_multiplier,
        take_profit_atr_multiplier, spread_fraction, risk_fraction,
    ) -> StrategyContext:
        """Package incumbent MTF policy inputs without changing their values.

        The agent remains responsible for obtaining adaptive thresholds,
        observed spread and the shared portfolio risk fraction.
        """
        return StrategyContext(
            parameters={
                "confidence_threshold": confidence_threshold,
                "total_score_points": total_score_points,
                "mtf_bullish_threshold": mtf_bullish_threshold,
                "mtf_bearish_threshold": mtf_bearish_threshold,
                "chart_ai_min_confidence": chart_ai_min_confidence,
                "stop_atr_multiplier": stop_atr_multiplier,
                "take_profit_atr_multiplier": take_profit_atr_multiplier,
                "spread_fraction": spread_fraction,
            },
            risk_fraction=risk_fraction,
        )

    def evaluate(
        self, snapshot: MarketSnapshot, context: StrategyContext
    ) -> CurrentStrategyEvaluation:
        inputs = snapshot.context
        parameters = context.parameters
        indicators = dict(snapshot.indicators)
        score_result = calculate_current_strategy_scores(
            indicators=indicators,
            combined=inputs["combined"],
            regime=inputs["regime"],
            divergences=inputs.get("divergences", ()),
            news_analysis=inputs.get("news_analysis"),
            macro_analysis=inputs.get("macro_analysis"),
            chart_ai_analysis=inputs.get("chart_ai_analysis"),
            features=inputs.get("features", {}),
            feature_weights=inputs.get("feature_weights"),
            feature_weights_prediction=inputs.get("feature_weights_prediction"),
            support_resistance_direction=inputs.get("support_resistance_direction"),
            total_score_points=parameters.get("total_score_points", 10.0),
            mtf_bullish_threshold=parameters.get("mtf_bullish_threshold", 0.55),
            mtf_bearish_threshold=parameters.get("mtf_bearish_threshold", 0.45),
            chart_ai_min_confidence=parameters.get("chart_ai_min_confidence", 0.5),
        )
        threshold = float(parameters["confidence_threshold"])
        confidence = float(score_result["confidence"])
        if confidence < threshold:
            return CurrentStrategyEvaluation(
                signal=None,
                diagnostics={"score_result": score_result, "threshold": threshold},
                rejection_stage="scored",
                rejection_reason="ponizej progu",
                score_result=score_result,
                threshold=threshold,
            )

        direction = (
            Direction.LONG if score_result["direction"] == "LONG" else Direction.SHORT
        )
        if not self._entry_validator(
            score_result["direction"], snapshot.price,
            indicators.get("sma20"), indicators.get("atr"), indicators.get("rsi"),
            inputs.get("entry_opens", ()), inputs.get("entry_closes", ()),
        ):
            return CurrentStrategyEvaluation(
                signal=None,
                diagnostics={"score_result": score_result, "threshold": threshold},
                rejection_stage="filtered_entry",
                rejection_reason="brak potwierdzonego retestu/korekty lub cena zbyt daleko od SMA20",
                score_result=score_result,
                threshold=threshold,
            )

        atr = float(indicators["atr"])
        stop_distance = float(parameters.get("stop_atr_multiplier", 1.5)) * atr
        target_distance = float(parameters.get("take_profit_atr_multiplier", 2.5)) * atr
        spread_fraction = parameters.get("spread_fraction")
        spread_abs = (
            float(spread_fraction) * snapshot.price
            if spread_fraction is not None else None
        )
        if spread_abs is not None and not self._spread_filter(
            stop_distance, target_distance, spread_abs
        ):
            reason = (
                f"stop {stop_distance:.6g} / TP {target_distance:.6g} "
                f"nie spełnia limitów spreadu {spread_abs!r}"
            )
            return CurrentStrategyEvaluation(
                signal=None,
                diagnostics={
                    "score_result": score_result, "threshold": threshold,
                    "stop_distance": stop_distance, "target_distance": target_distance,
                    "spread_abs": spread_abs,
                },
                rejection_stage="filtered_cost",
                rejection_reason=reason,
                score_result=score_result,
                threshold=threshold,
                stop_distance=stop_distance,
                target_distance=target_distance,
                spread_abs=spread_abs,
            )

        if direction == Direction.LONG:
            stop_loss = snapshot.price - stop_distance
            take_profit = snapshot.price + target_distance
        else:
            stop_loss = snapshot.price + stop_distance
            take_profit = snapshot.price - target_distance

        signal = StrategySignal(
            instrument=snapshot.instrument,
            strategy_id=self.strategy_id,
            timestamp=snapshot.timestamp,
            direction=direction,
            confidence=confidence,
            entry=snapshot.price,
            position_plan=PositionPlan(
                stop_loss=stop_loss,
                take_profit=take_profit,
                risk_fraction=context.risk_fraction,
            ),
            metadata={
                "long_score": score_result["long_score"],
                "short_score": score_result["short_score"],
                "long_confidence": score_result["long_confidence"],
                "short_confidence": score_result["short_confidence"],
                "model_used": score_result["model_used"],
                "macro_sentiment": score_result["macro_sentiment"],
                "chart_ai_sentiment": score_result["chart_ai_sentiment"],
                "chart_ai_impact": score_result["chart_ai_impact"],
                "regime": inputs["regime"],
                "features": inputs.get("features", {}),
                "threshold_used": threshold,
            },
        )
        return CurrentStrategyEvaluation(
            signal=signal,
            diagnostics={
                "score_result": score_result, "threshold": threshold,
                "stop_distance": stop_distance, "target_distance": target_distance,
                "spread_abs": spread_abs,
            },
            score_result=score_result,
            threshold=threshold,
            stop_distance=stop_distance,
            target_distance=target_distance,
            spread_abs=spread_abs,
        )

    def generate_signal(
        self, snapshot: MarketSnapshot, context: StrategyContext
    ) -> StrategySignal | None:
        return self.evaluate(snapshot, context).signal

    def manage_position(
        self, position: PositionState, snapshot: MarketSnapshot,
        context: StrategyContext,
    ) -> ExitDecision:
        """Apply the legacy per-bar SL/TP rules; forced exits remain external."""
        indicators = snapshot.indicators
        bar = {
            "open": indicators.get("open", snapshot.price),
            "high": indicators.get("high", snapshot.price),
            "low": indicators.get("low", snapshot.price),
        }
        result = evaluate_bar(
            {
                "direction": position.direction.value,
                "entry": position.entry,
                "stop_loss": position.stop_loss,
                "take_profit": position.take_profit,
            },
            bar,
        )
        if result["outcome"] is None:
            return ExitDecision(
                ExitAction.HOLD, "strategy_conditions_intact",
                metadata={
                    "adverse_move": result["adverse_move"],
                    "favorable_move": result["favorable_move"],
                },
            )
        return ExitDecision(
            ExitAction.CLOSE,
            result["exit_reason"],
            reference_price=result["exit_price"],
            metadata={
                "outcome": result["outcome"],
                "adverse_move": result["adverse_move"],
                "favorable_move": result["favorable_move"],
            },
        )
