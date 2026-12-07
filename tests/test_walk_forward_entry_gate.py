import unittest
from walk_forward_experiment import pullback_entry_gate


class WalkForwardEntryGateTests(unittest.TestCase):
    def test_long_requires_two_candle_pullback_confirmation_and_sma_proximity(self):
        bars = [
            {'open': 101.0, 'close': 99.5},
            {'open': 99.0, 'close': 101.0},
        ]
        row = {'index': 1, 'atr': 2.0, 'rsi': 60.0, 'sma20': 100.0}
        self.assertTrue(pullback_entry_gate(row, bars, 1.0))
        self.assertFalse(pullback_entry_gate(row, bars, -1.0))

    def test_gate_rejects_overextended_or_missing_data(self):
        bars = [{'open': 101, 'close': 99.5}, {'open': 99, 'close': 104}]
        row = {'index': 1, 'atr': 2.0, 'rsi': 60.0, 'sma20': 100.0}
        self.assertFalse(pullback_entry_gate(row, bars, 1.0))
        self.assertFalse(pullback_entry_gate({'index': 1}, bars, 1.0))


if __name__ == '__main__':
    unittest.main()
