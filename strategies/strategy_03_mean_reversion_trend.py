"""M15 trend-filtered Bollinger mean-reversion strategy ported from Pine v5.

This is a research candidate, not a live strategy. Missing volume is never
fabricated: with require_volume=True (default), it will not trade without it.
"""
from __future__ import annotations

from math import isfinite

from strategies.interface import (
    Direction, ExitAction, ExitDecision, MarketSnapshot, PositionPlan,
    PositionState, StrategyContext, StrategyEvaluation, StrategySignal,
)


class MeanReversionTrendM15Strategy:
    # Permanent chronological catalog number; strategy_id remains stable.
    strategy_number = 3
    strategy_id = 'mean_reversion_trend_m15_v1'

    def __init__(self, *, asset_group='indices_forex', require_volume=True,
                 min_atr_pct=0.05, min_slope_pct=0.015, max_daily_trades=2,
                 max_holding_bars=None):
        if asset_group not in ('indices_forex', 'commodities'):
            raise ValueError('asset_group must be indices_forex or commodities')
        self.asset_group = asset_group
        self.require_volume = bool(require_volume)
        self.min_atr_pct = float(min_atr_pct)
        self.min_slope_pct = float(min_slope_pct)
        self.max_daily_trades = int(max_daily_trades)
        self.max_holding_bars = int(max_holding_bars) if max_holding_bars is not None else None
        self.stop_atr = 1.9 if asset_group == 'commodities' else 1.5
        if (self.min_atr_pct < 0 or self.max_daily_trades < 1
                or (self.max_holding_bars is not None and self.max_holding_bars < 1)):
            raise ValueError('invalid volatility, daily trade, or holding limit')

    @staticmethod
    def _num(indicators, key):
        value = indicators.get(key)
        try:
            number = float(value)
        except (TypeError, ValueError):
            return None
        return number if isfinite(number) else None

    def generate_signal(self, snapshot: MarketSnapshot,
                        context: StrategyContext) -> StrategySignal | None:
        if snapshot.timeframe.lower() not in ('15m', 'm15', '15min'):
            return None
        ind = snapshot.indicators
        required = ('atr', 'atr_pct', 'ema200', 'ema_slope_pct', 'rsi7', 'stoch_k',
                    'stoch_d', 'prev_high', 'prev_low')
        values = {key: self._num(ind, key) for key in required}
        if any(value is None for value in values.values()):
            return None
        if values['atr'] <= 0 or values['atr_pct'] <= self.min_atr_pct:
            return None
        if not snapshot.context.get('session_allowed') or not snapshot.context.get('weekday'):
            return None
        if self.require_volume:
            volume, average = self._num(ind, 'volume'), self._num(ind, 'volume_sma20')
            if volume is None or average is None or volume <= average:
                return None
        long_confirmed = (
            bool(ind.get('prev_raw_long_setup'))
            and snapshot.price > values['prev_high']
            and snapshot.price > values['ema200']
        )
        short_confirmed = (
            bool(ind.get('prev_raw_short_setup'))
            and snapshot.price < values['prev_low']
            and snapshot.price < values['ema200']
        )
        if long_confirmed == short_confirmed:
            return None
        direction = Direction.LONG if long_confirmed else Direction.SHORT
        stop_distance = values['atr'] * self.stop_atr
        tp1_distance, tp2_distance = values['atr'] * 1.1, values['atr'] * 2.0
        if direction == Direction.LONG:
            stop, tp1, tp2 = snapshot.price - stop_distance, snapshot.price + tp1_distance, snapshot.price + tp2_distance
        else:
            stop, tp1, tp2 = snapshot.price + stop_distance, snapshot.price - tp1_distance, snapshot.price - tp2_distance
        confidence = min(0.90, 0.60 + min(0.15, abs(values['ema_slope_pct']) * 2)
                         + min(0.10, abs(values['rsi7'] - 50) / 200))
        return StrategySignal(
            snapshot.instrument, self.strategy_id, snapshot.timestamp, direction,
            confidence, snapshot.price,
            PositionPlan(stop, tp2, context.risk_fraction, self.max_holding_bars),
            metadata={
                'tp1_price': tp1, 'partial_take_profit': tp1,
                'partial_fraction': 0.5, 'move_stop_to_entry_after_partial': True,
                'atr': values['atr'], 'atr_pct': values['atr_pct'],
                'ema_slope_pct': values['ema_slope_pct'], 'rsi7': values['rsi7'],
                'stoch_k': values['stoch_k'], 'asset_group': self.asset_group,
                'volume_filter_applied': self.require_volume,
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
        rsi = self._num(ind, 'rsi7')
        k = self._num(ind, 'stoch_k')
        opposite = bool(ind.get('short_confirmed' if position.direction == Direction.LONG else 'long_confirmed'))
        exit_signal = (rsi is not None and k is not None and
                       ((position.direction == Direction.LONG and (rsi > 72 or k > 85)) or
                        (position.direction == Direction.SHORT and (rsi < 28 or k < 15))))
        if exit_signal or opposite:
            return ExitDecision(ExitAction.CLOSE, 'mean_reversion_exit')
        if snapshot.context.get('session_end'):
            return ExitDecision(ExitAction.CLOSE, 'session_end')
        if self.max_holding_bars is not None and position.bars_held + 1 >= self.max_holding_bars:
            return ExitDecision(ExitAction.CLOSE, 'max_holding_bars')
        return ExitDecision(ExitAction.HOLD, 'conditions_intact')
