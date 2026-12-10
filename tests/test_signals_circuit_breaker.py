import unittest

from signals.circuit_breaker import record_closed_trade


class CircuitBreakerRecordingTests(unittest.TestCase):
    def test_records_gross_paper_r_for_win_with_closed_timestamp(self):
        calls = []
        breaker = type("Breaker", (), {
            "record_trade": lambda self, value, timestamp=None:
                calls.append((value, timestamp))
        })()

        recorded = record_closed_trade(
            circuit_breaker=breaker,
            outcome="win",
            exit_reason="take_profit",
            gross_r=1.75,
            closed_at="2026-12-10T01:00:00+00:00",
            should_record_stats=lambda: True,
        )

        self.assertTrue(recorded)
        self.assertEqual(calls, [(1.75, "2026-12-10T01:00:00+00:00")])

    def test_session_end_is_recorded_even_when_outcome_is_timeout(self):
        calls = []
        breaker = type("Breaker", (), {
            "record_trade": lambda self, value, timestamp=None:
                calls.append((value, timestamp))
        })()

        record_closed_trade(
            circuit_breaker=breaker,
            outcome="timeout",
            exit_reason="session_end",
            gross_r=0.4,
            closed_at="closed-at",
            should_record_stats=lambda: True,
        )

        self.assertEqual(calls, [(0.4, "closed-at")])

    def test_non_qualifying_outcome_does_not_consult_stats_gate(self):
        breaker = type("Breaker", (), {
            "record_trade": lambda self, *args, **kwargs:
                self.fail("must not record")
        })()

        def unexpected_gate():
            self.fail("stats gate must not be evaluated")

        recorded = record_closed_trade(
            circuit_breaker=breaker,
            outcome="timeout",
            exit_reason="max_age",
            gross_r=0.0,
            closed_at="closed-at",
            should_record_stats=unexpected_gate,
        )

        self.assertFalse(recorded)

    def test_missing_breaker_or_disabled_stats_prevents_recording(self):
        gate_calls = []
        self.assertFalse(record_closed_trade(
            circuit_breaker=None,
            outcome="loss",
            exit_reason="stop_loss",
            gross_r=-1.0,
            closed_at="closed-at",
            should_record_stats=lambda: gate_calls.append(True) or True,
        ))

        breaker = type("Breaker", (), {
            "record_trade": lambda self, *args, **kwargs:
                self.fail("must not record")
        })()
        self.assertFalse(record_closed_trade(
            circuit_breaker=breaker,
            outcome="loss",
            exit_reason="stop_loss",
            gross_r=-1.0,
            closed_at="closed-at",
            should_record_stats=lambda: False,
        ))
        self.assertEqual(gate_calls, [])


if __name__ == "__main__":
    unittest.main()
