import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

from strategies.current import classify_support_resistance_reaction, validate_pullback_entry
from market_intelligence import should_force_session_exit, warsaw_day_bounds


class StrategyRulesTests(unittest.TestCase):
    def test_support_scores_only_nearby_confirmed_rejection(self):
        indicators = {
            'support_distance_atr': 0.4,
            'resistance_distance_atr': 2.2,
            'price_behavior': 'rejection_support',
        }
        self.assertEqual(classify_support_resistance_reaction(indicators), 'LONG')

    def test_distant_or_unconfirmed_support_does_not_score(self):
        distant = {'support_distance_atr': 3.0, 'price_behavior': 'rejection_support'}
        unconfirmed = {'support_distance_atr': 0.4, 'price_behavior': 'between_zones'}
        self.assertIsNone(classify_support_resistance_reaction(distant))
        self.assertIsNone(classify_support_resistance_reaction(unconfirmed))

    def test_resistance_requires_nearby_rejection_or_retest(self):
        indicators = {'resistance_distance_atr': 0.6, 'price_behavior': 'retest_resistance'}
        self.assertEqual(classify_support_resistance_reaction(indicators), 'SHORT')

    def test_long_entry_requires_pullback_reversal_and_not_overextension(self):
        self.assertTrue(validate_pullback_entry(
            'LONG', price=101.0, sma20=100.0, atr=2.0, rsi=60,
            opens=[101.0, 99.0], closes=[99.5, 101.0], max_extension_atr=1.5,
        ))
        self.assertFalse(validate_pullback_entry(
            'LONG', price=104.0, sma20=100.0, atr=2.0, rsi=60,
            opens=[101.0, 99.0], closes=[99.5, 104.0], max_extension_atr=1.5,
        ))

    def test_entry_gate_rejects_non_finite_inputs(self):
        self.assertFalse(validate_pullback_entry(
            'LONG', 101, 100, float('nan'), 60, [101, 99], [99.5, 101],
        ))

    def test_long_entry_rejects_overbought_and_missing_pullback(self):
        self.assertFalse(validate_pullback_entry(
            'LONG', 101, 100, 2, 75, [101, 99], [99.5, 101],
        ))
        self.assertFalse(validate_pullback_entry(
            'LONG', 101, 100, 2, 60, [99, 99.5], [99.5, 101],
        ))

    def test_short_entry_requires_bounce_then_bearish_reversal(self):
        self.assertTrue(validate_pullback_entry(
            'SHORT', 99, 100, 2, 40, [99, 101], [100.5, 99],
        ))
        self.assertFalse(validate_pullback_entry(
            'SHORT', 99, 100, 2, 25, [99, 101], [100.5, 99],
        ))

    def test_session_exit_buffer_for_europe_and_us(self):
        warsaw = ZoneInfo('Europe/Warsaw')
        new_york = ZoneInfo('America/New_York')
        self.assertTrue(should_force_session_exit({'type': 'index', 'session': 'EU'}, datetime(2026, 12, 3, 17, 25, tzinfo=warsaw)))
        self.assertFalse(should_force_session_exit({'type': 'index', 'session': 'EU'}, datetime(2026, 12, 3, 17, 10, tzinfo=warsaw)))
        self.assertTrue(should_force_session_exit({'type': 'stock', 'session': 'US'}, datetime(2026, 12, 3, 15, 55, tzinfo=new_york)))

    def test_daily_window_uses_warsaw_calendar_day_across_utc_midnight(self):
        now = datetime(2026, 12, 6, 0, 30, tzinfo=ZoneInfo('Europe/Warsaw'))
        day_start, week_start = warsaw_day_bounds(now)
        self.assertEqual(day_start.isoformat(), '2026-12-05T23:00:00+00:00')
        self.assertEqual(week_start.isoformat(), '2026-11-29T23:00:00+00:00')

    def test_fx_weekly_rollover_exit_and_crypto_no_forced_session_exit(self):
        new_york = ZoneInfo('America/New_York')
        self.assertTrue(should_force_session_exit({'type': 'forex', 'session': 'EU_US'}, datetime(2026, 12, 4, 16, 55, tzinfo=new_york)))
        self.assertTrue(should_force_session_exit({'type': 'forex', 'session': 'EU_US'}, datetime(2026, 12, 5, 12, 0, tzinfo=new_york)))
        self.assertFalse(should_force_session_exit({'type': 'forex', 'session': 'EU_US'}, datetime(2026, 12, 6, 17, 30, tzinfo=new_york)))
        self.assertFalse(should_force_session_exit({'type': 'commodity', 'session': 'FUTURES'}, datetime(2026, 12, 6, 18, 30, tzinfo=new_york)))
        self.assertFalse(should_force_session_exit({'type': 'crypto', 'session': '24_7'}, datetime(2026, 12, 5, 23, 55, tzinfo=new_york)))


if __name__ == '__main__':
    unittest.main()
