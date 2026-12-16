import unittest
from datetime import datetime, timedelta, timezone

from strategies.interface import (
    Direction, ExitAction, MarketSnapshot, PositionState, Strategy,
    StrategyContext,
)
from strategies.strategy_04_mtf_confluence_v2 import MTFConfluenceV2Strategy


NOW = datetime(2026, 12, 16, 10, 0, tzinfo=timezone.utc)


def make_snapshot(*, direction="LONG", regime="TREND", adx=28.0,
                  h1_distance=0.5, m15_lows=None, m15_highs=None,
                  timeframes=None, entry_opens=None, entry_closes=None):
    if direction == "LONG":
        default_frames = {
            "1d": {"trend": "UP", "price": 105, "ema20": 104, "ema50": 102, "ema200": 98, "rsi": 60, "atr": 3},
            "4h": {"trend": "UP", "price": 103, "ema20": 102, "ema50": 100, "ema200": 95, "rsi": 59, "atr": 2},
            "1h": {"trend": "UP", "price": 100.0 + h1_distance, "ema20": 100.0, "ema50": 99.0, "ema200": 95, "rsi": 55, "atr": 2.0},
            "15m": {"trend": "UP", "price": 101.1, "ema20": 100.8, "ema50": 100.0, "ema200": 98, "rsi": 55, "atr": 1.0,
                    "highs": [101.2, 101.3, 101.2, 101.4, 101.3],
                    "lows": m15_lows or [100.2, 100.3, 100.1, 100.0, 100.2]},
        }
        opens = entry_opens or [101.0, 100.8]
        closes = entry_closes or [100.8, 101.1]
        price = 101.1
    else:
        default_frames = {
            "1d": {"trend": "DOWN", "price": 95, "ema20": 96, "ema50": 98, "ema200": 102, "rsi": 40, "atr": 3},
            "4h": {"trend": "DOWN", "price": 97, "ema20": 98, "ema50": 100, "ema200": 105, "rsi": 41, "atr": 2},
            "1h": {"trend": "DOWN", "price": 99.5, "ema20": 100.0, "ema50": 101.0, "ema200": 105, "rsi": 45, "atr": 2.0},
            "15m": {"trend": "DOWN", "price": 98.9, "ema20": 100.2, "ema50": 101.0, "ema200": 104, "rsi": 45, "atr": 1.0,
                    "highs": m15_highs or [99.5, 99.4, 99.6, 99.7, 99.5],
                    "lows": [98.6, 98.7, 98.5, 98.4, 98.6]},
        }
        opens = entry_opens or [98.8, 99.0]
        closes = entry_closes or [99.0, 98.9]
        price = 98.9
    return MarketSnapshot(
        instrument="DAX", timestamp=NOW, timeframe="15m", price=price,
        indicators={"atr": 1.0},
        context={
            "regime": regime, "regime_strength": adx,
            "timeframes": timeframes or default_frames,
            "entry_opens": opens, "entry_closes": closes,
        },
    )


def make_context(**overrides):
    params = {
        "spread_round_trip_abs": 0.10,
        "commission_round_trip_abs": 0.02,
        "slippage_round_trip_abs": 0.03,
        "financing_horizon_abs": 0.01,
        "fx_conversion_rate": 1.0,
        "spread_source": "observed_bid_ask",
        "cost_model_source": "verified_broker_schedule",
        "costs_verified": True,
    }
    params.update(overrides)
    return StrategyContext(parameters=params, risk_fraction=0.01)


class Strategy04Tests(unittest.TestCase):
    def setUp(self):
        self.strategy = MTFConfluenceV2Strategy()
        self.context = make_context()

    def test_strategy_04_implements_shared_contract_and_emits_valid_long(self):
        self.assertIsInstance(self.strategy, Strategy)
        result = self.strategy.evaluate(make_snapshot(), self.context)
        self.assertIsNotNone(result.signal)
        self.assertEqual(self.strategy.strategy_number, 4)
        self.assertEqual(result.signal.strategy_id, "mtf_confluence_v2")
        self.assertEqual(result.signal.direction, Direction.LONG)
        self.assertGreater(result.signal.position_plan.take_profit, result.signal.entry)
        self.assertLess(result.signal.position_plan.stop_loss, result.signal.entry)
        self.assertEqual(result.signal.position_plan.max_holding_bars, 48)
        self.assertEqual(result.signal.metadata["confidence_semantics"], "ranking_score_not_probability")
        self.assertAlmostEqual(result.signal.confidence, 0.70 + 0.05 * (1 - 0.25 / 0.75) + 0.05 * (6 / 20))

    def test_emits_short_when_all_timeframe_groups_and_trigger_align(self):
        result = self.strategy.evaluate(make_snapshot(direction="SHORT"), self.context)
        self.assertIsNotNone(result.signal)
        self.assertEqual(result.signal.direction, Direction.SHORT)
        self.assertLess(result.signal.position_plan.take_profit, result.signal.entry)
        self.assertGreater(result.signal.position_plan.stop_loss, result.signal.entry)

    def test_rejects_range_and_ambiguous_regime(self):
        for regime, adx in (("RANGE", 30.0), ("TREND", 20.0), ("TREND", None)):
            with self.subTest(regime=regime, adx=adx):
                result = self.strategy.evaluate(make_snapshot(regime=regime, adx=adx), self.context)
                self.assertIsNone(result.signal)
                self.assertEqual(result.rejection_stage, "regime")

    def test_rejects_missing_or_disagreeing_direction_group(self):
        frames = make_snapshot().context["timeframes"]
        disagree = {**frames, "4h": {**frames["4h"], "trend": "DOWN"}}
        result = self.strategy.evaluate(make_snapshot(timeframes=disagree), self.context)
        self.assertEqual(result.rejection_stage, "direction")
        missing = {key: value for key, value in frames.items() if key != "1d"}
        result = self.strategy.evaluate(make_snapshot(timeframes=missing), self.context)
        self.assertEqual(result.rejection_stage, "direction")

    def test_d1_and_h4_count_as_one_group_not_two_independent_votes(self):
        frames = make_snapshot().context["timeframes"]
        frames = {**frames, "1h": {**frames["1h"], "trend": "SIDEWAYS"}}
        result = self.strategy.evaluate(make_snapshot(timeframes=frames), self.context)
        self.assertIsNone(result.signal)
        self.assertEqual(result.rejection_stage, "direction")

    def test_rejects_h1_setup_when_pullback_is_too_extended(self):
        result = self.strategy.evaluate(make_snapshot(h1_distance=2.0), self.context)
        self.assertIsNone(result.signal)
        self.assertEqual(result.rejection_stage, "setup")

    def test_rejects_incomplete_m15_trigger(self):
        result = self.strategy.evaluate(
            make_snapshot(entry_opens=[101.0], entry_closes=[100.8]), self.context
        )
        self.assertIsNone(result.signal)
        self.assertEqual(result.rejection_stage, "trigger")

    def test_rejects_missing_costs_and_unverified_costs(self):
        missing = make_context()
        params = dict(missing.parameters)
        params.pop("commission_round_trip_abs")
        result = self.strategy.evaluate(make_snapshot(), StrategyContext(parameters=params))
        self.assertEqual(result.rejection_stage, "risk_validation")
        result = self.strategy.evaluate(
            make_snapshot(), make_context(costs_verified=False)
        )
        self.assertEqual(result.rejection_stage, "risk_validation")

    def test_rejects_invalid_cost_values_and_missing_provenance(self):
        for overrides in (
            {"spread_round_trip_abs": 0.0},
            {"slippage_round_trip_abs": -0.1},
            {"financing_horizon_abs": float("nan")},
            {"fx_conversion_rate": 0.0},
            {"cost_model_source": None},
        ):
            with self.subTest(overrides=overrides):
                result = self.strategy.evaluate(make_snapshot(), make_context(**overrides))
                self.assertEqual(result.rejection_stage, "risk_validation")

    def test_rejects_costs_that_reduce_net_reward_risk_below_1_5(self):
        result = self.strategy.evaluate(
            make_snapshot(),
            make_context(commission_round_trip_abs=0.2,
                         slippage_round_trip_abs=0.2,
                         financing_horizon_abs=0.2),
        )
        self.assertIsNone(result.signal)
        self.assertEqual(result.rejection_stage, "risk_validation")

    def test_rejects_structural_stop_outside_atr_bounds(self):
        too_wide = self.strategy.evaluate(
            make_snapshot(m15_lows=[97.0, 97.1, 97.2, 97.0, 97.1]), self.context
        )
        self.assertEqual(too_wide.rejection_stage, "risk_validation")
        too_tight = self.strategy.evaluate(
            make_snapshot(m15_lows=[100.8, 100.9, 100.8, 100.9, 100.8]), self.context
        )
        self.assertEqual(too_tight.rejection_stage, "risk_validation")

    def test_news_macro_and_ai_metadata_do_not_change_the_decision(self):
        baseline = self.strategy.evaluate(make_snapshot(), self.context)
        snapshot = make_snapshot()
        context = dict(snapshot.context)
        context.update({
            "news_analysis": {"sentiment": -1.0, "impact": "high"},
            "macro_analysis": {"sentiment": 1.0, "impact": "high"},
            "chart_ai_analysis": {"prediction_30min": "down", "confidence": 1.0},
        })
        auxiliary = MarketSnapshot(
            instrument=snapshot.instrument, timestamp=snapshot.timestamp,
            timeframe=snapshot.timeframe, price=snapshot.price,
            indicators=snapshot.indicators, features=snapshot.features, context=context,
        )
        result = self.strategy.evaluate(auxiliary, self.context)
        self.assertEqual(result.signal, baseline.signal)

    def test_same_inputs_produce_identical_evaluation(self):
        first = self.strategy.evaluate(make_snapshot(), self.context)
        second = self.strategy.evaluate(make_snapshot(), self.context)
        self.assertEqual(first, second)

    def test_registry_exposes_candidate_without_changing_live_assignments(self):
        import agent

        self.assertEqual(set(agent.STRATEGY_ASSIGNMENTS.values()), {"current_mtf_v1"})
        candidate = agent.STRATEGY_REGISTRY.resolve_by_id("DAX", "mtf_confluence_v2")
        self.assertEqual(candidate.strategy_number, 4)
        self.assertEqual(agent.STRATEGY_REGISTRY.strategy_id_for("DAX"), "current_mtf_v1")

    def test_position_manager_closes_after_48_completed_bars(self):
        position = PositionState(
            instrument="DAX", strategy_id="mtf_confluence_v2",
            direction=Direction.LONG, entry=101.1, stop_loss=99.8,
            take_profit=103.7, opened_at=NOW - timedelta(hours=12),
            bars_held=47,
        )
        snapshot = MarketSnapshot(
            instrument="DAX", timestamp=NOW, timeframe="15m", price=101.1,
            indicators={"open": 101.0, "high": 101.2, "low": 100.9, "close": 101.1},
        )
        decision = self.strategy.manage_position(position, snapshot, self.context)
        self.assertEqual(decision.action, ExitAction.CLOSE)
        self.assertEqual(decision.reason, "max_holding_bars")


if __name__ == "__main__":
    unittest.main()
