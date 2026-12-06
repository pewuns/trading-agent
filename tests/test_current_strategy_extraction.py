import unittest

from strategies.current import calculate_current_strategy_scores


class CurrentStrategyExtractionTests(unittest.TestCase):
    def test_baseline_scoring_preserves_direction_and_confidence(self):
        indicators = {
            'price': 105.0, 'sma20': 100.0, 'sma50': 98.0, 'rsi': 60.0,
            'vwap': 101.0, 'candlestick_patterns': [], 'order_flow': {'delta_percent': 2.0},
            'volume_profile': {'poc': 102.0},
        }
        result = calculate_current_strategy_scores(
            indicators=indicators,
            combined={'trend_score': 0.8},
            regime='TREND', divergences=[],
            news_analysis=None, macro_analysis=None, chart_ai_analysis=None,
            features={}, feature_weights=None,
        )
        self.assertEqual(result['direction'], 'LONG')
        self.assertAlmostEqual(result['long_confidence'], 0.65)
        self.assertAlmostEqual(result['short_confidence'], 0.0)
        self.assertFalse(result['model_used'])

    def test_range_regime_reduces_mtf_bonus_and_increases_sr_weight(self):
        indicators = {
            'price': 95.0, 'sma20': 100.0, 'sma50': 101.0, 'rsi': 40.0,
            'vwap': 100.0, 'candlestick_patterns': [], 'order_flow': None,
            'volume_profile': None,
        }
        result = calculate_current_strategy_scores(
            indicators=indicators, combined={'trend_score': 0.1},
            regime='RANGE', divergences=[], news_analysis=None,
            macro_analysis=None, chart_ai_analysis=None, features={},
            feature_weights=None, support_resistance_direction='LONG',
        )
        self.assertAlmostEqual(result['long_confidence'], 0.1)
        self.assertAlmostEqual(result['short_confidence'], 0.475)

    def test_high_impact_news_and_chart_reversal_are_blended(self):
        indicators = {
            'price': 100.0, 'sma20': 99.0, 'sma50': 98.0, 'rsi': 60.0,
            'vwap': 99.0, 'candlestick_patterns': [], 'order_flow': None,
            'volume_profile': None,
        }
        result = calculate_current_strategy_scores(
            indicators=indicators, combined={'trend_score': 0.5},
            regime='TREND', divergences=[],
            news_analysis={'sentiment': 0.5, 'impact': 'high'},
            macro_analysis={'sentiment': -0.5, 'impact': 'medium'},
            chart_ai_analysis={'confidence': 0.8, 'prediction_30min': 'down', 'reversal_expected': True},
            features={}, feature_weights=None,
        )
        self.assertEqual(result['direction'], 'LONG')
        self.assertAlmostEqual(result['long_confidence'], 0.5)
        self.assertAlmostEqual(result['short_confidence'], 0.145)
        self.assertEqual(result['chart_ai_impact'], 'high')


if __name__ == '__main__':
    unittest.main()
