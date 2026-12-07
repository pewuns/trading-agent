import unittest
from datetime import datetime, timezone, timedelta

from pine_ledger import TradeSpec, TradeLedger, summarize_closed_trades


class PineTradeLedgerTests(unittest.TestCase):
    def setUp(self):
        self.start = datetime(2026, 1, 1, tzinfo=timezone.utc)

    def test_partial_fills_accumulate_realized_pnl_and_r(self):
        trade = TradeSpec(
            trade_id="t1", instrument="EURUSD", strategy_id="s1",
            strategy_version="v1", direction="LONG", entry_time=self.start,
            entry_price=100, stop_price=95, quantity=2,
        )
        ledger = TradeLedger()
        ledger.open_trade(trade)
        ledger.record_fill("t1", timestamp=self.start + timedelta(hours=1),
                           price=105, fraction=0.5, reason="partial_take_profit")
        ledger.record_fill("t1", timestamp=self.start + timedelta(hours=2),
                           price=100, fraction=0.5, reason="break_even")
        result = ledger.trade_result("t1")
        self.assertTrue(result["closed"])
        self.assertEqual(result["remaining_fraction"], 0.0)
        self.assertAlmostEqual(result["gross_pnl"], 5.0)
        self.assertAlmostEqual(result["gross_r"], 0.5)

    def test_short_pnl_is_mirrored(self):
        trade = TradeSpec(
            trade_id="s1", instrument="EURUSD", strategy_id="s1",
            strategy_version="v1", direction="SHORT", entry_time=self.start,
            entry_price=100, stop_price=105, quantity=1,
        )
        ledger = TradeLedger()
        ledger.open_trade(trade)
        ledger.record_fill("s1", timestamp=self.start + timedelta(hours=1),
                           price=95, fraction=1, reason="take_profit")
        self.assertEqual(ledger.trade_result("s1")["gross_pnl"], 5.0)

    def test_overfilling_or_nonchronological_fills_are_rejected(self):
        trade = TradeSpec(
            trade_id="t1", instrument="EURUSD", strategy_id="s1",
            strategy_version="v1", direction="LONG", entry_time=self.start,
            entry_price=100, stop_price=95, quantity=1,
        )
        ledger = TradeLedger()
        ledger.open_trade(trade)
        later = self.start + timedelta(hours=2)
        ledger.record_fill("t1", timestamp=later, price=101, fraction=0.7, reason="partial")
        with self.assertRaises(ValueError):
            ledger.record_fill("t1", timestamp=later, price=102, fraction=0.4, reason="extra")
        with self.assertRaises(ValueError):
            ledger.record_fill("t1", timestamp=self.start + timedelta(hours=1),
                               price=102, fraction=0.1, reason="out_of_order")

    def test_summary_uses_closed_trades_and_calculates_profit_factor(self):
        ledger = TradeLedger()
        for trade_id, direction, entry, stop, exit_price in (
            ("win", "LONG", 100, 95, 110),
            ("loss", "LONG", 100, 95, 95),
            ("open", "LONG", 100, 95, None),
        ):
            ledger.open_trade(TradeSpec(
                trade_id=trade_id, instrument="EURUSD", strategy_id="s1",
                strategy_version="v1", direction=direction, entry_time=self.start,
                entry_price=entry, stop_price=stop, quantity=1,
            ))
            if exit_price is not None:
                ledger.record_fill(trade_id, timestamp=self.start + timedelta(hours=1),
                                   price=exit_price, fraction=1, reason="exit")
        summary = summarize_closed_trades(ledger)
        self.assertEqual(summary["trade_count"], 2)
        self.assertEqual(summary["win_rate"], 0.5)
        self.assertEqual(summary["profit_factor"], 2.0)
        self.assertEqual(summary["expectancy_r"], 0.5)

    def test_zero_loss_denominator_reports_infinite_profit_factor(self):
        ledger = TradeLedger()
        ledger.open_trade(TradeSpec(
            trade_id="win", instrument="EURUSD", strategy_id="s1",
            strategy_version="v1", direction="LONG", entry_time=self.start,
            entry_price=100, stop_price=95, quantity=1,
        ))
        ledger.record_fill("win", timestamp=self.start + timedelta(hours=1),
                           price=105, fraction=1, reason="take_profit")
        self.assertIsNone(summarize_closed_trades(ledger)["profit_factor"])
        self.assertTrue(summarize_closed_trades(ledger)["profit_factor_infinite"])

    def test_duplicate_trade_ids_are_rejected(self):
        trade = TradeSpec(
            trade_id="t1", instrument="EURUSD", strategy_id="s1",
            strategy_version="v1", direction="LONG", entry_time=self.start,
            entry_price=100, stop_price=95, quantity=1,
        )
        ledger = TradeLedger()
        ledger.open_trade(trade)
        with self.assertRaises(ValueError):
            ledger.open_trade(trade)


if __name__ == "__main__":
    unittest.main()
