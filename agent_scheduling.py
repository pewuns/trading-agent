"""Scheduled report dispatch for one agent cycle."""

from typing import Any, Callable


def dispatch_scheduled_reports(
    *,
    near_miss_tracker: Any,
    is_monthly_report_time: Callable[[], bool],
    generate_monthly_report: Callable[[], Any],
    is_friday_evening: Callable[[], bool],
    generate_weekly_report: Callable[[], Any],
    is_morning_sentiment_time: Callable[[], bool],
    analyze_market_sentiment: Callable[[], Any],
    is_evening_summary_time: Callable[[], bool],
    send_daily_near_miss_report: Callable[[], Any],
) -> bool:
    """Run the first due report in the established priority order.

    Each handled report persists the near-miss tracker and short-circuits the
    remaining cycle, matching the original early-return behavior in main().
    """
    scheduled_reports = (
        (is_monthly_report_time, generate_monthly_report),
        (is_friday_evening, generate_weekly_report),
        (is_morning_sentiment_time, analyze_market_sentiment),
        (is_evening_summary_time, send_daily_near_miss_report),
    )
    for is_due, generate_report in scheduled_reports:
        if is_due():
            generate_report()
            near_miss_tracker.save()
            return True
    return False
