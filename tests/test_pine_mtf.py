import unittest
from datetime import datetime, timezone, timedelta

from pine_mtf import align_completed_timeframe


class PineMultiTimeframeTests(unittest.TestCase):
    def test_higher_timeframe_value_is_unavailable_before_close(self):
        base = [
            datetime(2026, 1, 1, 9, 0, tzinfo=timezone.utc),
            datetime(2026, 1, 1, 9, 59, tzinfo=timezone.utc),
            datetime(2026, 1, 1, 10, 0, tzinfo=timezone.utc),
        ]
        closes = [
            datetime(2026, 1, 1, 10, 0, tzinfo=timezone.utc),
            datetime(2026, 1, 1, 11, 0, tzinfo=timezone.utc),
        ]
        result = align_completed_timeframe(base, closes, [100.0, 101.0])
        self.assertEqual(result, [None, None, 100.0])

    def test_exact_close_timestamp_is_available_at_that_timestamp(self):
        stamp = datetime(2026, 1, 1, 10, 0, tzinfo=timezone.utc)
        result = align_completed_timeframe([stamp], [stamp], [123.0])
        self.assertEqual(result, [123.0])

    def test_each_base_bar_uses_latest_completed_higher_timeframe_value(self):
        base = [
            datetime(2026, 1, 1, h, 0, tzinfo=timezone.utc)
            for h in (10, 11, 12, 13)
        ]
        closes = [
            datetime(2026, 1, 1, 10, 0, tzinfo=timezone.utc),
            datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc),
        ]
        self.assertEqual(
            align_completed_timeframe(base, closes, [1, 2]),
            [1, 1, 2, 2],
        )

    def test_future_extension_does_not_change_prior_aligned_values(self):
        base = [datetime(2026, 1, 1, h, 0, tzinfo=timezone.utc)
                for h in (10, 11)]
        closes = [datetime(2026, 1, 1, 10, 0, tzinfo=timezone.utc)]
        before = align_completed_timeframe(base, closes, [7])
        after = align_completed_timeframe(
            base, closes + [datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)],
            [7, 999]
        )
        self.assertEqual(before, after)

    def test_naive_and_aware_timestamps_cannot_be_mixed(self):
        with self.assertRaises(ValueError):
            align_completed_timeframe(
                [datetime(2026, 1, 1, 10, 0)],
                [datetime(2026, 1, 1, 10, 0, tzinfo=timezone.utc)],
                [1]
            )

    def test_unsorted_or_duplicate_close_times_are_rejected(self):
        t1 = datetime(2026, 1, 1, 10, 0, tzinfo=timezone.utc)
        t2 = datetime(2026, 1, 1, 11, 0, tzinfo=timezone.utc)
        with self.assertRaises(ValueError):
            align_completed_timeframe([t1], [t2, t1], [1, 2])
        with self.assertRaises(ValueError):
            align_completed_timeframe([t1], [t1, t1], [1, 2])

    def test_length_mismatch_is_rejected(self):
        with self.assertRaises(ValueError):
            align_completed_timeframe([], [datetime.now(timezone.utc)], [])


if __name__ == "__main__":
    unittest.main()
