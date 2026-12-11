import unittest

from agent_scheduling import dispatch_scheduled_reports


class Tracker:
    def __init__(self):
        self.save_count = 0

    def save(self):
        self.save_count += 1


class ScheduledReportDispatchTests(unittest.TestCase):
    def make_callbacks(self, due_name=None):
        calls = []
        due = {
            name: (lambda name=name: name == due_name)
            for name in (
                "monthly", "weekly", "morning", "evening"
            )
        }
        actions = {
            name: (lambda name=name: calls.append(name))
            for name in (
                "monthly", "weekly", "morning", "evening"
            )
        }
        return due, actions, calls

    def dispatch(self, due, actions, tracker):
        return dispatch_scheduled_reports(
            near_miss_tracker=tracker,
            is_monthly_report_time=due["monthly"],
            generate_monthly_report=actions["monthly"],
            is_friday_evening=due["weekly"],
            generate_weekly_report=actions["weekly"],
            is_morning_sentiment_time=due["morning"],
            analyze_market_sentiment=actions["morning"],
            is_evening_summary_time=due["evening"],
            send_daily_near_miss_report=actions["evening"],
        )

    def test_runs_only_monthly_report_first_and_saves_tracker(self):
        due, actions, calls = self.make_callbacks("monthly")
        tracker = Tracker()

        handled = self.dispatch(due, actions, tracker)

        self.assertTrue(handled)
        self.assertEqual(calls, ["monthly"])
        self.assertEqual(tracker.save_count, 1)

    def test_runs_only_first_due_report_in_existing_priority_order(self):
        due, actions, calls = self.make_callbacks()
        due["weekly"] = lambda: True
        due["morning"] = lambda: True
        due["evening"] = lambda: True
        tracker = Tracker()

        handled = self.dispatch(due, actions, tracker)

        self.assertTrue(handled)
        self.assertEqual(calls, ["weekly"])
        self.assertEqual(tracker.save_count, 1)

    def test_returns_false_without_saving_when_no_report_is_due(self):
        due, actions, calls = self.make_callbacks()
        tracker = Tracker()

        handled = self.dispatch(due, actions, tracker)

        self.assertFalse(handled)
        self.assertEqual(calls, [])
        self.assertEqual(tracker.save_count, 0)


if __name__ == "__main__":
    unittest.main()
