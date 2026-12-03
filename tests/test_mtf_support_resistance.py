import unittest

from support_resistance import analyze_mtf_support_resistance


def make_bars(start, count, seconds, base=100.0):
    bars = []
    for i in range(count):
        price = base + (i % 6) * 0.2
        ts = start + i * seconds
        bars.append({
            'timestamp': ts, 'available_at': ts + seconds,
            'open': price, 'high': price + 1.0, 'low': price - 1.0,
            'close': price + (0.1 if i % 2 else -0.1),
        })
    return bars


class MtfSupportResistanceTests(unittest.TestCase):
    def test_only_completed_bars_at_or_before_decision_are_used(self):
        bars = make_bars(0, 40, 900)
        decision_at = bars[-2]['available_at']
        frames = {'15m': bars}
        result = analyze_mtf_support_resistance(frames, decision_at, current_price=101.0)
        self.assertEqual(result['timeframes']['15m']['bars_used'], 39)
        self.assertLessEqual(result['timeframes']['15m']['available_at'], decision_at)

    def test_future_bar_changes_do_not_change_prior_alignment(self):
        bars = make_bars(0, 40, 900)
        decision_at = bars[-2]['available_at']
        original = analyze_mtf_support_resistance({'15m': bars}, decision_at, 101.0)
        extended = analyze_mtf_support_resistance(
            {'15m': bars + make_bars(bars[-1]['timestamp'] + 900, 4, 900, 500.0)},
            decision_at, 101.0,
        )
        self.assertEqual(original, extended)

    def test_missing_available_at_is_rejected_not_assumed_complete(self):
        bars = make_bars(0, 40, 900)
        bars[-1].pop('available_at')
        result = analyze_mtf_support_resistance({'15m': bars}, 100000, 101.0)
        self.assertEqual(result['timeframes']['15m']['bars_used'], 39)

    def test_alignment_is_bounded_and_reports_contributing_timeframes(self):
        frames = {
            '15m': make_bars(0, 40, 900, 100.0),
            '1h': make_bars(0, 40, 3600, 100.0),
            '4h': make_bars(0, 40, 14400, 100.0),
            '1d': make_bars(0, 40, 86400, 100.0),
        }
        result = analyze_mtf_support_resistance(frames, 4_000_000, 101.0)
        self.assertGreaterEqual(result['alignment_score'], -1.0)
        self.assertLessEqual(result['alignment_score'], 1.0)
        self.assertTrue(set(result['available_timeframes']).issubset(frames))


if __name__ == '__main__':
    unittest.main()
