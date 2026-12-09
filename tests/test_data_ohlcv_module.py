import unittest

from data.ohlcv import align_yahoo_ohlcv, resample_ohlcv


class AlignYahooOhlcvTests(unittest.TestCase):
    def test_keeps_ohlcv_fields_aligned_when_rows_have_missing_values(self):
        quotes = {
            "open": [1, None, 3, 4, 5, 6, 7, 8, 9, 10, 11],
            "high": [2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12],
            "low": [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10],
            "close": [1.5, 2.5, 3.5, 4.5, 5.5, 6.5, 7.5, 8.5, 9.5, 10.5, 11.5],
            "volume": [10] * 11,
        }
        timestamps = list(range(100, 111))
        result = align_yahoo_ohlcv(quotes, timestamps)
        self.assertEqual(len(result["prices"]), 10)
        self.assertEqual(result["opens"][1], 3)
        self.assertEqual(result["prices"][1], 3.5)
        self.assertEqual(result["timestamps"][1], 102)

    def test_rejects_too_few_aligned_rows(self):
        quotes = {key: [1] * 9 for key in ("open", "high", "low", "close", "volume")}
        self.assertIsNone(align_yahoo_ohlcv(quotes, list(range(9))))


class ResampleOhlcvTests(unittest.TestCase):
    def test_aggregates_complete_groups(self):
        data = {
            "opens": [1, 2, 3, 4, 5, 6, 7, 8],
            "highs": [2, 3, 4, 5, 6, 7, 8, 9],
            "lows": [0, 1, 2, 3, 4, 5, 6, 7],
            "prices": [1.5, 2.5, 3.5, 4.5, 5.5, 6.5, 7.5, 8.5],
            "volumes": [10] * 8,
            "timestamps": [0, 900, 1800, 2700, 3600, 4500, 5400, 6300],
        }
        result = resample_ohlcv(data, 4)
        self.assertEqual(result["opens"], [1, 5])
        self.assertEqual(result["highs"], [5, 9])
        self.assertEqual(result["lows"], [0, 4])
        self.assertEqual(result["prices"], [4.5, 8.5])
        self.assertEqual(result["volumes"], [40, 40])
        self.assertEqual(result["timestamps"], [2700, 6300])

    def test_does_not_combine_candles_across_large_gaps(self):
        data = {
            "opens": list(range(1, 9)), "highs": list(range(2, 10)),
            "lows": list(range(8)), "prices": list(range(1, 9)),
            "volumes": [1] * 8,
            "timestamps": [0, 900, 1800, 2700, 10000, 10900, 11800, 12700],
        }
        self.assertIsNone(resample_ohlcv(data, 4))


if __name__ == "__main__":
    unittest.main()
