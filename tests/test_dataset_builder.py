import unittest

from dataset_builder import build_controlled_dataset


class ControlledDatasetTests(unittest.TestCase):
    def test_builds_sample_only_from_closed_record_with_point_in_time_features(self):
        history = {
            'BTC_LONG': {
                'name': 'BTC', 'direction': 'LONG', 'entry': 100.0,
                'timestamp': '2026-01-01T10:00:00+00:00',
                'closed_at': '2026-01-01T11:00:00+00:00',
                'status': 'closed', 'outcome': 'win', 'r_multiple': 1.2,
                'features': {'rsi': 0.4, 'support_distance_atr': 0.8,
                            'support_strength': 75.0, 'support_touch_count': 3},
                'price_behavior': 'rejection_support',
                'support': 98.0, 'resistance': 105.0, 'spread_value': 0.01,
            }
        }
        rows, audit = build_controlled_dataset(history, [], [])
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row['market'], 'BTC')
        self.assertEqual(row['features'], {'rsi': 0.4, 'support_distance_atr': 0.8,
                                               'support_strength': 75.0, 'support_touch_count': 3})
        self.assertEqual(row['support_resistance']['support_price'], 98.0)
        self.assertEqual(row['support_resistance']['resistance_price'], 105.0)
        self.assertEqual(row['support_resistance']['support_distance_atr'], 0.8)
        self.assertEqual(row['support_resistance']['support_strength'], 75.0)
        self.assertEqual(row['support_resistance']['support_touch_count'], 3)
        self.assertEqual(row['support_resistance']['price_behavior'], 'rejection_support')
        self.assertFalse(row['costs']['fully_verified'])
        self.assertFalse(row['quality']['training_eligible'])
        self.assertEqual(audit['accepted_rows'], 1)

    def test_excludes_open_records_and_resolved_records_without_features(self):
        history = {
            'open': {'name': 'BTC', 'direction': 'LONG', 'status': 'open',
                     'timestamp': '2026-01-01T10:00:00+00:00', 'features': {'rsi': 0.2}},
            'no_features': {'name': 'ETH', 'direction': 'SHORT', 'status': 'closed',
                            'timestamp': '2026-01-01T10:00:00+00:00',
                            'closed_at': '2026-01-01T11:00:00+00:00',
                            'outcome': 'loss', 'r_multiple': -1.0, 'features': {}},
        }
        rows, audit = build_controlled_dataset(history, [], [])
        self.assertEqual(rows, [])
        self.assertEqual(audit['excluded']['not_closed'], 1)
        self.assertEqual(audit['excluded']['missing_features'], 1)

    def test_rejects_future_feature_timestamp_and_duplicate_signal(self):
        record = {
            'name': 'BTC', 'direction': 'LONG', 'status': 'closed',
            'timestamp': '2026-01-01T12:00:00+00:00',
            'closed_at': '2026-01-01T11:00:00+00:00',
            'outcome': 'win', 'r_multiple': 1.0, 'features': {'rsi': 0.3},
        }
        rows, audit = build_controlled_dataset({'a': record, 'b': record}, [], [])
        self.assertEqual(len(rows), 0)
        self.assertEqual(audit['excluded']['invalid_time_order'], 2)

    def test_rejects_outcome_and_r_sign_conflict(self):
        history = {'bad': {
            'name': 'BTC', 'direction': 'LONG', 'status': 'closed',
            'timestamp': '2026-01-01T10:00:00+00:00',
            'closed_at': '2026-01-01T11:00:00+00:00',
            'outcome': 'win', 'r_multiple': -1.0, 'features': {'rsi': 0.2},
        }}
        rows, audit = build_controlled_dataset(history, [], [])
        self.assertEqual(rows, [])
        self.assertEqual(audit['excluded']['outcome_r_sign_conflict'], 1)

    def test_training_eligibility_requires_verified_spread_and_all_broker_costs(self):
        base = {
            'name': 'BTC', 'direction': 'LONG', 'status': 'closed',
            'timestamp': '2026-01-01T10:00:00+00:00',
            'closed_at': '2026-01-01T11:00:00+00:00',
            'outcome': 'win', 'r_multiple': 0.6, 'net_r': 0.5,
            'features': {'rsi': 0.2}, 'spread_value': 0.01,
            'commission': 0.001, 'slippage': 0.002, 'financing': 0.0,
            'costs_verified': True,
        }
        rows, _ = build_controlled_dataset({'a': base}, [], [])
        self.assertFalse(rows[0]['quality']['training_eligible'])
        complete = dict(base, spread_verified=True)
        rows, _ = build_controlled_dataset({'a': complete}, [], [])
        self.assertTrue(rows[0]['quality']['training_eligible'])
        self.assertEqual(rows[0]['directional_target'], True)

    def test_ignores_unlinked_shadow_summaries_instead_of_guessing_join(self):
        shadow = [{'signal_key': 'BTC_LONG', 'timestamp': '2026-01-01T11:00:00+00:00',
                   'outcome': 'win', 'r_multiple': 1.0}]
        rows, audit = build_controlled_dataset({}, shadow, [])
        self.assertEqual(rows, [])
        self.assertEqual(audit['excluded']['missing_features'], 1)


if __name__ == '__main__':
    unittest.main()
