"""Weekly and monthly AI-assisted signal reports."""

from datetime import datetime


def generate_weekly_report(*, signals, now, call_ai, send_telegram):
    """Build the current ISO-week summary and send it when AI returns content."""
    current_week = now.strftime("%Y-W%V")
    week_signals = []
    wins = losses = 0
    for signal in signals.values():
        try:
            signal_time = datetime.fromisoformat(
                signal.get("timestamp", "2000-01-01T00:00:00+00:00")
            )
            if signal_time.strftime("%Y-W%V") == current_week:
                week_signals.append(signal)
                if signal.get("outcome") == "win":
                    wins += 1
                elif signal.get("outcome") == "loss":
                    losses += 1
        except Exception:
            pass

    win_rate = f"{wins}/{wins + losses}" if wins + losses else "brak zamkniętych"
    prompt = (
        f"Raport tygodniowy. Sygnały: {len(week_signals)}. "
        f"Trafność zamkniętych sygnałów: {win_rate}. Napisz po polsku."
    )
    result = call_ai("Analityk rynkowy.", prompt, max_tokens=500)
    if result:
        send_telegram(f"📊 *RAPORT TYGODNIOWY*\n\n{result}")


def generate_monthly_report(*, signals, call_ai, send_telegram):
    """Build the all-history monthly summary and send it when AI returns content."""
    wins = sum(1 for signal in signals.values() if signal.get("outcome") == "win")
    losses = sum(1 for signal in signals.values() if signal.get("outcome") == "loss")
    prompt = (
        f"Raport miesięczny. Sygnały: {len(signals)}. "
        f"Wygrane: {wins}, przegrane: {losses}. Napisz po polsku."
    )
    result = call_ai("Analityk rynkowy.", prompt, max_tokens=600)
    if result:
        send_telegram(f"📊 *RAPORT MIESIĘCZNY*\n\n{result}")
