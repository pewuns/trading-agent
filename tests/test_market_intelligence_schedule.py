import unittest
from datetime import datetime
import pytz

from market_intelligence import (
    is_market_open, should_run_hourly, score_trend_candidates,
    should_run_morning_report, should_send_alert,
)


class MarketIntelligenceScheduleTests(unittest.TestCase):
    def test_crypto_is_open_all_week_and_hours(self):
        self.assertTrue(is_market_open({'type': 'crypto', 'session': '24_7'}, datetime(2026, 12, 6, 3, 0, tzinfo=pytz.UTC)))

    def test_us_equities_follow_us_exchange_hours_and_weekdays(self):
        # 16:00 Warsaw = 10:00 New York in December.
        local = pytz.timezone('Europe/Warsaw').localize(datetime(2026, 12, 3, 16, 0))
        self.assertTrue(is_market_open({'type': 'stock', 'session': 'US'}, local))
        sunday = pytz.timezone('Europe/Warsaw').localize(datetime(2026, 12, 6, 16, 0))
        self.assertFalse(is_market_open({'type': 'stock', 'session': 'US'}, sunday))

    def test_entry_window_closes_before_daily_rollover_and_exchange_close(self):
        ny = pytz.timezone('America/New_York')
        warsaw = pytz.timezone('Europe/Warsaw')
        self.assertFalse(is_market_open({'type': 'forex', 'session': 'EU_US'}, ny.localize(datetime(2026, 12, 3, 17, 5))))
        self.assertFalse(is_market_open({'type': 'stock', 'session': 'US'}, ny.localize(datetime(2026, 12, 3, 15, 55))))
        self.assertFalse(is_market_open({'type': 'index', 'session': 'EU'}, warsaw.localize(datetime(2026, 12, 3, 17, 25))))

    def test_forex_is_closed_after_friday_new_york_close_and_before_sunday_open(self):
        friday_after_close = pytz.timezone('America/New_York').localize(datetime(2026, 12, 4, 18, 0))
        sunday_before_open = pytz.timezone('America/New_York').localize(datetime(2026, 12, 6, 16, 0))
        self.assertFalse(is_market_open({'type': 'forex', 'session': 'EU_US'}, friday_after_close))
        self.assertFalse(is_market_open({'type': 'forex', 'session': 'EU_US'}, sunday_before_open))

    def test_gold_and_oil_futures_have_daily_break_and_weekend_close(self):
        ny = pytz.timezone('America/New_York')
        self.assertFalse(is_market_open({'type': 'commodity', 'session': 'FUTURES'}, ny.localize(datetime(2026, 12, 3, 17, 30))))
        self.assertTrue(is_market_open({'type': 'commodity', 'session': 'FUTURES'}, ny.localize(datetime(2026, 12, 3, 18, 30))))
        self.assertFalse(is_market_open({'type': 'commodity', 'session': 'FUTURES'}, ny.localize(datetime(2026, 12, 5, 12, 0))))

    def test_hourly_analysis_runs_once_in_first_quarter_hour(self):
        self.assertTrue(should_run_hourly(datetime(2026, 12, 3, 12, 7, tzinfo=pytz.UTC)))
        self.assertTrue(should_run_hourly(datetime(2026, 12, 3, 12, 22, tzinfo=pytz.UTC)))
        self.assertFalse(should_run_hourly(datetime(2026, 12, 3, 12, 22, tzinfo=pytz.UTC), '2026-12-03 13'))
        self.assertFalse(should_run_hourly(datetime(2026, 12, 3, 12, 31, tzinfo=pytz.UTC)))

    def test_morning_report_window_is_around_seven_warsaw(self):
        local = pytz.timezone('Europe/Warsaw').localize(datetime(2026, 12, 3, 7, 8))
        self.assertTrue(should_run_morning_report(local))
        self.assertTrue(should_run_morning_report(local.replace(minute=25)))
        self.assertFalse(should_run_morning_report(local.replace(minute=31)))
        self.assertFalse(should_run_morning_report(local.replace(hour=8)))

    def test_reversal_and_continuation_scores_are_independent_and_gated_at_40(self):
        scores = score_trend_candidates({'rsi': 28, 'sma20': 101, 'sma50': 100, 'price': 99, 'macd_histogram': -0.2})
        self.assertGreaterEqual(scores['reversal_score'], 40)
        self.assertLess(scores['continuation_score'], 40)

    def test_alert_cooldown_prevents_duplicate_messages(self):
        now = datetime(2026, 12, 3, 12, 0, tzinfo=pytz.UTC)
        self.assertTrue(should_send_alert({}, 'BTC', 'reversal', now, 4))
        state = {'BTC:reversal': now.isoformat()}
        self.assertFalse(should_send_alert(state, 'BTC', 'reversal', now, 4))
        self.assertTrue(should_send_alert(state, 'BTC', 'reversal', now.replace(hour=17), 4))


if __name__ == '__main__':
    unittest.main()