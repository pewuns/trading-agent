"""Pure timeout and realized-R calculations for signal outcomes."""


def evaluate_forced_exit(signal, current_price, age_hours, max_age_hours,
                         session_exit, session_exit_at, now):
    """Return a forced timeout close, preserving session-before-age precedence."""
    if current_price is None or not session_exit and age_hours < max_age_hours:
        return None

    direction = signal["direction"]
    entry = signal["entry"]
    move_percent = (
        (current_price - entry) / entry * 100
        if direction == "LONG"
        else (entry - current_price) / entry * 100
    )
    return {
        "outcome": "timeout",
        "exit_price": current_price,
        "exit_at": session_exit_at if session_exit else now,
        "exit_reason": "session_end" if session_exit else "max_age",
        "mae_percent": min(signal.get("mae_percent", 0.0), move_percent),
        "mfe_percent": max(signal.get("mfe_percent", 0.0), move_percent),
    }


def calculate_trade_result(direction, entry, exit_price, risk_distance,
                           spread_abs_estimate=0.0, costs_verified=False):
    """Calculate gross and spread-adjusted R without asserting unverified net R."""
    raw_move = (exit_price - entry) if direction == "LONG" else (entry - exit_price)
    gross_r = raw_move / risk_distance if risk_distance else 0.0
    spread_cost_r = (
        max(0.0, float(spread_abs_estimate or 0.0)) / risk_distance
        if risk_distance else 0.0
    )
    adjusted_r = gross_r - spread_cost_r
    verified = bool(costs_verified)
    return {
        "gross_r_multiple": gross_r,
        "spread_cost_r": spread_cost_r,
        "r_multiple": adjusted_r,
        "net_r_multiple": adjusted_r if verified else None,
        "costs_verified": verified,
    }
