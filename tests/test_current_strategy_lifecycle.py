import unittest
from datetime import datetime, timedelta, timezone

from strategies.current import CurrentStrategy
from strategies.interface import (
    Direction, ExitAction, MarketSnapshot, PositionState, StrategyContext,
)


class CurrentStrategyPositionLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 14, 11, 0, tzinfo=timezone.utc)
        self.strategy = CurrentStrategy(
            entry_validator=lambda *args: True,
            spread_filter=lambda *args: True,
        )
        self.context = StrategyContext()

    def evaluate(self, direction, *, open_price=100.0, high=101.0, low=99.0):
        is_long = direction == Direction.LONG
        position = PositionState(
            instrument="DAX", strategy_id=self.strategy.strategy_id,
            direction=direction, entry=100.0,
            stop_loss=98.5 if is_long else 101.5,
            take_profit=102.5 if is_long else 97.5,
            opened_at=self.now - timedelta(minutes=30),
        )
        snapshot = MarketSnapshot(
            instrument="DAX", timestamp=self.now, timeframe="15m", price=100.0,
            indicators={"open": open_price, "high": high, "low": low},
        )
        return self.strategy.manage_position(position, snapshot, self.context)

    def test_long_stop_uses_adverse_gap_open(self):
        decision = self.evaluate(
            Direction.LONG, open_price=97.0, high=100.0, low=96.0,
        )
        self.assertEqual(decision.action, ExitAction.CLOSE)
        self.assertEqual(decision.reason, "stop_loss")
        self.assertEqual(decision.reference_price, 97.0)
        self.assertEqual(decision.metadata["outcome"], "loss")

    def test_long_target_fills_at_target_price(self):
        decision = self.evaluate(
            Direction.LONG, open_price=100.0, high=103.0, low=99.5,
        )
        self.assertEqual(decision.action, ExitAction.CLOSE)
        self.assertEqual(decision.reason, "take_profit")
        self.assertEqual(decision.reference_price, 102.5)
        self.assertEqual(decision.metadata["outcome"], "win")

    def test_stop_wins_when_same_bar_touches_both_levels(self):
        decision = self.evaluate(
            Direction.LONG, open_price=100.0, high=103.0, low=98.0,
        )
        self.assertEqual(decision.action, ExitAction.CLOSE)
        self.assertEqual(decision.reason, "stop_loss")

    def test_short_stop_uses_adverse_gap_open(self):
        decision = self.evaluate(
            Direction.SHORT, open_price=103.0, high=104.0, low=99.0,
        )
        self.assertEqual(decision.action, ExitAction.CLOSE)
        self.assertEqual(decision.reason, "stop_loss")
        self.assertEqual(decision.reference_price, 103.0)

    def test_short_target_fills_at_target_price(self):
        decision = self.evaluate(
            Direction.SHORT, open_price=100.0, high=100.5, low=97.0,
        )
        self.assertEqual(decision.action, ExitAction.CLOSE)
        self.assertEqual(decision.reason, "take_profit")
        self.assertEqual(decision.reference_price, 97.5)

    def test_position_is_held_when_neither_barrier_is_touched(self):
        decision = self.evaluate(
            Direction.LONG, open_price=100.0, high=101.0, low=99.0,
        )
        self.assertEqual(decision.action, ExitAction.HOLD)
        self.assertEqual(decision.reason, "strategy_conditions_intact")


if __name__ == "__main__":
    unittest.main()
