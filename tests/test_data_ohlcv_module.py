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
        result = align_yahoo_ohlcv(quotes, list(range(100, 111)))
        self.assertEqual(len(result["prices"]), 10)
        self.assertEqual(result["opens"][1], 3)
        self.assertEqual(result["prices"][1], 3.5)
        self.assertEqual(result["timestamps"][1], 102)

    def test_rejects_too_few_aligned_rows(self):
        quotes = {key: [1] * 9 for key in ("open", "high", "low", "close", "volume")}
        self.assertIsNone(align_yahoo_ohlcv(quotes, list(range(9))))


class ResampleOhlcvTests(unittest.TestCase):
    def _data(self, timestamps):
        count = len(timestamps)
        return {
            "opens": list(range(1, count + 1)),
            "highs": list(range(2, count + 2)),
            "lows": list(range(count)),
            "prices": [value + 0.5 for value in range(1, count + 1)],
            "volumes": [10] * count,
            "timestamps": timestamps,
        }

    def test_aggregates_complete_groups(self):
        timestamps = [index * 900 for index in range(20)]
        result = resample_ohlcv(self._data(timestamps), 4)
        self.assertEqual(result["opens"], [1, 5, 9, 13, 17])
        self.assertEqual(result["highs"], [5, 9, 13, 17, 21])
        self.assertEqual(result["lows"], [0, 4, 8, 12, 16])
        self.assertEqual(result["prices"], [4.5, 8.5, 12.5, 16.5, 20.5])
        self.assertEqual(result["volumes"], [40] * 5)
        self.assertEqual(result["timestamps"], [2700, 6300, 9900, 13500, 17100])

    def test_does_not_combine_candles_across_large_gaps(self):
        timestamps = [index * 900 for index in range(4)] + [
            10000 + index * 900 for index in range(4)
        ]
        self.assertIsNone(resample_ohlcv(self._data(timestamps), 4))


if __name__ == "__main__":
    unittest.main()
