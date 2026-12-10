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



    def test_low_score_market_updates_numeric_history_without_calling_vision(self):
        state = {"candidate_scores": {}, "markets": {}}
        history = []
        evaluated = []
        saved = []
        deps = SimpleNamespace(
            CHART_AI_AVAILABLE=True,
            logger=SimpleNamespace(info=lambda message: None, warning=lambda message: None),
            TIMEZONE=timezone.utc,
            MARKETS={"DAX": {"symbol": "DAX", "session": "europe"}},
            datetime=datetime,
            pytz=SimpleNamespace(utc=timezone.utc),
            is_session_active=lambda session, info: True,
            load_chart_ai_state=lambda: state,
            get_price_data=lambda *args: ([{"close": 100}], None),
            closed_hourly_ohlcv=lambda data, now: data,
            calculate_base_indicators=lambda data: {"price": 100, "rsi": 50},
            score_trend_candidates=lambda indicators: {"reversal_score": 10, "continuation_score": 12},
            MARKET_ANALYSIS_HISTORY_FILE="history.jsonl",
            _append_jsonl=lambda path, record: history.append((path, record)),
            should_skip_chart_ai_market=lambda current_state, name, hour: False,
            CHART_AI_CANDIDATE_SCORE_THRESHOLD=40,
            MAX_VISION_MARKETS_PER_CYCLE=3,
            _evaluate_vision_forecasts=lambda prices: evaluated.append(prices),
            save_chart_ai_state=lambda value: saved.append(value.copy()),
        )

        run_chart_ai_analysis_cycle(deps)

        self.assertEqual(len(history), 1)
        self.assertEqual(history[0][1]["market"], "DAX")
        self.assertEqual(state["candidate_scores"]["DAX"]["reversal_score"], 10)
        self.assertEqual(evaluated, [{"DAX": 100}])
        self.assertEqual(len(saved), 1)
        self.assertIn("last_run", saved[0])


if __name__ == "__main__":
    unittest.main()
