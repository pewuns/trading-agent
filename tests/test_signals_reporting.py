import unittest

from signals.reporting import report_closed_signal


class ClosedSignalReportingTests(unittest.TestCase):
    def test_preserves_archive_log_and_info_order_and_payload(self):
        calls = []

        class Logger:
            def info(self, message):
                calls.append(("info", message))

        signal = {
            "name": "BITCOIN",
            "direction": "LONG",
            "r_multiple": 1.25,
            "mae_percent": -0.5,
            "mfe_percent": 2.0,
        }

        report_closed_signal(
            signal_id="signal-1",
            outcome="win",
            signal=signal,
            append_archive=lambda event, item: calls.append(
                ("archive", event, item)
            ),
            log_trade_outcome=lambda signal_id, result, r: calls.append(
                ("trade", signal_id, result, r)
            ),
            logger=Logger(),
        )

        self.assertEqual(calls[0], ("archive", "closed", signal))
        self.assertEqual(calls[1], ("trade", "signal-1", "win", 1.25))
        self.assertEqual(calls[2], (
            "info",
            "Zamknięto sygnał BITCOIN LONG - win "
            "(R=1.25, MAE=-0.50%, MFE=2.00%)",
        ))

    def test_missing_r_multiple_keeps_zero_default(self):
        calls = []
        signal = {
            "name": "ETHEREUM",
            "direction": "SHORT",
            "mae_percent": 0.0,
            "mfe_percent": 0.0,
        }

        report_closed_signal(
            signal_id="signal-2",
            outcome="loss",
            signal=signal,
            append_archive=lambda *args: calls.append(("archive", args)),
            log_trade_outcome=lambda *args: calls.append(("trade", args)),
            logger=type("Logger", (), {"info": lambda self, message: calls.append(("info", message))})(),
        )

        self.assertEqual(calls[1], ("trade", ("signal-2", "loss", 0.0)))
        self.assertIn("(R=0.00, MAE=0.00%, MFE=0.00%)", calls[2][1])


if __name__ == "__main__":
    unittest.main()
