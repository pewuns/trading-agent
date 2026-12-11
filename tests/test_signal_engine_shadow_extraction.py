import unittest
from unittest.mock import Mock

import pandas as pd
from unittest.mock import patch

import agent
from ai.signal_engine_shadow import compute_signal_engine_shadow


class SignalEngineShadowExtractionTests(unittest.TestCase):
    def setUp(self):
        self.engine = Mock()
        self.logger = Mock()
        self.prices = [100.0 + index for index in range(35)]

    def compute(self, signal):
        output = pd.DataFrame({"signal": [None] * 34 + [signal]})
        self.engine.generate_signals.return_value = output
        return compute_signal_engine_shadow(
            {
                "prices": self.prices,
                "highs": [price + 1 for price in self.prices],
                "lows": [price - 1 for price in self.prices],
                "volumes": [10] * len(self.prices),
            },
            pandas_module=pd,
            signal_engine_module=self.engine,
            logger=self.logger,
        )

    def test_returns_long_strong_for_buy_plus_signal(self):
        self.assertEqual(self.compute("BUY+"), {"direction": "LONG", "tier": "strong"})

    def test_returns_short_normal_for_sell_signal(self):
        self.assertEqual(self.compute("SELL"), {"direction": "SHORT", "tier": "normal"})

    def test_returns_empty_signal_result_when_latest_bar_has_no_signal(self):
        self.assertEqual(self.compute(None), {"direction": None, "tier": None})

    def test_skips_signal_generation_with_fewer_than_thirty_bars(self):
        result = compute_signal_engine_shadow(
            {"prices": self.prices[:29]},
            pandas_module=pd,
            signal_engine_module=self.engine,
            logger=self.logger,
        )
        self.assertIsNone(result)
        self.engine.generate_signals.assert_not_called()

    def test_logs_and_returns_none_when_engine_raises(self):
        self.engine.generate_signals.side_effect = RuntimeError("engine failed")
        result = compute_signal_engine_shadow(
            {"prices": self.prices},
            pandas_module=pd,
            signal_engine_module=self.engine,
            logger=self.logger,
        )
        self.assertIsNone(result)
        self.logger.warning.assert_called_once()


    def test_agent_compatibility_adapter_preserves_global_dependency_injection(self):
        self.engine.generate_signals.return_value = pd.DataFrame(
            {"signal": [None] * 34 + ["BUY+"]}
        )
        with patch.object(agent, "SIGNAL_ENGINE_AVAILABLE", True), \
             patch.object(agent, "pd", pd), \
             patch.object(agent, "signal_engine", self.engine):
            result = agent.compute_signal_engine_shadow({"prices": self.prices})
        self.assertEqual(result, {"direction": "LONG", "tier": "strong"})

    def test_agent_adapter_returns_none_when_optional_engine_is_unavailable(self):
        with patch.object(agent, "SIGNAL_ENGINE_AVAILABLE", False):
            self.assertIsNone(agent.compute_signal_engine_shadow({"prices": self.prices}))


if __name__ == "__main__":
    unittest.main()