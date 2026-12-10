import math

import pytest

from signals.learning import derive_learning_target


@pytest.mark.parametrize(
    ("direction", "net_r", "expected"),
    [
        ("LONG", 0.5, (True, 0.5)),
        ("LONG", -0.5, (False, 0.5)),
        ("SHORT", 0.5, (False, 0.5)),
        ("SHORT", -0.5, (True, 0.5)),
    ],
)
def test_learning_target_maps_net_r_to_market_direction(direction, net_r, expected):
    assert derive_learning_target(direction, net_r) == expected


@pytest.mark.parametrize("net_r", [0.0, 0.09, -0.09])
def test_learning_target_ignores_zero_and_neutral_outcomes(net_r):
    assert derive_learning_target("LONG", net_r) is None


@pytest.mark.parametrize("direction", ["BUY", "SELL", None, ""])
def test_learning_target_rejects_unknown_direction(direction):
    assert derive_learning_target(direction, 1.0) is None


@pytest.mark.parametrize("net_r", [None, True, False, float("nan"), float("inf"), -float("inf"), "1.0"])
def test_learning_target_rejects_non_finite_or_non_numeric_r(net_r):
    assert derive_learning_target("LONG", net_r) is None


def test_learning_target_caps_sample_weight_at_one():
    assert derive_learning_target("LONG", 2.75) == (True, 1.0)


def test_learning_target_respects_custom_minimum_and_allows_boundary():
    assert derive_learning_target("SHORT", 0.2, min_abs_r=0.2) == (False, 0.2)
    assert derive_learning_target("SHORT", 0.19, min_abs_r=0.2) is None


@pytest.mark.parametrize("minimum", [-0.1, float("nan"), float("inf"), True, "0.1"])
def test_learning_target_rejects_invalid_minimum(minimum):
    assert derive_learning_target("LONG", 0.5, min_abs_r=minimum) is None
