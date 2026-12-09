"""Feature-vector construction for the existing signal scoring model."""

from config import CHART_AI_MIN_SCORING_CONFIDENCE
from indicators.technical import patterns_directional_bias


def build_feature_vector(ind, combined, news_analysis, divergences, macro_analysis=None, chart_ai_analysis=None):
    """Build signed features: positive is bullish, negative is bearish."""
    bias_pattern = patterns_directional_bias(ind.get('candlestick_patterns', []))
    pattern_val = 1.0 if bias_pattern == 'bull' else (-1.0 if bias_pattern == 'bear' else 0.0)

    sr_val = 0.5 if ind.get('active_sr_direction') == 'LONG' else (
        -0.5 if ind.get('active_sr_direction') == 'SHORT' else 0.0)

    order_flow_val = 0.0
    if ind.get('order_flow'):
        order_flow_val = max(-1.0, min(1.0, ind['order_flow'].get('delta_percent', 0) / 100))

    news_val = 0.0
    if news_analysis and news_analysis.get('impact') == 'high':
        news_val = max(-1.0, min(1.0, news_analysis.get('sentiment', 0)))

    macro_val = 0.0
    if macro_analysis and macro_analysis.get('impact') in ('high', 'medium'):
        macro_val = max(-1.0, min(1.0, macro_analysis.get('sentiment', 0)))

    chart_ai_val = 0.0
    if chart_ai_analysis and chart_ai_analysis.get('confidence', 0) >= CHART_AI_MIN_SCORING_CONFIDENCE:
        pred = chart_ai_analysis.get('prediction_30min')
        conf = chart_ai_analysis.get('confidence', 0)
        chart_ai_val = conf if pred == 'up' else (-conf if pred == 'down' else 0.0)

    return {
        'sma20': 1.0 if (ind.get('sma20') and ind['price'] > ind['sma20']) else (
            -1.0 if ind.get('sma20') else 0.0),
        'sma50': 1.0 if (ind.get('sma50') and ind['price'] > ind['sma50']) else (
            -1.0 if ind.get('sma50') else 0.0),
        'rsi': (ind.get('rsi', 50) - 50) / 50.0,
        'vwap': 1.0 if (ind.get('vwap') and ind['price'] > ind['vwap']) else (
            -1.0 if ind.get('vwap') else 0.0),
        'support_resistance_reaction': sr_val,
        'pattern': pattern_val,
        'order_flow': order_flow_val,
        'poc': 1.0 if (ind.get('volume_profile') and ind['price'] > ind['volume_profile']['poc']) else (
            -1.0 if ind.get('volume_profile') else 0.0),
        'mtf_trend': (combined.get('trend_score', 0.5) - 0.5) * 2 if combined else 0.0,
        'news_sentiment': news_val,
        'macro_sentiment': macro_val,
        'chart_ai_sentiment': chart_ai_val,
    }
