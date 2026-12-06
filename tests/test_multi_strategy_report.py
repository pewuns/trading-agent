import csv
import tempfile
import unittest
from pathlib import Path

from scripts.run_multi_strategy_walk_forward import (
    load_cost_profile, load_quote_csv, market_filename, write_report,
)


class MultiStrategyReportTests(unittest.TestCase):
    def test_market_filename_matches_dukascopy_export_naming(self):
        self.assertEqual(market_filename('EUR/USD'), 'EUR_USD.csv')
        self.assertEqual(market_filename('S&P500'), 'S_P500.csv')

    def test_quote_csv_loader_parses_executable_prices_and_checks_minimum_history(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'DAX.csv'
            fields = ['timestamp', 'bid_open', 'bid_high', 'bid_low', 'bid_close',
                      'ask_open', 'ask_high', 'ask_low', 'ask_close']
            with path.open('w', newline='') as handle:
                writer = csv.DictWriter(handle, fieldnames=fields)
                writer.writeheader()
                for index in range(1000):
                    writer.writerow({
                        'timestamp': index * 3600,
                        'bid_open': 100, 'bid_high': 101, 'bid_low': 99, 'bid_close': 100,
                        'ask_open': 100.2, 'ask_high': 101.2, 'ask_low': 99.2, 'ask_close': 100.2,
                    })
            rows = load_quote_csv(path)
            self.assertEqual(len(rows), 1000)
            self.assertEqual(rows[0]['bid_open'], 100.0)

    def test_cost_profile_uses_xtb_financing_but_external_spread_proxy(self):
        profile = load_cost_profile('EUR/USD')
        self.assertEqual(profile['commission_bps_per_side'], 0.0)
        self.assertFalse(profile['spread_is_broker_actual'])
        self.assertIn('long', profile['financing_daily_pct'])

    def test_report_writes_csv_json_manifest_and_markdown(self):
        results = {
            'DAX': {
                'summary': {
                    'candidate': {
                        'n_trades': 20, 'folds_evaluated': 4,
                        'positive_folds': 3, 'negative_folds': 1,
                        'expectancy_r': 0.12, 'profit_factor': 1.2,
                        'max_drawdown_r': 3.0, 'win_rate': 0.55,
                        'costs_complete': False,
                    }
                }
            }
        }
        with tempfile.TemporaryDirectory() as directory:
            write_report(results, {'provider': 'test'}, directory)
            for filename in ('summary.csv', 'summary.json', 'data_manifest.json', 'RESULTS.md'):
                self.assertTrue((Path(directory) / filename).is_file())
            self.assertIn('candidate', (Path(directory) / 'RESULTS.md').read_text())


if __name__ == '__main__':
    unittest.main()
