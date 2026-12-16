"""Research adapter for the extracted current scoring core.

The adapter consumes historical snapshots and deliberately disables live-only
AI/news/macro/FeatureWeights inputs when those point-in-time histories are not
available. It therefore represents a transparent available-input-normalized research
proxy, not full parity with the production agent or the live confidence scale.
"""

from strategies.strategy_01_current import calculate_current_strategy_scores
from strategies.interface import (
    Direction, ExitAction, ExitDecision, MarketSnapshot, PositionPlan,
    PositionState, StrategyContext, StrategyEvaluation, StrategySignal,
)


class LegacyCurrentStrategy:
    # Permanent chronological catalog number; strategy_id remains stable.
    strategy_number = 1
    strategy_id = 'current_available_inputs_proxy_v1'

    def __init__(self, threshold=0.60, stop_atr=1.5, target_atr=2.5,
                 max_holding_bars=96):
        self.threshold = float(threshold)
        self.stop_atr = float(stop_atr)
        self.target_atr = float(target_atr)
        self.max_holding_bars = int(max_holding_bars)
        if not 0 <= self.threshold <= 1:
            raise ValueError('threshold must be in [0, 1]')
        if self.stop_atr <= 0 or self.target_atr <= 0 or self.max_holding_bars < 1:
            raise ValueError('ATR distances and max_holding_bars must be positive')

    def generate_signal(self, snapshot: MarketSnapshot,
                        context: StrategyContext) -> StrategySignal | None:
        indicators = dict(snapshot.indicators)
        trend_score = float(snapshot.context.get('trend_score', 0.5))
        regime = 'TREND' if float(indicators.get('adx') or 0.0) >= 25.0 else 'RANGE'
        # The historical Dukascopy feed has no traded volume or archived
        # news/macro/Vision data. Normalize the score by the maximum points
        # represented by inputs that are actually present; otherwise the live
        # 10-point denominator makes a historical proxy mathematically unable
        # to reach the production 0.60 threshold. This is explicitly NOT the
        # live confidence scale and is labelled in every signal/report.
        sr_weight = 1.0 if regime == 'RANGE' else 0.5
        mtf_bonus = 1.5 if regime != 'RANGE' else 0.75
        denominator = sum(
            1.0 for key in ('sma20', 'sma50', 'rsi')
            if indicators.get(key) is not None
        )
        if indicators.get('vwap') is not None:
            denominator += 1.0
        if indicators.get('active_sr_direction') is not None:
            denominator += sr_weight
        if indicators.get('candlestick_patterns') is not None:
            denominator += 0.5
        if indicators.get('order_flow') is not None:
            denominator += 0.5
        if indicators.get('volume_profile') is not None:
            denominator += 0.5
        denominator += mtf_bonus
        if denominator <= 0:
            return None

        result = calculate_current_strategy_scores(
            indicators=indicators,
            combined={'trend_score': trend_score},
            regime=regime,
            divergences=[],
            news_analysis=None,
            macro_analysis=None,
            chart_ai_analysis=None,
            features=dict(snapshot.features),
            feature_weights=None,
            support_resistance_direction=indicators.get('active_sr_direction'),
            total_score_points=denominator,
            mtf_bullish_threshold=0.55,
            mtf_bearish_threshold=0.45,
            chart_ai_min_confidence=0.5,
        )
        confidence = float(result['confidence'])
        if confidence < self.threshold:
            return None
        direction = Direction(result['direction'])
        atr = float(indicators.get('atr') or 0.0)
        if atr <= 0:
            return None
        stop_distance, target_distance = self.stop_atr * atr, self.target_atr * atr
        if direction == Direction.LONG:
            stop, target = snapshot.price - stop_distance, snapshot.price + target_distance
        else:
            stop, target = snapshot.price + stop_distance, snapshot.price - target_distance
        return StrategySignal(
            instrument=snapshot.instrument,
            strategy_id=self.strategy_id,
            timestamp=snapshot.timestamp,
            direction=direction,
            confidence=confidence,
            entry=snapshot.price,
            position_plan=PositionPlan(
                stop, target, context.risk_fraction, self.max_holding_bars,
            ),
            metadata={
                'long_score': result['long_score'],
                'short_score': result['short_score'],
                'long_confidence': result['long_confidence'],
                'short_confidence': result['short_confidence'],
                'trend_score': trend_score,
                'score_denominator': denominator,
                'available_inputs_normalized': True,
                'confidence_semantics': 'available-input normalized ranking score, not live calibrated probability',
                'research_proxy': True,
                'omitted_inputs': ['news', 'macro', 'Vision AI', 'FeatureWeights',
                                   'historical order flow', 'historical POC',
                                   'historical multi-timeframe S/R'],
            },
        )

    def evaluate(self, snapshot: MarketSnapshot,
                 context: StrategyContext) -> StrategyEvaluation:
        """Return the common evaluation envelope used by the live agent and research runners."""
        signal = self.generate_signal(snapshot, context)
        if signal is None:
            return StrategyEvaluation(
                signal=None,
                diagnostics={"strategy_id": self.strategy_id},
                rejection_stage="strategy",
                rejection_reason="conditions_not_met",
            )
        return StrategyEvaluation(
            signal=signal,
            diagnostics=dict(signal.metadata),
        )

    def manage_position(self, position: PositionState,
                        snapshot: MarketSnapshot,
                        context: StrategyContext) -> ExitDecision:
        return ExitDecision(ExitAction.HOLD, 'fixed_ATR_bracket_managed_by_execution_engine')
