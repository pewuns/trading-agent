import unittest
from datetime import datetime, timedelta, timezone

from signals.eligibility import can_send_signal


class CanSendSignalTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)
        self.candidate = {"name": "BITCOIN"}

    def test_blocks_market_with_an_open_signal(self):
        signals = {"open": {"name": "BITCOIN", "status": "open"}}
        self.assertFalse(can_send_signal(
            signals, self.candidate, 2, self.now, _as_utc
        ))

    def test_blocks_signal_within_cooldown_from_closed_at(self):
        signals = {"closed": {
            "name": "BITCOIN",
            "status": "closed",
            "closed_at": (self.now - timedelta(hours=1)).isoformat(),
        }}
        self.assertFalse(can_send_signal(
            signals, self.candidate, 2, self.now, _as_utc
        ))

    def test_allows_signal_after_cooldown_expires(self):
        signals = {"closed": {
            "name": "BITCOIN",
            "status": "closed",
            "closed_at": (self.now - timedelta(hours=2)).isoformat(),
        }}
        self.assertTrue(can_send_signal(
            signals, self.candidate, 2, self.now, _as_utc
        ))

    def test_uses_timestamp_when_closed_at_is_missing(self):
        signals = {"legacy": {
            "name": "BITCOIN",
            "status": "closed",
            "timestamp": (self.now - timedelta(minutes=30)).isoformat(),
        }}
        self.assertFalse(can_send_signal(
            signals, self.candidate, 2, self.now, _as_utc
        ))

    def test_ignores_other_markets_and_malformed_timestamps(self):
        signals = {
            "other": {
                "name": "ETHEREUM",
                "status": "open",
            },
            "malformed": {
                "name": "BITCOIN",
                "status": "closed",
                "closed_at": "not-a-date",
            },
        }
        self.assertTrue(can_send_signal(
            signals, self.candidate, 2, self.now, _as_utc
        ))


def _as_utc(value):
    if isinstance(value, str):
        value = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


if __name__ == "__main__":
    unittest.main()
