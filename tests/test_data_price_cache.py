import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from data.price_cache import (
    load_price_request_cache,
    save_price_request_cache,
    cached_price_result,
)


class PriceRequestCacheTests(unittest.TestCase):
    def test_missing_or_invalid_cache_loads_as_empty_mapping(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "cache.json"
            self.assertEqual(load_price_request_cache(str(path)), {})
            path.write_text("{broken", encoding="utf-8")
            self.assertEqual(load_price_request_cache(str(path)), {})

    def test_cache_round_trip_uses_atomic_json_file(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "cache.json"
            value = {"EUR/USD": {"15m": {"slot": "202612091200", "data": {"prices": [1.1]}}}}
            self.assertTrue(save_price_request_cache(value, str(path)))
            self.assertEqual(json.loads(path.read_text(encoding="utf-8")), value)
            self.assertFalse(Path(str(path) + ".tmp").exists())

    def test_fresh_cached_result_preserves_provider_name(self):
        now = datetime(2026, 12, 9, 12, 0, tzinfo=timezone.utc)
        entry = {
            "fetched_at": now.isoformat(),
            "source": "twelvedata",
            "data": {"prices": [1.1]},
        }
        self.assertEqual(
            cached_price_result(entry, "15m", now),
            ({"prices": [1.1]}, "twelvedata"),
        )

    def test_stale_fallback_keeps_original_age_and_marks_source(self):
        now = datetime(2026, 12, 9, 12, 0, tzinfo=timezone.utc)
        entry = {
            "fetched_at": (now - timedelta(minutes=20)).isoformat(),
            "source": "yahoo",
            "data": {"prices": [1.1]},
        }
        self.assertEqual(
            cached_price_result(entry, "15m", now, stale=True),
            ({"prices": [1.1]}, "stale-cache:yahoo"),
        )

    def test_expired_or_malformed_entries_are_not_returned(self):
        now = datetime(2026, 12, 9, 12, 0, tzinfo=timezone.utc)
        expired = {
            "fetched_at": (now - timedelta(hours=2)).isoformat(),
            "source": "yahoo",
            "data": {"prices": [1.1]},
        }
        malformed = {"fetched_at": "not-a-date", "source": "yahoo", "data": {"prices": [1.1]}}
        self.assertEqual(cached_price_result(expired, "15m", now), (None, None))
        self.assertEqual(cached_price_result(malformed, "15m", now), (None, None))


if __name__ == "__main__":
    unittest.main()
