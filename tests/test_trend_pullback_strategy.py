import unittest
from datetime import datetime, timezone

from strategies.interface import (
    Direction, ExitAction, MarketSnapshot, PositionPlan, PositionState, StrategyContext,
)
from strategies.trend_pullback import TrendPullbackStrategy


class TrendPullbackStrategyTests(unittest.TestCase):
    def setUp(self):
        self.strategy = TrendPullbackStrategy()
        self.now = datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc)
        self.context = StrategyContext(account_equity=10000, risk_fraction=0.01)

    def snapshot(self, **overrides):
        indicators = {
            'ema20': 105.0, 'ema50': 102.0, 'ema200': 95.0,
            'adx': 30.0, 'rsi': 58.0, 'atr': 2.0,
            'higher_tf_trend': 1.0, 'pullback_long_confirmed': True,
            'pullback_short_confirmed': False,
        }
        indicators.update(overrides)
        return MarketSnapshot('DAX', self.now, '1h', 105.5, indicators=indicators)

    def test_generates_long_signal_for_aligned_confirmed_pullback(self):
        signal = self.strategy.generate_signal(self.snapshot(), self.context)
        self.assertIsNotNone(signal)
        self.assertEqual(signal.direction, Direction.LONG)
        self.assertEqual(signal.strategy_id, 'trend_pullback_v1')
        self.assertAlmostEqual(signal.position_plan.stop_loss, 102.5)
        self.assertAlmostEqual(signal.position_plan.take_profit, 111.5)
        self.assertEqual(signal.position_plan.max_holding_bars, 72)

    def test_rejects_missing_pullback_confirmation(self):
        signal = self.strategy.generate_signal(
            self.snapshot(pullback_long_confirmed=False), self.context
        )
        self.assertIsNone(signal)

    def test_rejects_weak_trend_and_overextended_entry(self):
        self.assertIsNone(self.strategy.generate_signal(self.snapshot(adx=15), self.context))
        self.assertIsNone(self.strategy.generate_signal(self.snapshot(ema20=100.0), self.context))

    def test_short_signal_requires_bearish_alignment_and_confirmation(self):
        snapshot = MarketSnapshot(
            'EUR/USD', self.now, '1h', 90.0,
            indicators={
                'ema20': 90.0, 'ema50': 93.0, 'ema200': 100.0,
                'adx': 28.0, 'rsi': 42.0, 'atr': 1.0,
                'higher_tf_trend': -1.0, 'pullback_long_confirmed': False,
                'pullback_short_confirmed': True,
            },
        )
        signal = self.strategy.generate_signal(snapshot, self.context)
        self.assertIsNotNone(signal)
        self.assertEqual(signal.direction, Direction.SHORT)
        self.assertGreater(signal.position_plan.stop_loss, signal.entry)
        self.assertLess(signal.position_plan.take_profit, signal.entry)

    def test_position_management_resolves_ambiguous_bar_conservatively(self):
        position = PositionState(
            'DAX', 'trend_pullback_v1', Direction.LONG, 105.5, 102.5, 111.5,
            self.now, bars_held=5,
        )
        snapshot = self.snapshot(open=105.0, high=112.0, low=102.0)
        decision = self.strategy.manage_position(position, snapshot, self.context)
        self.assertEqual(decision.action, ExitAction.CLOSE)
        self.assertEqual(decision.reason, 'stop_loss')
        self.assertEqual(decision.reference_price, 102.5)


if __name__ == '__main__':
    unittest.main()
