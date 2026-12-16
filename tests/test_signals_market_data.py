import unittest
from datetime import datetime

import pytz

from signals.market_data import (
    as_utc_datetime,
    interval_duration_seconds,
    ohlcv_bars,
)


class SignalMarketDataHelperTests(unittest.TestCase):
    def test_as_utc_datetime_normalizes_naive_and_offset_datetimes(self):
        naive = datetime(2026, 1, 2, 3, 4, 5)
        offset = datetime.fromisoformat("2026-01-02T04:04:05+01:00")

        self.assertEqual(
            as_utc_datetime(naive),
            pytz.utc.localize(naive),
        )
        self.assertEqual(
            as_utc_datetime(offset),
            datetime(2026, 1, 2, 3, 4, 5, tzinfo=pytz.utc),
        )

    def test_as_utc_datetime_accepts_epoch_and_iso_z(self):
        expected = datetime(2026, 1, 2, 3, 4, 5, tzinfo=pytz.utc)
        self.assertEqual(as_utc_datetime(expected.timestamp()), expected)
        self.assertEqual(as_utc_datetime("2026-01-02T03:04:05Z"), expected)

    def test_ohlcv_bars_aligns_fields_and_skips_malformed_rows(self):
        data = {
            "timestamps": [1767323045, "bad", 1767323945],
            "opens": [100, 100, 102, 999],
            "highs": [101, 101, 103],
            "lows": [99, 99, 101],
            "prices": [100.5, 100.5, 102.5],
            "volumes": [500, 600, 700],
        }

        bars = ohlcv_bars(data)

        self.assertEqual(len(bars), 2)
        self.assertEqual(bars[0]["open"], 100.0)
        self.assertEqual(bars[1]["close"], 102.5)
        self.assertEqual(bars[0]["volume"], 500.0)
        self.assertEqual(bars[0]["timestamp"].tzinfo, pytz.utc)

    def test_ohlcv_bars_returns_empty_when_required_series_missing(self):
        self.assertEqual(ohlcv_bars({}), [])
        self.assertEqual(ohlcv_bars({
            "timestamps": [1], "opens": [1], "highs": [1], "lows": [1]
        }), [])
        self.assertIsNone(ohlcv_bars({
            "timestamps": [1], "opens": [1], "highs": [1], "lows": [1],
            "prices": [1],
        })[0]["volume"])

    def test_interval_duration_seconds_preserves_supported_units(self):
        self.assertEqual(interval_duration_seconds("15m"), 900)
        self.assertEqual(interval_duration_seconds("2h"), 7200)
        self.assertEqual(interval_duration_seconds("1d"), 86400)

    def test_interval_duration_seconds_rejects_invalid_intervals(self):
        for interval in ("0m", "-1h", "15M", "1w", "abc"):
            with self.subTest(interval=interval):
                with self.assertRaises(ValueError):
                    interval_duration_seconds(interval)


if __name__ == "__main__":
    unittest.main()
