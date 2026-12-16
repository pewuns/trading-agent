"""Independent EMA/ADX trend-continuation strategy with confirmed pullbacks."""

from __future__ import annotations

from math import isfinite

from strategies.interface import (
    Direction, ExitAction, ExitDecision, MarketSnapshot, PositionPlan,
    PositionState, StrategyContext, StrategyEvaluation, StrategySignal,
)


class TrendPullbackStrategy:
    # Permanent chronological catalog number; strategy_id remains stable.
    strategy_number = 2
    """Trade aligned EMA trends after a confirmed retracement toward EMA20.

    This is a separate candidate strategy. It is not enabled in the live agent;
    it is designed for the common strategy interface and isolated backtesting.
    Confidence is a ranking score, not a calibrated probability.
    """

    strategy_id = 'trend_pullback_v1'

    def __init__(self, min_adx=22.0, max_pullback_distance_atr=0.75,
                 stop_atr=1.5, target_atr=3.0, max_holding_bars=72):
        self.min_adx = float(min_adx)
        self.max_pullback_distance_atr = float(max_pullback_distance_atr)
        self.stop_atr = float(stop_atr)
        self.target_atr = float(target_atr)
        self.max_holding_bars = int(max_holding_bars)
        if self.min_adx <= 0 or self.max_pullback_distance_atr <= 0:
            raise ValueError('ADX and pullback distance thresholds must be positive')
        if self.stop_atr <= 0 or self.target_atr <= 0 or self.max_holding_bars < 1:
            raise ValueError('risk distances and holding period must be positive')

    @staticmethod
    def _number(indicators, key):
        value = indicators.get(key)
        if value is None:
            return None
        try:
            value = float(value)
        except (TypeError, ValueError):
            return None
        return value if isfinite(value) else None

    def generate_signal(self, snapshot: MarketSnapshot,
                        context: StrategyContext) -> StrategySignal | None:
        ind = snapshot.indicators
        ema20 = self._number(ind, 'ema20')
        ema50 = self._number(ind, 'ema50')
        ema200 = self._number(ind, 'ema200')
        adx = self._number(ind, 'adx')
        rsi = self._number(ind, 'rsi')
        atr = self._number(ind, 'atr')
        higher_trend = self._number(ind, 'higher_tf_trend')
        if any(value is None for value in (ema20, ema50, ema200, adx, rsi, atr, higher_trend)):
            return None
        if atr <= 0 or adx < self.min_adx:
            return None

        distance_atr = abs(snapshot.price - ema20) / atr
        if distance_atr > self.max_pullback_distance_atr:
            return None

        long_setup = (
            snapshot.price > ema200 and ema20 > ema50 > ema200
            and 50.0 <= rsi <= 68.0 and higher_trend >= 0
            and bool(ind.get('pullback_long_confirmed'))
        )
        short_setup = (
            snapshot.price < ema200 and ema20 < ema50 < ema200
            and 32.0 <= rsi <= 50.0 and higher_trend <= 0
            and bool(ind.get('pullback_short_confirmed'))
        )
        if not long_setup and not short_setup:
            return None

        direction = Direction.LONG if long_setup else Direction.SHORT
        stop_distance = self.stop_atr * atr
        target_distance = self.target_atr * atr
        if direction == Direction.LONG:
            stop_loss = snapshot.price - stop_distance
            take_profit = snapshot.price + target_distance
        else:
            stop_loss = snapshot.price + stop_distance
            take_profit = snapshot.price - target_distance

        trend_component = min(1.0, max(0.0, (adx - self.min_adx) / 30.0))
        proximity_component = max(0.0, 1.0 - distance_atr / self.max_pullback_distance_atr)
        confidence = min(0.95, 0.55 + 0.20 * trend_component + 0.15 * proximity_component)
        return StrategySignal(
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
                max_holding_bars=self.max_holding_bars,
            ),
            metadata={
                'adx': adx, 'rsi': rsi, 'atr': atr,
                'ema20': ema20, 'ema50': ema50, 'ema200': ema200,
                'higher_tf_trend': higher_trend,
                'pullback_distance_atr': distance_atr,
                'confidence_semantics': 'ranking_score_not_probability',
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
        ind = snapshot.indicators
        bar_open = self._number(ind, 'open')
        bar_high = self._number(ind, 'high')
        bar_low = self._number(ind, 'low')
        if bar_open is None:
            bar_open = snapshot.price
        if bar_high is None:
            bar_high = snapshot.price
        if bar_low is None:
            bar_low = snapshot.price

        if position.direction == Direction.LONG:
            stop_hit = bar_low <= position.stop_loss
            target_hit = bar_high >= position.take_profit
            if stop_hit:
                fill = min(bar_open, position.stop_loss)
                return ExitDecision(ExitAction.CLOSE, 'stop_loss', fill)
            if target_hit:
                fill = max(bar_open, position.take_profit)
                return ExitDecision(ExitAction.CLOSE, 'take_profit', fill)
        else:
            stop_hit = bar_high >= position.stop_loss
            target_hit = bar_low <= position.take_profit
            if stop_hit:
                fill = max(bar_open, position.stop_loss)
                return ExitDecision(ExitAction.CLOSE, 'stop_loss', fill)
            if target_hit:
                fill = min(bar_open, position.take_profit)
                return ExitDecision(ExitAction.CLOSE, 'take_profit', fill)

        if position.bars_held + 1 >= self.max_holding_bars:
            return ExitDecision(ExitAction.CLOSE, 'max_holding_bars', snapshot.price)
        return ExitDecision(ExitAction.HOLD, 'strategy_conditions_intact')
