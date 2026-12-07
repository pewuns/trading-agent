"""Append-only in-memory trade ledger for gross, cost-neutral research.

The ledger records each partial fill as a fraction of original quantity.
It deliberately does not apply spread, commission, slippage or financing.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from math import isfinite


@dataclass(frozen=True)
class TradeSpec:
    trade_id: str
    instrument: str
    strategy_id: str
    strategy_version: str
    direction: str
    entry_time: datetime
    entry_price: float
    stop_price: float
    quantity: float

    def __post_init__(self):
        if not all(isinstance(value, str) and value.strip() for value in (
            self.trade_id, self.instrument, self.strategy_id, self.strategy_version
        )):
            raise ValueError("trade identity fields must be non-empty strings")
        if self.direction not in ("LONG", "SHORT"):
            raise ValueError("direction must be LONG or SHORT")
        if not isinstance(self.entry_time, datetime):
            raise ValueError("entry_time must be a datetime")
        for name in ("entry_price", "stop_price", "quantity"):
            value = float(getattr(self, name))
            if not isfinite(value) or value <= 0:
                raise ValueError(f"{name} must be finite and positive")
        if self.direction == "LONG" and self.stop_price >= self.entry_price:
            raise ValueError("long stop must be below entry")
        if self.direction == "SHORT" and self.stop_price <= self.entry_price:
            raise ValueError("short stop must be above entry")

    @property
    def risk_per_unit(self) -> float:
        return abs(float(self.entry_price) - float(self.stop_price))


class TradeLedger:
    def __init__(self):
        self._trades: dict[str, TradeSpec] = {}
        self._fills: dict[str, list[dict]] = {}

    def open_trade(self, trade: TradeSpec) -> None:
        if not isinstance(trade, TradeSpec):
            raise TypeError("trade must be a TradeSpec")
        if trade.trade_id in self._trades:
            raise ValueError(f"duplicate trade_id: {trade.trade_id}")
        self._trades[trade.trade_id] = trade
        self._fills[trade.trade_id] = []

    def record_fill(self, trade_id: str, *, timestamp: datetime, price: float,
                    fraction: float, reason: str) -> None:
        if trade_id not in self._trades:
            raise KeyError(f"unknown trade_id: {trade_id}")
        trade = self._trades[trade_id]
        if not isinstance(timestamp, datetime) or timestamp < trade.entry_time:
            raise ValueError("fill timestamp must be at or after entry")
        price, fraction = float(price), float(fraction)
        if not isfinite(price) or price <= 0:
            raise ValueError("fill price must be finite and positive")
        if not isfinite(fraction) or not 0 < fraction <= 1:
            raise ValueError("fill fraction must be in (0, 1]")
        if not isinstance(reason, str) or not reason.strip():
            raise ValueError("fill reason must be non-empty")
        fills = self._fills[trade_id]
        if fills and timestamp < fills[-1]["timestamp"]:
            raise ValueError("fills must be chronological")
        already_closed = sum(fill["fraction"] for fill in fills)
        if already_closed + fraction > 1.0 + 1e-12:
            raise ValueError("fills cannot close more than the original position")
        fills.append({
            "timestamp": timestamp, "price": price, "fraction": fraction,
            "reason": reason,
        })

    def trade_result(self, trade_id: str) -> dict:
        if trade_id not in self._trades:
            raise KeyError(f"unknown trade_id: {trade_id}")
        trade = self._trades[trade_id]
        fills = self._fills[trade_id]
        direction_sign = 1.0 if trade.direction == "LONG" else -1.0
        gross_pnl = sum(
            direction_sign * (fill["price"] - trade.entry_price)
            * trade.quantity * fill["fraction"]
            for fill in fills
        )
        initial_risk = trade.risk_per_unit * trade.quantity
        closed_fraction = sum(fill["fraction"] for fill in fills)
        gross_r = gross_pnl / initial_risk
        return {
            "trade_id": trade_id,
            "instrument": trade.instrument,
            "strategy_id": trade.strategy_id,
            "strategy_version": trade.strategy_version,
            "direction": trade.direction,
            "entry_time": trade.entry_time,
            "exit_time": fills[-1]["timestamp"] if fills else None,
            "fill_count": len(fills),
            "closed_fraction": closed_fraction,
            "remaining_fraction": max(0.0, 1.0 - closed_fraction),
            "closed": closed_fraction >= 1.0 - 1e-12,
            "gross_pnl": gross_pnl,
            "gross_r": gross_r,
            "fills": [dict(fill) for fill in fills],
            "cost_mode": "disabled",
            "costs_applied": False,
            "costs_complete": False,
        }

    def closed_trade_results(self) -> list[dict]:
        results = [self.trade_result(trade_id) for trade_id in self._trades]
        return sorted(
            (result for result in results if result["closed"]),
            key=lambda result: (result["exit_time"], result["trade_id"]),
        )


def summarize_closed_trades(ledger: TradeLedger) -> dict:
    """Summarize closed trades only; open trades are excluded from metrics."""
    if not isinstance(ledger, TradeLedger):
        raise TypeError("ledger must be a TradeLedger")
    results = ledger.closed_trade_results()
    returns = [result["gross_r"] for result in results]
    wins = [value for value in returns if value > 0]
    losses = [value for value in returns if value < 0]
    gross_wins, gross_losses = sum(wins), abs(sum(losses))
    infinite_pf = bool(returns) and gross_losses == 0 and gross_wins > 0
    profit_factor = (
        gross_wins / gross_losses if gross_losses > 0 else
        (0.0 if gross_wins == 0 else None)
    )
    equity, peak, max_drawdown = 0.0, 0.0, 0.0
    for value in returns:
        equity += value
        peak = max(peak, equity)
        max_drawdown = max(max_drawdown, peak - equity)
    return {
        "trade_count": len(results),
        "win_rate": (len(wins) / len(returns)) if returns else None,
        "profit_factor": profit_factor,
        "profit_factor_infinite": infinite_pf,
        "expectancy_r": (sum(returns) / len(returns)) if returns else None,
        "average_win_r": (sum(wins) / len(wins)) if wins else None,
        "average_loss_r": (sum(losses) / len(losses)) if losses else None,
        "max_drawdown_r": max_drawdown,
        "gross_winning_r": gross_wins,
        "gross_losing_r": gross_losses,
        "cost_mode": "disabled",
        "costs_applied": False,
        "costs_complete": False,
    }
