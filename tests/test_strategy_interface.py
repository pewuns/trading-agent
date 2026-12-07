import unittest
from datetime import datetime, timezone

from strategies.interface import (
    Direction, ExitAction, ExitDecision, MarketSnapshot, PositionPlan,
    PositionState, StrategyContext, StrategySignal,
)


class StrategyInterfaceTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc)

    def test_market_snapshot_requires_timezone_aware_timestamp(self):
        with self.assertRaisesRegex(ValueError, 'timezone-aware'):
            MarketSnapshot('DAX', datetime(2026, 12, 6, 12), '1h', 100.0)

    def test_long_signal_requires_correct_stop_target_order(self):
        signal = StrategySignal(
            instrument='DAX', strategy_id='legacy', timestamp=self.now,
            direction=Direction.LONG, confidence=0.7, entry=100.0,
            position_plan=PositionPlan(stop_loss=98.0, take_profit=104.0),
        )
        self.assertEqual(signal.direction, Direction.LONG)
        with self.assertRaisesRegex(ValueError, 'LONG requires'):
            StrategySignal(
                instrument='DAX', strategy_id='legacy', timestamp=self.now,
                direction=Direction.LONG, confidence=0.7, entry=100.0,
                position_plan=PositionPlan(stop_loss=101.0, take_profit=104.0),
            )

    def test_short_signal_requires_inverse_stop_target_order(self):
        with self.assertRaisesRegex(ValueError, 'SHORT requires'):
            StrategySignal(
                instrument='EUR/USD', strategy_id='alternative', timestamp=self.now,
                direction=Direction.SHORT, confidence=0.8, entry=1.1,
                position_plan=PositionPlan(stop_loss=1.08, take_profit=1.12),
            )

    def test_confidence_and_risk_fraction_are_bounded(self):
        with self.assertRaisesRegex(ValueError, 'confidence'):
            StrategySignal(
                instrument='DAX', strategy_id='legacy', timestamp=self.now,
                direction=Direction.LONG, confidence=1.2, entry=100.0,
                position_plan=PositionPlan(stop_loss=98.0, take_profit=104.0),
            )
        with self.assertRaisesRegex(ValueError, 'risk_fraction'):
            StrategyContext(risk_fraction=0)

    def test_position_and_exit_contract_are_strategy_agnostic(self):
        position = PositionState(
            instrument='DAX', strategy_id='legacy', direction=Direction.LONG,
            entry=100.0, stop_loss=98.0, take_profit=104.0,
            opened_at=self.now, bars_held=3,
        )
        decision = ExitDecision(ExitAction.HOLD, 'warunki strategii nadal aktywne')
        self.assertEqual(position.bars_held, 3)
        self.assertEqual(decision.action, ExitAction.HOLD)


if __name__ == '__main__':
    unittest.main()
