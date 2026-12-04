import tempfile
import unittest
from pathlib import Path

import pandas as pd

import signal_engine


class SignalEngineSafetyTests(unittest.TestCase):
    def test_rsi_all_gains_is_100_and_all_losses_is_zero(self):
        rising = pd.Series([float(i) for i in range(20)])
        falling = pd.Series([float(20 - i) for i in range(20)])
        self.assertAlmostEqual(signal_engine.rsi(rising).iloc[-1], 100.0)
        self.assertAlmostEqual(signal_engine.rsi(falling).iloc[-1], 0.0)

    def test_rsi_flat_series_is_neutral(self):
        flat = pd.Series([100.0] * 20)
        self.assertAlmostEqual(signal_engine.rsi(flat).iloc[-1], 50.0)

    def test_split_backtest_prefers_stop_when_stop_and_tp2_hit_same_bar(self):
        df = pd.DataFrame({
            "open": [100.0, 100.0, 100.0],
            "high": [100.5, 100.5, 110.0],
            "low": [99.5, 99.5, 90.0],
            "close": [100.0, 100.0, 100.0],
            "volume": [100.0, 100.0, 100.0],
            "signal": [None, "BUY", None],
        })
        trades = signal_engine.run_backtest(
            df, swing_lookback=1, atr_period=1, sl_atr_buffer=0.1, mode="split"
        )
        self.assertEqual(len(trades), 1)
        self.assertEqual(trades.iloc[0]["outcome"], "SL")
        self.assertEqual(trades.iloc[0]["pnl"], -1.0)

    def test_split_backtest_does_not_award_tp1_if_tp1_and_stop_hit_same_bar(self):
        df = pd.DataFrame({
            "open": [100.0, 100.0, 100.0],
            "high": [100.5, 100.5, 101.0],
            "low": [99.5, 99.5, 90.0],
            "close": [100.0, 100.0, 100.0],
            "volume": [100.0, 100.0, 100.0],
            "signal": [None, "BUY", None],
        })
        trades = signal_engine.run_backtest(
            df, swing_lookback=1, atr_period=1, sl_atr_buffer=0.1, mode="split"
        )
        self.assertEqual(trades.iloc[0]["outcome"], "SL")
        self.assertEqual(trades.iloc[0]["pnl"], -1.0)


if __name__ == "__main__":
    unittest.main()
