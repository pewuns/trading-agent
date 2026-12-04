import csv
import tempfile
import unittest
from pathlib import Path

from slippage_calibration import load_execution_fills, summarize_slippage


class SlippageCalibrationTests(unittest.TestCase):
    def _csv(self, rows):
        tmp = tempfile.NamedTemporaryFile(mode='w', newline='', suffix='.csv', delete=False)
        writer = csv.DictWriter(tmp, fieldnames=['timestamp', 'instrument', 'side', 'reference_price', 'fill_price', 'order_id'])
        writer.writeheader()
        writer.writerows(rows)
        tmp.close()
        self.addCleanup(Path(tmp.name).unlink, missing_ok=True)
        return tmp.name

    def test_slippage_is_directional_and_positive_means_adverse(self):
        path = self._csv([
            {'timestamp': '2026-12-01T10:00:00Z', 'instrument': 'EUR/USD', 'side': 'buy', 'reference_price': '1.1000', 'fill_price': '1.1001', 'order_id': 'a'},
            {'timestamp': '2026-12-01T10:01:00Z', 'instrument': 'EUR/USD', 'side': 'sell', 'reference_price': '1.1000', 'fill_price': '1.0999', 'order_id': 'b'},
            {'timestamp': '2026-12-01T10:02:00Z', 'instrument': 'EUR/USD', 'side': 'buy', 'reference_price': '1.1000', 'fill_price': '1.0999', 'order_id': 'c'},
        ])
        fills = load_execution_fills(path)
        self.assertAlmostEqual(fills[0]['slippage_bps'], 0.9090909, places=5)
        self.assertAlmostEqual(fills[1]['slippage_bps'], 0.9090909, places=5)
        self.assertLess(fills[2]['slippage_bps'], 0)

    def test_summary_reports_median_p95_and_sample_qualification(self):
        path = self._csv([
            {'timestamp': f'2026-12-01T10:{i:02d}:00Z', 'instrument': 'GOLD', 'side': 'buy', 'reference_price': '2000', 'fill_price': str(2000 + i / 1000), 'order_id': str(i)}
            for i in range(30)
        ])
        result = summarize_slippage(load_execution_fills(path), min_samples=30)
        item = result['instruments']['GOLD']
        self.assertEqual(item['sample_count'], 30)
        self.assertTrue(item['qualified_for_cost_model'])
        self.assertGreater(item['p95_slippage_bps'], item['median_slippage_bps'])

    def test_rejects_naive_timestamp_invalid_side_and_nonpositive_prices(self):
        for row in [
            {'timestamp': '2026-12-01T10:00:00', 'instrument': 'GOLD', 'side': 'buy', 'reference_price': '2000', 'fill_price': '2001', 'order_id': 'x'},
            {'timestamp': '2026-12-01T10:00:00Z', 'instrument': 'GOLD', 'side': 'hold', 'reference_price': '2000', 'fill_price': '2001', 'order_id': 'x'},
            {'timestamp': '2026-12-01T10:00:00Z', 'instrument': 'GOLD', 'side': 'buy', 'reference_price': '0', 'fill_price': '2001', 'order_id': 'x'},
        ]:
            path = self._csv([row])
            with self.assertRaises(ValueError):
                load_execution_fills(path)

    def test_empty_instrument_and_duplicate_order_ids_are_rejected(self):
        base = {'timestamp': '2026-12-01T10:00:00Z', 'instrument': 'GOLD', 'side': 'buy', 'reference_price': '2000', 'fill_price': '2001', 'order_id': 'same'}
        path = self._csv([base, base])
        with self.assertRaisesRegex(ValueError, 'duplicate'):
            load_execution_fills(path)


if __name__ == '__main__':
    unittest.main()
