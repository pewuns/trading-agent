import unittest
from research_registry_utils import instrument_slug


class ResearchRegistryInstrumentSlugTests(unittest.TestCase):
    def test_supported_market_labels_map_to_safe_stable_path_keys(self):
        self.assertEqual(instrument_slug('EUR/USD'), 'EUR_USD')
        self.assertEqual(instrument_slug('S&P500'), 'S_AND_P500')
        self.assertEqual(instrument_slug('BITCOIN'), 'BITCOIN')


if __name__ == '__main__':
    unittest.main()
