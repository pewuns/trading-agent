"""Pure OHLC outcome resolution for near-miss learning samples."""


def resolve_near_miss_outcome(
    item,
    bars,
    created_at,
    now,
    age_hours,
    max_age_hours,
    atr_sl_mult,
    atr_tp_mult,
    last_price,
):
    from datetime import timedelta

    direction = item["direction"]
    entry = item["entry"]
    atr = item["atr"]
    stop_loss = (
        entry - atr_sl_mult * atr
        if direction == "LONG"
        else entry + atr_sl_mult * atr
    )
    take_profit = (
        entry + atr_tp_mult * atr
        if direction == "LONG"
        else entry - atr_tp_mult * atr
    )

    outcome = None
    exit_price = None
    for bar in bars:
        bar_close_time = bar["timestamp"] + timedelta(minutes=15)
        if bar["timestamp"] < created_at or bar_close_time > now:
            continue
        if direction == "LONG":
            hit_sl = bar["low"] <= stop_loss
            hit_tp = bar["high"] >= take_profit
        else:
            hit_sl = bar["high"] >= stop_loss
            hit_tp = bar["low"] <= take_profit
        if hit_sl or hit_tp:
            outcome = "loss" if hit_sl else "win"
            exit_price = stop_loss if hit_sl else take_profit
            break

    if outcome is None and age_hours >= max_age_hours:
        outcome = "timeout"
        exit_price = last_price

    return outcome, exit_price
