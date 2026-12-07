"""Integration coverage for candidate research, paired backtests and promotion.

The tests use deterministic synthetic inputs only. They do not modify or
instantiate any production strategy implementation.
"""
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from experiment_log import ExperimentLog
from multi_strategy_backtest import run_multi_strategy_backtest
from post_backtest_critic import PostBacktestCritic, RejectReviseController
from research_orchestrator import ResearchCandidate, ResearchOrchestrator
from strategies.interface import (
    Direction, ExitAction, ExitDecision, MarketSnapshot, PositionPlan,
    StrategySignal,
)
from strategy_archive import StrategyArchive
from strategy_promotion import evaluate_challenger_promotion


def _bar(index):
    price = 100.0
    return {
        "timestamp": datetime(2026, 1, 5, tzinfo=timezone.utc).timestamp() + index * 3600,
        "bid_open": price - 0.1, "bid_high": price + 1.0,
        "bid_low": price - 0.2, "bid_close": price,
        "ask_open": price + 0.1, "ask_high": price + 1.2,
        "ask_low": price, "ask_close": price + 0.2,
    }


class _DeterministicStrategy:
    def __init__(self, strategy_id, stop_distance):
        self.strategy_id = strategy_id
        self.stop_distance = stop_distance

    def generate_signal(self, snapshot, context):
        if not snapshot.context.get("signal"):
            return None
        return StrategySignal(
            snapshot.instrument, self.strategy_id, snapshot.timestamp,
            Direction.LONG, 0.8, snapshot.price,
            PositionPlan(snapshot.price - self.stop_distance, snapshot.price + 0.5,
                         context.risk_fraction, 1),
        )

    def manage_position(self, position, snapshot, context):
        return ExitDecision(ExitAction.HOLD, "integration_test")


class _SingleCandidateBuilder:
    def build_initial(self, *, instrument, hypothesis_id, context):
        return ResearchCandidate("candidate", "1.0.0", {"target_offset": 2.0})

    def revise(self, *, previous_candidate, feedback, attempt_number):
        raise AssertionError("a passing candidate must not be revised")


class StrategyLifecycleIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.log = ExperimentLog(root / "experiments")
        self.archive = StrategyArchive(root / "archive")
        self.controller = RejectReviseController(
            experiment_log=self.log,
            critic=PostBacktestCritic(),
        )
        self.bars = [_bar(i) for i in range(24)]
        self.profile = {
            "commission_bps_per_side": 0.0,
            "financing_daily_pct": {"long": 0.0, "short": 0.0},
            "spread_is_broker_actual": False,
            "quote_source": "synthetic BID/ASK; costs disabled",
        }

    def tearDown(self):
        self.tmp.cleanup()

    def _snapshots(self, index):
        bar = self.bars[index]
        timestamp = datetime.fromtimestamp(bar["timestamp"] + 3600, timezone.utc)
        midpoint = (bar["bid_close"] + bar["ask_close"]) / 2
        return MarketSnapshot(
            "DAX", timestamp, "1h", midpoint,
            indicators={"open": midpoint, "high": midpoint + 0.5,
                        "low": midpoint - 0.5, "close": midpoint},
            context={"signal": index in (0, 3, 6, 9, 12, 15, 18)},
        )

    def test_candidate_research_and_paired_backtest_feed_promotion_gate(self):
        # Stage 1: the bounded research loop archives and logs an immutable
        # candidate configuration; the evaluator returns validation metrics.
        orchestrator = ResearchOrchestrator(
            builder=_SingleCandidateBuilder(),
            evaluator=lambda candidate: {
                "expectancy_r": 0.2, "profit_factor": 1.2,
                "max_drawdown_r": 2.0, "wfe": 0.8,
                "wfe_pass_ratio": 0.75, "positive_fold_ratio": 0.75,
                # This is a validation fixture for the critic only; the OOS
                # execution below explicitly remains cost-disabled/incomplete.
                "costs_complete": True,
            },
            controller=self.controller,
            archive=self.archive,
        )
        research = orchestrator.run_hypothesis(
            instrument="DAX", hypothesis_id="integration-hypothesis",
            dataset_fingerprint="sha256:" + "a" * 64,
            source_revision="integration-test-revision",
            context={"synthetic_fixture": True},
            data_split="validation",
        )
        self.assertEqual(research["action"], "PASS")
        self.assertEqual(len(self.log.list_trials("DAX")), 1)
        self.assertEqual(len(self.archive.list_versions("DAX")), 1)

        # Stage 2: incumbent and challenger are run on the same OOS bar
        # windows, same snapshots, same cost profile and same execution rules.
        paired_folds = []
        windows = [(0, 4), (4, 8), (8, 12), (12, 16), (16, 20)]
        for fold_number, (start, stop) in enumerate(windows, 1):
            run = run_multi_strategy_backtest(
                self.bars, "DAX",
                [_DeterministicStrategy("incumbent", 2.0),
                 _DeterministicStrategy("candidate", 0.5)],
                self._snapshots, self.profile,
                start_index=start, stop_index=stop,
                execution_options={
                    "cost_mode": "disabled", "slippage_bps_per_side": 0.0,
                    "eod_close": False, "weekend_close": False,
                },
            )
            self.assertEqual(run["shared_data"]["start_index"], start)
            self.assertEqual(run["shared_data"]["stop_index"], stop)
            incumbent = run["strategies"]["incumbent"]
            challenger = run["strategies"]["candidate"]
            # The runner has applied identical input and execution settings.
            self.assertEqual(incumbent["cost_assumptions"], challenger["cost_assumptions"])
            # Promotion inputs must come from the actual simulated trades,
            # never from hand-authored expectancy/drawdown fixtures.
            def measured_metrics(strategy_result):
                trades = strategy_result["trades"]
                self.assertGreater(len(trades), 0, "each OOS fold must produce real trades")
                realized_r = [float(trade["net_r"]) for trade in trades]
                self.assertTrue(all(value == value for value in realized_r))
                return {
                    "expectancy_r": sum(realized_r) / len(realized_r),
                    "max_drawdown_r": float(strategy_result["max_drawdown_r"]),
                    "n_trades": int(strategy_result["n_trades"]),
                }

            paired_folds.append({
                "fold": fold_number, "oos_start": start, "oos_end": stop,
                "incumbent": measured_metrics(incumbent),
                "challenger": measured_metrics(challenger),
            })

        # Stage 3: promotion is a separate, research-only statistical gate.
        decision = evaluate_challenger_promotion(
            incumbent_id="incumbent",
            challenger_id="candidate",
            folds=paired_folds,
            cost_mode="disabled",
            min_challenger_trades=1,
        )
        self.assertEqual(decision["decision"], "PROMOTE_RESEARCH")
        self.assertGreater(
            decision["mean_paired_expectancy_delta_r"], 0,
            "challenger advantage must be derived from the backtest results",
        )
        self.assertEqual(
            decision["challenger_trades"],
            sum(row["challenger"]["n_trades"] for row in paired_folds),
        )
        self.assertFalse(decision["costs_applied"])
        self.assertFalse(decision["costs_complete"])
        self.assertFalse(decision["deployment_eligible"])
        self.assertTrue(decision["requires_untouched_holdout_and_explicit_approval"])

    def test_failed_promotion_keeps_incumbent_and_does_not_change_archive(self):
        before = self.archive.list_versions("DAX")
        folds = [{
            "fold": i, "oos_start": i * 100, "oos_end": i * 100 + 80,
            "incumbent": {"expectancy_r": 0.1, "max_drawdown_r": 2, "n_trades": 10},
            "challenger": {"expectancy_r": 0.01, "max_drawdown_r": 2, "n_trades": 10},
        } for i in range(5)]
        decision = evaluate_challenger_promotion(
            incumbent_id="incumbent", challenger_id="challenger",
            folds=folds, min_challenger_trades=1,
        )
        self.assertEqual(decision["decision"], "KEEP_INCUMBENT")
        self.assertEqual(self.archive.list_versions("DAX"), before)
        self.assertFalse(decision["deployment_eligible"])


if __name__ == "__main__":
    unittest.main()
