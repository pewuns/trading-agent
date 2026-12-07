import unittest
from datetime import datetime, timezone

from strategies.interface import Direction, MarketSnapshot, StrategyContext, PositionState, ExitAction
from strategies.mean_reversion_trend import MeanReversionTrendM15Strategy


class MeanReversionTrendTests(unittest.TestCase):
    def snapshot(self, **overrides):
        values = {
            'open': 99.0, 'high': 101.0, 'low': 98.0, 'close': 100.0,
            'bb_lower': 99.5, 'bb_upper': 101.0, 'ema200': 98.0,
            'ema_slope_pct': 0.03, 'rsi7': 25.0, 'stoch_k': 15.0,
            'stoch_d': 10.0, 'prev_stoch_k': 8.0, 'prev_stoch_d': 12.0,
            'atr': 1.0, 'atr_pct': 1.0, 'volume': 200.0, 'volume_sma20': 100.0,
            'prev_raw_long_setup': True, 'prev_raw_short_setup': False,
            'prev_high': 99.0, 'prev_low': 98.0,
        }
        values.update(overrides)
        return MarketSnapshot('DAX', datetime(2026, 12, 6, 10, 15, tzinfo=timezone.utc),
                              '15m', 100.0, indicators=values,
                              context={'session_allowed': True, 'weekday': True,
                                       'volume_available': True})

    def test_long_requires_previous_raw_setup_and_next_bar_break_confirmation(self):
        strategy = MeanReversionTrendM15Strategy(require_volume=True)
        signal = strategy.generate_signal(self.snapshot(), StrategyContext())
        self.assertIsNotNone(signal)
        self.assertEqual(signal.direction, Direction.LONG)
        self.assertAlmostEqual(signal.position_plan.stop_loss, 98.5)
        self.assertAlmostEqual(signal.metadata['tp1_price'], 101.1)
        self.assertIsNone(signal.position_plan.max_holding_bars)

    def test_missing_volume_blocks_default_strategy_instead_of_fabricating_volume(self):
        strategy = MeanReversionTrendM15Strategy(require_volume=True)
        snapshot = self.snapshot(volume=None, volume_sma20=None)
        self.assertIsNone(strategy.generate_signal(snapshot, StrategyContext()))

    def test_short_setup_uses_opposite_confirmation(self):
        strategy = MeanReversionTrendM15Strategy(require_volume=False)
        snapshot = self.snapshot(
            close=95, open=96, high=97, low=94, bb_upper=94.5, ema200=98,
            ema_slope_pct=-0.03, rsi7=75, stoch_k=85, stoch_d=90,
            prev_stoch_k=92, prev_stoch_d=88, prev_raw_long_setup=False,
            prev_raw_short_setup=True, prev_low=96,
        )
        snapshot = MarketSnapshot(snapshot.instrument, snapshot.timestamp, snapshot.timeframe,
                                  95.0, snapshot.indicators, snapshot.features, snapshot.context)
        signal = strategy.generate_signal(snapshot, StrategyContext())
        self.assertIsNotNone(signal)
        self.assertEqual(signal.direction, Direction.SHORT)

    def test_exit_signal_closes_position(self):
        strategy = MeanReversionTrendM15Strategy(require_volume=False)
        position = PositionState('DAX', strategy.strategy_id, Direction.LONG,
                                 100, 98.5, 102, datetime(2026, 12, 6, 10, tzinfo=timezone.utc))
        decision = strategy.manage_position(position, self.snapshot(rsi7=75), StrategyContext())
        self.assertEqual(decision.action, ExitAction.CLOSE)
        self.assertEqual(decision.reason, 'mean_reversion_exit')
