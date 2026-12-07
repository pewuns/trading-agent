import unittest

from walk_forward import run_walk_forward, summarize_r_multiples


class WalkForwardTests(unittest.TestCase):
    def test_metrics_include_expectancy_profit_factor_and_drawdown(self):
        metrics = summarize_r_multiples([1.0, -0.5, 1.0, -1.0])
        self.assertEqual(metrics['n_trades'], 4)
        self.assertAlmostEqual(metrics['expectancy_r'], 0.125)
        self.assertAlmostEqual(metrics['profit_factor'], 4.0 / 3.0)
        self.assertAlmostEqual(metrics['max_drawdown_r'], 1.0)

    def test_threshold_is_selected_on_validation_and_test_is_evaluated_once(self):
        bars = list(range(100))
        trained_on, evaluations = [], []

        def train(rows):
            trained_on.append(list(rows))
            return {'last_train_index': rows[-1]}

        def evaluate(rows, model, threshold):
            evaluations.append((list(rows), threshold, model['last_train_index']))
            # threshold 0.7 is stronger on validation; test remains independent
            values = [1.0, 1.0, 1.0, 1.0, 1.0] if threshold == 0.7 else [-1.0] * 5
            if rows[0] >= 70:
                values = [0.5, -0.5]
            return {'r_multiples': values}

        result = run_walk_forward(
            bars, train_model=train, evaluate=evaluate, thresholds=[0.5, 0.7],
            train_size=50, validation_size=20, test_size=10, step=10,
            min_validation_trades=5,
        )
        self.assertTrue(result)
        self.assertEqual(result[0]['selected_threshold'], 0.7)
        self.assertEqual(result[0]['test_metrics']['n_trades'], 2)
        self.assertTrue(all(max(rows) < 70 for rows in trained_on))

    def test_embargo_removes_rows_at_train_validation_and_validation_test_boundaries(self):
        bars = list(range(100))
        seen = []
        run_walk_forward(
            bars, train_model=lambda rows: {'last': rows[-1]},
            evaluate=lambda rows, model, threshold: (seen.append(list(rows)) or {'r_multiples': [1] * 5}),
            thresholds=[0.6], train_size=50, validation_size=20, test_size=10,
            embargo_bars=2, min_validation_trades=1,
        )
        self.assertEqual(seen[0][0], 52)
        self.assertEqual(seen[0][-1], 67)


if __name__ == '__main__':
    unittest.main()

class BacktestWalkForwardIntegrationTests(unittest.TestCase):
    def test_single_timeframe_walk_forward_reports_held_out_test_metrics(self):
        from unittest.mock import patch
        import backtest
        bars = [{'open': 100, 'high': 102, 'low': 98, 'close': 100, 'volume': 1000}
                for _ in range(100)]
        def score(data, index, lookback):
            confidence = 0.8 if index % 2 == 0 else 0.6
            return confidence, 1.0 - confidence, {'price': 100.0, 'atr': 1.0}
        with patch.object(backtest, '_score_at_index', side_effect=score), \
                patch.object(backtest, '_simulate_trade', return_value=('win', 1.0)):
            folds = backtest.walk_forward_backtest(
                bars, thresholds=(0.5, 0.7), train_size=40, validation_size=20,
                test_size=10, step=10, lookback=5, min_validation_trades=1,
                cooldown_bars=1,
            )
        self.assertTrue(folds)
        self.assertEqual(folds[0]['status'], 'evaluated')
        self.assertIn(folds[0]['selected_threshold'], (0.5, 0.7))
        self.assertGreater(folds[0]['test_metrics']['n_trades'], 0)
