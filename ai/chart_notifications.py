"""Formatting helpers for chart AI notifications."""

DISCLAIMER = (
    "_Score jest heurystycznym priorytetem analizy, nie prawdopodobieństwem "
    "ani samodzielnym sygnałem transakcyjnym._"
)


def format_chart_ai_alert_message(alerts):
    """Render the existing chart AI alert text without sending notifications."""
    if not alerts:
        return DISCLAIMER
    msg = "🔮 *AI: ISTOTNA ANALIZA TRENDU*\n\n"
    for name, result, alert_type in alerts:
        arrow = '📈' if result['prediction_30min'] == 'up' else '📉'
        label = 'ODWRÓCENIE' if alert_type == 'reversal' else 'KONTYNUACJA'
        msg += f"{arrow} *{name}* - {label} ({result['prediction_30min'].upper()}, pewność AI: {result['confidence']:.0%})\n"
        msg += f"   Score: reversal {result.get('reversal_score', 0):.0f}/100 | continuation {result.get('continuation_score', 0):.0f}/100\n"
        patterns = result.get('patterns_detected') or []
        if patterns:
            msg += f"   Formacje: {', '.join(patterns[:3])}\n"
        msg += f"   {result.get('reasoning', '')}\n\n"
    return msg + DISCLAIMER
