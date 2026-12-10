import unittest
from datetime import datetime, timedelta, timezone

from signals.evaluation import completed_bars_since_signal


class CompletedBarsSinceSignalTests(unittest.TestCase):
    def setUp(self):
        self.start = datetime(2026, 12, 10, 10, 0, tzinfo=timezone.utc)

    def bar(self, minute, close=100.0):
        return {"timestamp": self.start + timedelta(minutes=minute), "close": close}

    def test_selects_bars_from_signal_time_through_last_completed_bar(self):
        bars = [self.bar(-15), self.bar(0, 101), self.bar(15, 102), self.bar(30, 103)]
        selected, current = completed_bars_since_signal(
            bars, self.start, self.start + timedelta(minutes=45)
        )
        self.assertEqual([item[0]["close"] for item in selected], [101, 102, 103])
        self.assertEqual([item[1] for item in selected], [
            self.start + timedelta(minutes=15),
            self.start + timedelta(minutes=30),
            self.start + timedelta(minutes=45),
        ])
        self.assertEqual(current, 103)

    def test_excludes_bar_that_is_not_yet_complete(self):
        selected, current = completed_bars_since_signal(
            [self.bar(0, 101)], self.start, self.start + timedelta(minutes=14)
        )
        self.assertEqual(selected, [])
        self.assertIsNone(current)

    def test_empty_bars_return_no_current_price(self):
        self.assertEqual(
            completed_bars_since_signal([], self.start, self.start + timedelta(hours=1)),
            ([], None),
        )


if __name__ == "__main__":
    unittest.main()
