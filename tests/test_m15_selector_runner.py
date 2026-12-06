import unittest
import tempfile
from pathlib import Path
from datetime import datetime, timezone

from scripts.run_m15_strategy_selector import run_market, write_report


class M15SelectorRunnerTests(unittest.TestCase):
    def test_runs_three_candidates_and_sequential_selector_on_same_m15_quotes(self):
        start = datetime(2024, 1, 1, tzinfo=timezone.utc).timestamp()
        bars = []
        price = 100.0
        for index in range(1500):
            previous = price
            price += 0.01 + (0.08 if index % 11 < 6 else -0.07)
            high, low = max(previous, price) + 0.12, min(previous, price) - 0.12
            bars.append({
                'timestamp': start + index * 900,
                'bid_open': previous - 0.02, 'bid_high': high - 0.02,
                'bid_low': low - 0.02, 'bid_close': price - 0.02,
                'ask_open': previous + 0.02, 'ask_high': high + 0.02,
                'ask_low': low + 0.02, 'ask_close': price + 0.02,
                'volume': 100 + index % 17,
            })
        result = run_market(
            'DAX', bars,
            {'commission_bps_per_side': 0.0,
             'financing_daily_pct': {'long': 0.0, 'short': 0.0},
             'spread_is_broker_actual': False},
            fold_config={'train_size': 500, 'validation_size': 100,
                         'test_size': 100, 'step': 100, 'embargo_bars': 4},
        )
        self.assertEqual(set(result['candidate_report']['summary']), {
            'current_available_inputs_proxy_m15_v1', 'trend_pullback_m15_v1',
            'mean_reversion_trend_m15_v1',
        })
        self.assertTrue(result['data']['volume_available'])
        self.assertEqual(result['data']['timeframe'], '15m')
        self.assertTrue(result['methodology']['selection_uses_only_strictly_prior_oos_folds'])
        self.assertTrue(result['data_integrity']['timestamp_integrity']['pass'])
        self.assertTrue(result['data_integrity']['lookahead_check']['pass'])
        self.assertIn('robustness', result['candidate_report'])
        self.assertEqual(result['selections'][0]['selection']['decision'], 'NO_STRATEGY')
        with tempfile.TemporaryDirectory() as directory:
            write_report({'DAX': result}, {'timeframe': '15m'}, directory)
            report = Path(directory, 'RESULTS.md').read_text(encoding='utf-8')
            csv_text = Path(directory, 'summary.csv').read_text(encoding='utf-8')
            self.assertIn('Decyzje selektora', report)
            self.assertIn('NO_STRATEGY', report)
            self.assertIn('signals', csv_text.splitlines()[0])
            self.assertIn('critic_verdict', csv_text.splitlines()[0])
            self.assertIn('wfe_pass_ratio', csv_text.splitlines()[0])
            self.assertIn('Robustness / Data integrity', report)


if __name__ == '__main__':
    unittest.main()
