"""Orchestration for the hourly chart AI analysis cycle."""

from types import SimpleNamespace


def run_chart_ai_analysis_cycle(dependencies):
    """Godzinowa analiza liczbowa wszystkich otwartych rynków; Vision tylko dla kandydatów >=40/100."""
    deps = dependencies if not isinstance(dependencies, dict) else SimpleNamespace(**dependencies)
    if not deps.CHART_AI_AVAILABLE:
        deps.logger.warning("Pomijam analizę wykresów - matplotlib niedostępny.")
        return
    deps.logger.info("Godzinowa analiza rynków: selekcja liczbowa, następnie Groq Vision dla kandydatów >=40/100.")
    state = deps.load_chart_ai_state()
    alerts = []
    pending_alert_keys = []
    hour_key = deps.datetime.now(deps.TIMEZONE).strftime('%Y-%m-%d %H')
    failed_markets = []
    vision_count = 0
    deferred_markets = []
    fresh_prices = {}
    decision_at = deps.datetime.now(deps.pytz.utc)
    history_at = decision_at.isoformat()

    for name, info in deps.MARKETS.items():
        if not deps.is_session_active(info.get('session', '24_7'), info):
            continue
        previous = state.get('candidate_scores', {}).get(name, {})
        new_score = previous.get('scored_hour') != hour_key
        if not new_score:
            scores = {'reversal_score': previous.get('reversal_score', 0),
                      'continuation_score': previous.get('continuation_score', 0)}
            data_1h = None
            indicators = {'price': previous.get('price')}
        else:
            data_1h, _ = deps.get_price_data(name, info['symbol'], '60m', '3mo')
            data_1h = deps.closed_hourly_ohlcv(data_1h, decision_at)
            indicators = deps.calculate_base_indicators(data_1h) if data_1h else None
            if not indicators:
                failed_markets.append(name)
                continue
            fresh_prices[name] = indicators['price']
            scores = deps.score_trend_candidates(indicators)
        reversal_delta = scores['reversal_score'] - previous.get('reversal_score', scores['reversal_score'])
        continuation_delta = scores['continuation_score'] - previous.get('continuation_score', scores['continuation_score'])
        if new_score:
            deps._append_jsonl(deps.MARKET_ANALYSIS_HISTORY_FILE, {
                'timestamp': history_at, 'market': name, 'price': indicators['price'],
                'rsi': indicators.get('rsi'), 'sma20': indicators.get('sma20'), 'sma50': indicators.get('sma50'),
                'ema20': indicators.get('ema20'), 'ema50': indicators.get('ema50'),
                'ema200': indicators.get('ema200'), 'macd_histogram': indicators.get('macd_histogram'),
                'atr': indicators.get('atr'), 'atr_percent': indicators.get('atr_percent'),
                **scores, 'reversal_score_delta': reversal_delta,
                'continuation_score_delta': continuation_delta,
            })
        state.setdefault('candidate_scores', {})[name] = {
            **scores, 'updated_at': history_at, 'scored_hour': hour_key, 'price': indicators['price'],
        }
        if deps.should_skip_chart_ai_market(state, name, hour_key):
            continue
        reversal_candidate = scores['reversal_score'] >= deps.CHART_AI_CANDIDATE_SCORE_THRESHOLD or reversal_delta >= 15 and scores['reversal_score'] >= deps.CHART_AI_CANDIDATE_SCORE_THRESHOLD - 10
        continuation_candidate = scores['continuation_score'] >= deps.CHART_AI_CANDIDATE_SCORE_THRESHOLD or continuation_delta >= 15 and scores['continuation_score'] >= deps.CHART_AI_CANDIDATE_SCORE_THRESHOLD - 10
        if not (reversal_candidate or continuation_candidate):
            deps.logger.info(f"{name}: pomijam Vision (reversal={scores['reversal_score']:.0f}, continuation={scores['continuation_score']:.0f}).")
            continue
        if vision_count >= deps.MAX_VISION_MARKETS_PER_CYCLE:
            deferred_markets.append(name)
            continue
        if data_1h is None:
            data_1h, _ = deps.get_price_data(name, info['symbol'], '60m', '3mo')
            data_1h = deps.closed_hourly_ohlcv(data_1h, decision_at)
        data_15m, _ = deps.get_price_data(name, info['symbol'], '15m', '1d')
        data_1d, _ = deps.get_price_data(name, info['symbol'], '1d', '3mo')
        data_15m = deps.filter_closed_ohlcv(data_15m, 15 * 60, decision_at) if data_15m else None
        data_1d = deps.filter_closed_ohlcv(data_1d, 24 * 60 * 60, decision_at) if data_1d else None
        if not data_15m and not data_1h and not data_1d:
            continue
        vision_count += 1
        result = deps.analyze_charts_with_ai(name, data_15m or {}, data_1h or {}, data_1d or {})
        if not result:
            failed_markets.append(name)
            continue
        result['technical_reversal_score'] = scores['reversal_score']
        result['technical_continuation_score'] = scores['continuation_score']
        result['reversal_score_delta'] = reversal_delta
        result['continuation_score_delta'] = continuation_delta
        state.setdefault('markets', {})[name] = {
            'analyzed_at': deps.datetime.now(deps.pytz.utc).isoformat(),
            'last_success_hour': hour_key, 'result': result,
        }
        prediction = result.get('prediction_30min')
        if prediction in ('up', 'down'):
            deps._append_jsonl(deps.VISION_FORECASTS_FILE, {
                'created_at': deps.datetime.now(deps.pytz.utc).isoformat(), 'market': name,
                'entry_price': indicators['price'], 'prediction_30min': prediction,
                'confidence': result.get('confidence', 0),
                'reversal_score': scores['reversal_score'],
                'continuation_score': scores['continuation_score'],
            })
        if result.get('confidence', 0) >= deps.CHART_AI_ALERT_MIN_CONFIDENCE and prediction in ('up', 'down'):
            alert_type = 'reversal' if result.get('reversal_expected') else 'continuation'
            alert_scores = result.get('reversal_score' if alert_type == 'reversal' else 'continuation_score', 0)
            if alert_scores >= 60:
                alert_state = state.setdefault('alert_sent_at', {})
                if deps.should_send_alert(alert_state, name, alert_type, deps.datetime.now(deps.pytz.utc), deps.VISION_ALERT_COOLDOWN_HOURS):
                    alerts.append((name, result, alert_type))
                    pending_alert_keys.append(f'{name}:{alert_type}')

    deps._evaluate_vision_forecasts(fresh_prices)
    if failed_markets or deferred_markets:
        deps.logger.warning(f"Vision niekompletne: błędy={len(failed_markets)}, odroczone limitem={len(deferred_markets)}; ponowię w kolejnym cyklu.")
    else:
        state['last_run'] = hour_key
    deps.save_chart_ai_state(state)

    if alerts and deps.should_send_notifications():
        msg = deps.format_chart_ai_alert_message(alerts)
        if deps.send_telegram(deps.get_notification_message(msg), add_disclaimer=False):
            sent_at = deps.datetime.now(deps.pytz.utc).isoformat()
            for key in pending_alert_keys:
                state.setdefault('alert_sent_at', {})[key] = sent_at
            deps.save_chart_ai_state(state)
