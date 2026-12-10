"""Pure learning-target derivation for closed signal outcomes."""

import numpy as np


MIN_ABS_R_FOR_LEARNING = 0.10


def derive_learning_target(direction, net_r, min_abs_r=MIN_ABS_R_FOR_LEARNING):
    """Return (market_went_up, sample_weight) from a closed trade's net R.

    Positive net R means the trade moved in its intended direction; negative
    net R means it moved against it. SHORT labels are therefore inverted.
    Small/neutral outcomes are excluded and larger outcomes receive more
    gradient weight, capped at one full sample.
    """
    if direction not in ("LONG", "SHORT"):
        return None
    if (not isinstance(net_r, (int, float)) or isinstance(net_r, bool)
            or not np.isfinite(net_r)):
        return None
    if (not isinstance(min_abs_r, (int, float)) or isinstance(min_abs_r, bool)
            or not np.isfinite(min_abs_r) or min_abs_r < 0):
        return None
    magnitude = abs(float(net_r))
    if magnitude < float(min_abs_r) or magnitude == 0:
        return None
    trade_was_profitable = net_r > 0
    went_up = trade_was_profitable if direction == "LONG" else not trade_was_profitable
    return went_up, min(1.0, magnitude)
