import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from pathlib import Path

import agent


class AgentSafetyTests(unittest.TestCase):
    def test_hourly_indicator_helper_excludes_forming_candle(self):
        start = datetime(2026, 12, 4, 10, 0, tzinfo=timezone.utc)
        data = {
            "timestamps": [(start + timedelta(hours=i)).timestamp() for i in range(25)],
            "opens": [100.0 + i for i in range(25)],
            "highs": [101.0 + i for i in range(25)],
            "lows": [99.0 + i for i in range(25)],
            "prices": [100.5 + i for i in range(25)],
            "volumes": [10.0] * 25,
        }
        decision_at = start + timedelta(hours=24, minutes=30)
        result = agent.calculate_closed_hourly_indicators(data, decision_at)
        self.assertIsNotNone(result)
        self.assertEqual(result["price"], data["prices"][-2])

    def test_hourly_chart_data_helper_returns_only_closed_bars(self):
        start = datetime(2026, 12, 4, 10, 0, tzinfo=timezone.utc)
        data = {
            "timestamps": [(start + timedelta(hours=i)).timestamp() for i in range(25)],
            "opens": [100.0 + i for i in range(25)],
            "highs": [101.0 + i for i in range(25)],
            "lows": [99.0 + i for i in range(25)],
            "prices": [100.5 + i for i in range(25)],
            "volumes": [10.0] * 25,
        }
        decision_at = start + timedelta(hours=24, minutes=30)
        closed = agent.closed_hourly_ohlcv(data, decision_at)
        self.assertEqual(closed["timestamps"], data["timestamps"][:-1])

    def test_feature_vector_uses_only_confirmed_support_resistance_reaction(self):
        indicators = {
            'price': 100.0, 'sma20': 99.0, 'sma50': 98.0, 'rsi': 55.0,
            'vwap': 99.5, 'nearest_level': 'SUPPORT',
            'active_sr_direction': None, 'candlestick_patterns': [],
            'order_flow': None, 'volume_profile': None,
        }
        features = agent.build_feature_vector(indicators, {'trend_score': 0.6}, None, [])
        self.assertEqual(features['support_resistance_reaction'], 0.0)
        self.assertNotIn('support_resistance', features)

    def test_circuit_breaker_daily_window_uses_warsaw_day(self):
        with tempfile.TemporaryDirectory() as directory:
            breaker = agent.CircuitBreaker(str(Path(directory) / 'breaker.json'))
            breaker.state['trades'] = [
                {'timestamp': '2026-12-05T23:30:00+00:00', 'r_multiple': -3.1},
            ]
            now = datetime(2026, 12, 6, 0, 30, tzinfo=ZoneInfo('Europe/Warsaw'))
            tripped, reason = breaker.is_tripped(now)
            self.assertTrue(tripped)
            self.assertIn('Dzienny limit', reason)

    def test_performance_stats_are_isolated_by_market(self):
        with tempfile.TemporaryDirectory() as directory:
            stats = agent.PerformanceStats(str(Path(directory) / "stats.json"))
            for market, outcome, value in (
                ("BITCOIN", "win", 2.0),
                ("BITCOIN", "loss", -1.0),
                ("ETHEREUM", "win", 5.0),
                ("ETHEREUM", "loss", -1.0),
            ):
                stats.record(outcome, value, market=market, costs_verified=True)
            btc = stats.get_stats(min_samples=2, market="BITCOIN")
            eth = stats.get_stats(min_samples=2, market="ETHEREUM")
            self.assertEqual(btc, (0.5, 2.0, 1.0))
            self.assertEqual(eth, (0.5, 5.0, 1.0))

    def test_legacy_unattributed_records_do_not_enter_market_kelly(self):
        with tempfile.TemporaryDirectory() as directory:
            stats = agent.PerformanceStats(str(Path(directory) / "stats.json"))
            stats.records = [
                {"outcome": "win", "r_multiple": 10.0},
                {"outcome": "loss", "r_multiple": -1.0},
            ]
            self.assertIsNone(stats.get_stats(min_samples=2, market="BITCOIN"))


if __name__ == "__main__":
    unittest.main()
