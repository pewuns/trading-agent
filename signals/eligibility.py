"""Pure eligibility rules for deciding whether a new market signal may be sent."""


def can_send_signal(signals, signal, cooldown_hours, now, as_utc_datetime):
    """Return whether a market has no open position or active cooldown."""
    name = signal['name']
    for previous in signals.values():
        if previous.get('name') != name:
            continue
        if previous.get('status') == 'open':
            return False
        closed_at = previous.get('closed_at') or previous.get('timestamp')
        if not closed_at:
            continue
        try:
            age = (now - as_utc_datetime(closed_at)).total_seconds() / 3600
        except (TypeError, ValueError, OverflowError):
            continue
        if age < cooldown_hours:
            return False
    return True
