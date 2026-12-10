import unittest
from datetime import datetime, timedelta, timezone

from learning.near_miss_evaluation import resolve_near_miss_outcome


class NearMissEvaluationTests(unittest.TestCase):
    def setUp(self):
        self.created_at = datetime(2026, 1, 1, 10, 0, tzinfo=timezone.utc)
        self.now = self.created_at + timedelta(hours=1)
        self.item = {
            "direction": "LONG",
            "entry": 100.0,
            "atr": 1.0,
        }

    def resolve(self, item=None, bars=None, age_hours=1.0, last_price=100.5):
        return resolve_near_miss_outcome(
            item or self.item,
            bars or [],
            created_at=self.created_at,
            now=self.now,
            age_hours=age_hours,
            max_age_hours=48,
            atr_sl_mult=1.0,
            atr_tp_mult=1.0,
            last_price=last_price,
        )

    def bar(self, minutes, high, low):
        return {
            "timestamp": self.created_at + timedelta(minutes=minutes),
            "high": high,
            "low": low,
        }

    def test_long_take_profit_uses_first_completed_bar_after_creation(self):
        bars = [
            self.bar(-15, 105.0, 98.0),
            self.bar(0, 100.5, 99.5),
            self.bar(15, 102.0, 100.0),
        ]
        self.assertEqual(self.resolve(bars=bars), ("win", 101.0))

    def test_long_stop_wins_when_stop_and_target_hit_in_same_bar(self):
        self.assertEqual(
            self.resolve(bars=[self.bar(0, 102.0, 98.0)]),
            ("loss", 99.0),
        )

    def test_short_take_profit_and_stop_are_evaluated_on_correct_sides(self):
        short = dict(self.item, direction="SHORT")
        self.assertEqual(
            self.resolve(short, [self.bar(0, 100.0, 98.0)]),
            ("win", 99.0),
        )
        self.assertEqual(
            self.resolve(short, [self.bar(0, 102.0, 100.0)]),
            ("loss", 101.0),
        )

    def test_incomplete_candle_is_not_used_for_outcome(self):
        bars = [self.bar(50, 102.0, 98.0)]
        self.assertEqual(self.resolve(bars=bars), (None, None))

    def test_timeout_uses_latest_price_only_after_maximum_age(self):
        self.assertEqual(
            self.resolve(age_hours=48, last_price=100.75),
            ("timeout", 100.75),
        )
        self.assertEqual(
            self.resolve(age_hours=47.99, last_price=100.75),
            (None, None),
        )


if __name__ == "__main__":
    unittest.main()
