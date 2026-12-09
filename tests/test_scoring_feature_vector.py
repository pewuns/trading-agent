import unittest

import agent
from scoring.features import build_feature_vector


class ScoringFeatureVectorTests(unittest.TestCase):
    def test_agent_preserves_compatibility_export(self):
        self.assertIs(agent.build_feature_vector, build_feature_vector)

    def test_builds_signed_features_using_existing_inputs(self):
        ind = {
            "price": 105, "sma20": 100, "sma50": 110, "rsi": 60,
            "vwap": 102, "active_sr_direction": "SHORT",
            "candlestick_patterns": [], "order_flow": {"delta_percent": 150},
            "volume_profile": {"poc": 103},
        }
        combined = {"trend_score": 0.75}
        news = {"impact": "high", "sentiment": -2}
        macro = {"impact": "medium", "sentiment": 0.25}
        chart = {"confidence": 0.8, "prediction_30min": "down"}

        result = build_feature_vector(ind, combined, news, [], macro, chart)

        self.assertEqual(result["sma20"], 1.0)
        self.assertEqual(result["sma50"], -1.0)
        self.assertEqual(result["rsi"], 0.2)
        self.assertEqual(result["vwap"], 1.0)
        self.assertEqual(result["support_resistance_reaction"], -0.5)
        self.assertEqual(result["order_flow"], 1.0)
        self.assertEqual(result["poc"], 1.0)
        self.assertEqual(result["mtf_trend"], 0.5)
        self.assertEqual(result["news_sentiment"], -1.0)
        self.assertEqual(result["macro_sentiment"], 0.25)
        self.assertEqual(result["chart_ai_sentiment"], -0.8)

    def test_neutral_or_untrusted_optional_inputs_remain_neutral(self):
        ind = {"price": 100, "sma20": None, "sma50": 0, "rsi": 50,
               "vwap": None, "candlestick_patterns": []}
        result = build_feature_vector(ind, None, None, [])
        self.assertEqual(result["sma20"], 0.0)
        self.assertEqual(result["sma50"], 0.0)
        self.assertEqual(result["vwap"], 0.0)
        self.assertEqual(result["order_flow"], 0.0)
        self.assertEqual(result["news_sentiment"], 0.0)
        self.assertEqual(result["macro_sentiment"], 0.0)
        self.assertEqual(result["chart_ai_sentiment"], 0.0)
        self.assertEqual(result["mtf_trend"], 0.0)

    def test_chart_ai_below_existing_threshold_is_ignored(self):
        ind = {"price": 100, "sma20": 90, "sma50": 80, "rsi": 50,
               "vwap": 95, "candlestick_patterns": []}
        result = build_feature_vector(
            ind, {}, None, [], chart_ai_analysis={
                "confidence": agent.CHART_AI_MIN_SCORING_CONFIDENCE - 0.01,
                "prediction_30min": "up",
            }
        )
        self.assertEqual(result["chart_ai_sentiment"], 0.0)


if __name__ == "__main__":
    unittest.main()
