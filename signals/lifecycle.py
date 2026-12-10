"""Pure OHLC bar evaluation rules for open signal lifecycle management."""


def evaluate_bar(signal, bar):
    """Evaluate one completed OHLC bar; stop loss takes precedence on ties."""
    direction = signal["direction"]
    entry = signal["entry"]
    if direction == "LONG":
        adverse_move = (bar["low"] - entry) / entry * 100
        favorable_move = (bar["high"] - entry) / entry * 100
        hit_sl = bar["low"] <= signal["stop_loss"]
        hit_tp = bar["high"] >= signal["take_profit"]
    else:
        adverse_move = (entry - bar["high"]) / entry * 100
        favorable_move = (entry - bar["low"]) / entry * 100
        hit_sl = bar["high"] >= signal["stop_loss"]
        hit_tp = bar["low"] <= signal["take_profit"]

    outcome = None
    exit_reason = None
    exit_price = None
    if hit_sl or hit_tp:
        outcome = "loss" if hit_sl else "win"
        exit_reason = "stop_loss" if hit_sl else "take_profit"
        if hit_sl and direction == "LONG":
            exit_price = min(bar["open"], signal["stop_loss"])
        elif hit_sl:
            exit_price = max(bar["open"], signal["stop_loss"])
        else:
            exit_price = signal["take_profit"]

    return {
        "adverse_move": adverse_move,
        "favorable_move": favorable_move,
        "hit_sl": hit_sl,
        "hit_tp": hit_tp,
        "outcome": outcome,
        "exit_reason": exit_reason,
        "exit_price": exit_price,
    }
