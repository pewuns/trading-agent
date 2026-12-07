"""Extracted deterministic scoring core of the pre-existing live strategy.

This module deliberately has no market-data, network, persistence, or order
execution side effects. Keep scoring semantics aligned with agent.py until the
strategy interface migration is complete.
"""

from __future__ import annotations

from typing import Any, Mapping


def patterns_directional_bias(patterns):
    """Return bull/bear/None, counting pattern direction once per candle."""
    has_bull = any('bycz' in p.lower() or 'hossy' in p.lower() for p in patterns)
    has_bear = any('niedźwiedzi' in p.lower() or 'bessy' in p.lower() for p in patterns)
    if has_bull and not has_bear:
        return 'bull'
    if has_bear and not has_bull:
        return 'bear'
    return None


def calculate_current_strategy_scores(
    *, indicators: dict, combined: Mapping[str, Any], regime: str,
    divergences, news_analysis, macro_analysis, chart_ai_analysis,
    features: Mapping[str, float], feature_weights=None,
    support_resistance_direction=None, total_score_points=10.0,
    mtf_bullish_threshold=0.55, mtf_bearish_threshold=0.45,
    chart_ai_min_confidence=0.5,
):
    """Reproduce the legacy agent.py scoring/blending rules without I/O."""
    long_score = 0.0
    short_score = 0.0
    p = indicators['price']

    if indicators['sma20']:
        if p > indicators['sma20']:
            long_score += 1
        else:
            short_score += 1
    if indicators['sma50']:
        if p > indicators['sma50']:
            long_score += 1
        else:
            short_score += 1
    if indicators['rsi'] > 50:
        long_score += 1
    else:
        short_score += 1
    if indicators['vwap']:
        if p > indicators['vwap']:
            long_score += 1
        else:
            short_score += 1

    sr_weight = 1.0 if regime == 'RANGE' else 0.5
    indicators['active_sr_direction'] = support_resistance_direction
    if support_resistance_direction == 'LONG':
        long_score += sr_weight
    elif support_resistance_direction == 'SHORT':
        short_score += sr_weight

    bias = patterns_directional_bias(indicators['candlestick_patterns'])
    if bias == 'bull':
        long_score += 0.5
    elif bias == 'bear':
        short_score += 0.5

    if indicators['order_flow']:
        if indicators['order_flow']['delta_percent'] > 0:
            long_score += 0.5
        elif indicators['order_flow']['delta_percent'] < 0:
            short_score += 0.5

    if indicators['volume_profile']:
        poc = indicators['volume_profile']['poc']
        if p > poc:
            long_score += 0.5
        else:
            short_score += 0.5

    mtf_bonus = 1.5 if regime != 'RANGE' else 0.75
    if combined['trend_score'] > mtf_bullish_threshold:
        long_score += mtf_bonus
    elif combined['trend_score'] < mtf_bearish_threshold:
        short_score += mtf_bonus

    if divergences:
        long_score = max(0, long_score - 0.5)
        short_score = max(0, short_score - 0.5)

    sentiment = news_analysis.get('sentiment', 0) if news_analysis else 0
    if news_analysis and news_analysis.get('impact') == 'high':
        long_score += max(0, sentiment) * 2
        short_score += max(0, -sentiment) * 2

    macro_sentiment = 0.0
    if macro_analysis and macro_analysis.get('impact') in ('high', 'medium'):
        macro_sentiment = macro_analysis.get('sentiment', 0.0)
        macro_weight = 1.0 if macro_analysis.get('impact') == 'high' else 0.5
        long_score += max(0, macro_sentiment) * macro_weight
        short_score += max(0, -macro_sentiment) * macro_weight

    chart_ai_sentiment = 0.0
    chart_ai_impact = 'low'
    if chart_ai_analysis and chart_ai_analysis.get('confidence', 0) >= chart_ai_min_confidence:
        conf = chart_ai_analysis.get('confidence', 0)
        pred = chart_ai_analysis.get('prediction_30min')
        chart_ai_sentiment = conf if pred == 'up' else (-conf if pred == 'down' else 0.0)
        chart_ai_weight = 1.5 if chart_ai_analysis.get('reversal_expected') else 1.0
        chart_ai_impact = 'high' if chart_ai_analysis.get('reversal_expected') else 'medium'
        long_score += max(0, chart_ai_sentiment) * chart_ai_weight
        short_score += max(0, -chart_ai_sentiment) * chart_ai_weight

    long_conf = min(1.0, max(0.0, long_score / total_score_points))
    short_conf = min(1.0, max(0.0, short_score / total_score_points))
    model_used = False
    if feature_weights is not None and feature_weights.is_ready():
        p_up = feature_weights.predict_proba_up(features)
        long_conf = 0.5 * long_conf + 0.5 * p_up
        short_conf = 0.5 * short_conf + 0.5 * (1 - p_up)
        model_used = True

    return {
        'long_score': long_score,
        'short_score': short_score,
        'long_confidence': long_conf,
        'short_confidence': short_conf,
        'direction': 'LONG' if long_conf >= short_conf else 'SHORT',
        'confidence': max(long_conf, short_conf),
        'model_used': model_used,
        'macro_sentiment': macro_sentiment,
        'chart_ai_sentiment': chart_ai_sentiment,
        'chart_ai_impact': chart_ai_impact,
    }
