import csv
import tempfile
import unittest
import warnings
from pathlib import Path
from unittest.mock import patch

from scripts.dukascopy_data import merge_bid_ask_candles, instrument_for_market


class DukascopyDataTests(unittest.TestCase):
    def test_maps_all_supported_markets_to_documented_dukascopy_ids(self):
        self.assertEqual(instrument_for_market('EUR/USD'), 'eurusd')
        self.assertEqual(instrument_for_market('S&P500'), 'usa500idxusd')
        self.assertEqual(instrument_for_market('DAX'), 'deuidxeur')
        self.assertEqual(instrument_for_market('GOLD'), 'xauusd')
        self.assertEqual(instrument_for_market('BITCOIN'), 'btcusd')
        self.assertEqual(instrument_for_market('ETHEREUM'), 'ethusd')

    def test_merges_bid_and_ask_candles_by_utc_timestamp(self):
        bid = [dict(timestamp='1760000000000', open='100', high='103', low='99', close='102')]
        ask = [dict(timestamp='1760000000000', open='100.2', high='103.2', low='99.2', close='102.2')]
        bars = merge_bid_ask_candles(bid, ask)
        self.assertEqual(len(bars), 1)
        self.assertEqual(bars[0]['timestamp'], 1760000000.0)
        self.assertAlmostEqual(bars[0]['bid_open'], 100.0)
        self.assertAlmostEqual(bars[0]['bid_low'], 99.0)
        self.assertAlmostEqual(bars[0]['ask_high'], 103.2)

    def test_partial_merge_keeps_only_matching_timestamps_and_warns_about_dropped_bars(self):
        bid = [
            dict(timestamp='1760000000000', open='100', high='103', low='99', close='102'),
            dict(timestamp='1760003600000', open='101', high='104', low='100', close='103'),
        ]
        ask = [dict(timestamp='1760000000000', open='100.2', high='103.2', low='99.2', close='102.2')]
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter('always')
            bars = merge_bid_ask_candles(bid, ask, allow_partial=True)
        self.assertEqual(len(bars), 1)
        self.assertEqual(bars[0]['timestamp'], 1760000000.0)
        self.assertTrue(any('unmatched BID=1' in str(item.message) for item in caught))

    def test_strict_merge_still_rejects_misaligned_bid_ask_timestamps(self):
        bid = [dict(timestamp='1760000000000', open='100', high='103', low='99', close='102')]
        ask = [dict(timestamp='1760003600000', open='100.2', high='103.2', low='99.2', close='102.2')]
        with self.assertRaisesRegex(ValueError, 'matching timestamps'):
            merge_bid_ask_candles(bid, ask)

    def test_rejects_crossed_candles(self):
        bid = [dict(timestamp='1760000000000', open='101', high='103', low='99', close='102')]
        ask = [dict(timestamp='1760000000000', open='100', high='103.2', low='99.2', close='102.2')]
        with self.assertRaisesRegex(ValueError, 'ask.*bid'):
            merge_bid_ask_candles(bid, ask)


    def test_crossed_quotes_can_only_be_dropped_when_explicitly_requested(self):
        bid = [{'timestamp': 1700000000000, 'open': 1.0, 'high': 1.1,
                'low': 0.9, 'close': 1.0},
               {'timestamp': 1700000900000, 'open': 1.0, 'high': 1.1,
                'low': 0.9, 'close': 1.0}]
        ask = [{'timestamp': 1700000000000, 'open': 1.01, 'high': 1.11,
                'low': 0.91, 'close': 0.99},
               {'timestamp': 1700000900000, 'open': 1.01, 'high': 1.11,
                'low': 0.91, 'close': 1.01}]
        with self.assertRaisesRegex(ValueError, 'crossed quote'):
            merge_bid_ask_candles(bid, ask)
        with self.assertWarnsRegex(RuntimeWarning, 'crossed BID/ASK'):
            merged = merge_bid_ask_candles(
                bid, ask, allow_partial=True, drop_invalid_quotes=True)
            self.assertEqual(len(merged), 1)

    def test_bid_volume_is_preserved_when_available(self):
        from scripts.dukascopy_data import merge_bid_ask_candles
        bid = [{'timestamp': 1700000000000, 'open': 1, 'high': 1.1,
                'low': 0.9, 'close': 1.0, 'volume': 123.0}]
        ask = [{'timestamp': 1700000000000, 'open': 1.01, 'high': 1.11,
                'low': 0.91, 'close': 1.01}]
        merged = merge_bid_ask_candles(bid, ask)
        self.assertEqual(merged[0]['volume'], 123.0)


if __name__ == '__main__':
    unittest.main()
