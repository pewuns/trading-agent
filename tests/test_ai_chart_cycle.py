import unittest
from datetime import datetime, timezone
from types import SimpleNamespace

from ai.chart_cycle import run_chart_ai_analysis_cycle


class ChartAICycleOrchestrationTests(unittest.TestCase):
    def test_unavailable_chart_analysis_exits_before_loading_state(self):
        deps = SimpleNamespace(
            CHART_AI_AVAILABLE=False,
            logger=SimpleNamespace(warning=lambda message: None),
        )

        self.assertIsNone(run_chart_ai_analysis_cycle(deps))

    def test_inactive_markets_persist_completed_cycle_state(self):
        state = {"candidate_scores": {}, "markets": {}}
        saved = []
        evaluated = []
        deps = SimpleNamespace(
            CHART_AI_AVAILABLE=True,
            logger=SimpleNamespace(info=lambda message: None, warning=lambda message: None),
            TIMEZONE=timezone.utc,
            MARKETS={"DAX": {"symbol": "DAX", "session": "europe"}},
            datetime=datetime,
            pytz=SimpleNamespace(utc=timezone.utc),
            is_session_active=lambda session, info: False,
            load_chart_ai_state=lambda: state,
            _evaluate_vision_forecasts=lambda prices: evaluated.append(prices),
            save_chart_ai_state=lambda value: saved.append(value.copy()),
        )

        run_chart_ai_analysis_cycle(deps)

        self.assertEqual(len(saved), 1)
        self.assertIn("last_run", saved[0])
        self.assertEqual(evaluated, [{}])


if __name__ == "__main__":
    unittest.main()
