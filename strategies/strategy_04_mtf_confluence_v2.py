"""Strategy 04: deterministic, cost-gated multi-timeframe confluence candidate."""

from __future__ import annotations

from math import isfinite
from typing import Mapping

from strategies.interface import (
    Direction, ExitAction, ExitDecision, MarketSnapshot, PositionPlan,
    PositionState, StrategyContext, StrategyEvaluation, StrategySignal,
)


class MTFConfluenceV2Strategy:
    """Trend continuation candidate using independent MTF groups and closed M15 triggers.

    The returned confidence is a deterministic ranking score, not a calibrated
    probability. The strategy is deliberately fail-closed when full round-trip
    cost inputs are missing or unverified.
    """

    strategy_number = 4
    strategy_id = "mtf_confluence_v2"

    def __init__(self, *, max_holding_bars=48):
        self.max_holding_bars = int(max_holding_bars)
        if self.max_holding_bars < 1:
            raise ValueError("max_holding_bars must be positive")

    @staticmethod
    def _number(values: Mapping, key: str):
        raw = values.get(key)
        if raw is None or isinstance(raw, bool):
            return None
        try:
            number = float(raw)
        except (TypeError, ValueError):
            return None
        return number if isfinite(number) else None

    @staticmethod
    def _reject(stage, reason, diagnostics=None):
        details = {"strategy_id": MTFConfluenceV2Strategy.strategy_id}
        if diagnostics:
            details.update(diagnostics)
        return StrategyEvaluation(
            signal=None,
            diagnostics=details,
            rejection_stage=stage,
            rejection_reason=reason,
        )

    def evaluate(
        self, snapshot: MarketSnapshot, context: StrategyContext
    ) -> StrategyEvaluation:
        inputs = snapshot.context
        regime = str(inputs.get("regime") or "UNKNOWN").upper()
        adx = self._number(inputs, "regime_strength")
        if regime != "TREND" or adx is None or adx < 22.0:
            return self._reject(
                "regime", "trend_regime_not_confirmed",
                {"regime": regime, "regime_strength": adx},
            )

        frames = inputs.get("timeframes")
        if not isinstance(frames, Mapping):
            return self._reject("direction", "missing_timeframe_inputs")
        required_frames = ("1d", "4h", "1h", "15m")
        if any(not isinstance(frames.get(name), Mapping) for name in required_frames):
            return self._reject("direction", "missing_timeframe_inputs")

        d1_trend = str(frames["1d"].get("trend") or "UNKNOWN").upper()
        h4_trend = str(frames["4h"].get("trend") or "UNKNOWN").upper()
        h1_trend = str(frames["1h"].get("trend") or "UNKNOWN").upper()
        if d1_trend not in ("UP", "DOWN") or h4_trend != d1_trend:
            return self._reject(
                "direction", "higher_timeframe_group_not_aligned",
                {"d1_trend": d1_trend, "h4_trend": h4_trend},
            )
        if h1_trend != d1_trend:
            return self._reject(
                "direction", "execution_timeframe_group_not_aligned",
                {"higher_timeframe_direction": d1_trend, "h1_trend": h1_trend},
            )
        direction = Direction.LONG if d1_trend == "UP" else Direction.SHORT

        h1 = frames["1h"]
        h1_price = self._number(h1, "price")
        h1_ema20 = self._number(h1, "ema20")
        h1_ema50 = self._number(h1, "ema50")
        h1_atr = self._number(h1, "atr")
        if any(value is None for value in (h1_price, h1_ema20, h1_ema50, h1_atr)) or h1_atr <= 0:
            return self._reject("setup", "incomplete_h1_setup_inputs")
        h1_distance_atr = abs(h1_price - h1_ema20) / h1_atr
        if direction == Direction.LONG:
            setup_valid = h1_ema20 > h1_ema50 and h1_price >= h1_ema50
        else:
            setup_valid = h1_ema20 < h1_ema50 and h1_price <= h1_ema50
        if not setup_valid or h1_distance_atr > 0.75:
            return self._reject(
                "setup", "h1_pullback_setup_not_valid",
                {"h1_pullback_distance_atr": h1_distance_atr},
            )

        m15 = frames["15m"]
        m15_ema20 = self._number(m15, "ema20")
        m15_atr = self._number(m15, "atr")
        opens = inputs.get("entry_opens") or ()
        closes = inputs.get("entry_closes") or ()
        if m15_ema20 is None or m15_atr is None or m15_atr <= 0 or len(opens) < 2 or len(closes) < 2:
            return self._reject("trigger", "incomplete_closed_m15_trigger_inputs")
        try:
            previous_open, latest_open = float(opens[-2]), float(opens[-1])
            previous_close, latest_close = float(closes[-2]), float(closes[-1])
        except (TypeError, ValueError, IndexError):
            return self._reject("trigger", "invalid_closed_m15_trigger_inputs")
        if not all(isfinite(value) for value in (
            previous_open, latest_open, previous_close, latest_close,
        )):
            return self._reject("trigger", "invalid_closed_m15_trigger_inputs")
        if latest_close != snapshot.price:
            return self._reject("trigger", "snapshot_price_not_latest_closed_m15_close")

        if direction == Direction.LONG:
            trigger_valid = (
                previous_close < previous_open
                and latest_close > latest_open
                and latest_close > previous_close
                and latest_close > m15_ema20
            )
        else:
            trigger_valid = (
                previous_close > previous_open
                and latest_close < latest_open
                and latest_close < previous_close
                and latest_close < m15_ema20
            )
        if not trigger_valid:
            return self._reject("trigger", "closed_m15_reversal_trigger_not_confirmed")

        highs = m15.get("highs") or inputs.get("entry_highs") or ()
        lows = m15.get("lows") or inputs.get("entry_lows") or ()
        if len(highs) < 5 or len(lows) < 5:
            return self._reject("risk_validation", "incomplete_m15_swing_structure")
        try:
            recent_highs = [float(value) for value in highs[-5:]]
            recent_lows = [float(value) for value in lows[-5:]]
        except (TypeError, ValueError):
            return self._reject("risk_validation", "invalid_m15_swing_structure")
        if not all(isfinite(value) and value > 0 for value in recent_highs + recent_lows):
            return self._reject("risk_validation", "invalid_m15_swing_structure")

        if direction == Direction.LONG:
            stop_loss = min(recent_lows) - 0.20 * m15_atr
            stop_distance = snapshot.price - stop_loss
        else:
            stop_loss = max(recent_highs) + 0.20 * m15_atr
            stop_distance = stop_loss - snapshot.price
        stop_distance_atr = stop_distance / m15_atr
        if not 0.80 <= stop_distance_atr <= 2.50:
            return self._reject(
                "risk_validation", "structural_stop_outside_atr_bounds",
                {"stop_distance_atr": stop_distance_atr},
            )

        parameters = context.parameters
        cost_fields = (
            "spread_round_trip_abs", "commission_round_trip_abs",
            "slippage_round_trip_abs", "financing_horizon_abs",
            "fx_conversion_rate",
        )
        costs = {key: self._number(parameters, key) for key in cost_fields}
        if (
            any(value is None for value in costs.values())
            or costs["spread_round_trip_abs"] <= 0
            or any(costs[key] < 0 for key in (
                "commission_round_trip_abs", "slippage_round_trip_abs",
                "financing_horizon_abs",
            ))
            or costs["fx_conversion_rate"] <= 0
            or parameters.get("costs_verified") is not True
            or not str(parameters.get("spread_source") or "").strip()
            or not str(parameters.get("cost_model_source") or "").strip()
        ):
            return self._reject("risk_validation", "missing_invalid_or_unverified_cost_inputs")

        total_cost_quote = sum(costs[key] for key in (
            "spread_round_trip_abs", "commission_round_trip_abs",
            "slippage_round_trip_abs", "financing_horizon_abs",
        ))
        fx_rate = costs["fx_conversion_rate"]
        total_cost_account = total_cost_quote * fx_rate
        target_distance = 2.0 * stop_distance
        net_reward_account = (target_distance * fx_rate) - total_cost_account
        risk_account = stop_distance * fx_rate
        net_reward_risk = net_reward_account / risk_account if risk_account > 0 else float("-inf")
        if not isfinite(net_reward_risk) or net_reward_risk < 1.50:
            return self._reject(
                "risk_validation", "net_reward_risk_below_minimum",
                {"net_reward_risk": net_reward_risk, "total_cost_account": total_cost_account},
            )

        if direction == Direction.LONG:
            take_profit = snapshot.price + target_distance
        else:
            take_profit = snapshot.price - target_distance

        pullback_quality = max(0.0, 1.0 - h1_distance_atr / 0.75)
        regime_quality = min(1.0, max(0.0, (adx - 22.0) / 20.0))
        ranking_score = min(0.90, 0.70 + 0.05 * pullback_quality + 0.05 * regime_quality)
        signal = StrategySignal(
            instrument=snapshot.instrument,
            strategy_id=self.strategy_id,
            timestamp=snapshot.timestamp,
            direction=direction,
            confidence=ranking_score,
            entry=snapshot.price,
            position_plan=PositionPlan(
                stop_loss=stop_loss,
                take_profit=take_profit,
                risk_fraction=context.risk_fraction,
                max_holding_bars=self.max_holding_bars,
            ),
            metadata={
                "strategy_number": self.strategy_number,
                "regime": regime,
                "regime_strength_adx": adx,
                "direction_groups": {
                    "higher_timeframe": d1_trend,
                    "execution": h1_trend,
                    "independent_confirmations": 2,
                },
                "h1_pullback_distance_atr": h1_distance_atr,
                "m15_atr": m15_atr,
                "stop_distance_atr": stop_distance_atr,
                "gross_reward_risk": 2.0,
                "net_reward_risk": net_reward_risk,
                "costs_quote_currency": total_cost_quote,
                "costs_account_currency": total_cost_account,
                "fx_conversion_rate": fx_rate,
                "spread_source": parameters["spread_source"],
                "cost_model_source": parameters["cost_model_source"],
                "costs_verified": True,
                "confidence_semantics": "ranking_score_not_probability",
            },
        )
        return StrategyEvaluation(
            signal=signal,
            diagnostics=dict(signal.metadata),
        )

    def generate_signal(
        self, snapshot: MarketSnapshot, context: StrategyContext
    ) -> StrategySignal | None:
        return self.evaluate(snapshot, context).signal

    def manage_position(
        self,
        position: PositionState,
        snapshot: MarketSnapshot,
        context: StrategyContext,
    ) -> ExitDecision:
        if position.bars_held + 1 >= self.max_holding_bars:
            return ExitDecision(ExitAction.CLOSE, "max_holding_bars")
        return ExitDecision(ExitAction.HOLD, "mtf_confluence_conditions_intact")
