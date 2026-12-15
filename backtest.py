"""
Backtest uproszczonego scoringu z agent.py na danych historycznych.

WAŻNE OGRANICZENIE: to jest backtest UPROSZCZONY - liczy scoring na
POJEDYNCZYM interwale (świece przekazane w danych wejściowych), a nie pełną
analizę wielointerwałową (5m/15m/1h/4h/1d) jak w analyze_market(). Odtworzenie
prawdziwej analizy MTF w backteście wymagałoby zsynchronizowanych danych
historycznych dla wszystkich pięciu interwałów naraz, co jest dużo trudniejsze
do poprawnego zestawienia bez przecieku danych z przyszłości (look-ahead bias).

Ten skrypt służy do:
1) sprawdzenia, czy scoring oparty o SMA/RSI/VWAP/S-R/formacje/order-flow/POC
   ma jakąkolwiek przewagę statystyczną na danych historycznych,
2) skalibrowania progu pewności i porównania wariantów przed wdrożeniem,
3) jako podstawa do rozbudowy o pełny multi-timeframe backtest, jeśli po tym
   pierwszym etapie coś w ogóle wygląda obiecująco.

Użycie:
    from backtest import run_backtest, generate_synthetic_data
    bars = generate_synthetic_data(500)  # albo własne dane OHLCV
    results = run_backtest(bars)
    print(results)

Dane wejściowe (bars): lista słowników {'open','high','low','close','volume'}
w kolejności chronologicznej.
"""
import random
import numpy as np

import agent as tb
from backtest_engine import simulate_trade, chronological_walk_forward_splits
from walk_forward import summarize_r_multiples


def generate_synthetic_data(n=500, seed=7, drift=0.0, volatility=0.5):
    """Generuje syntetyczne dane OHLCV (random walk z driftem) WYŁĄCZNIE do
    self-testu tego skryptu. Wyniki na danych syntetycznych NIE mówią nic
    o realnej skuteczności strategii - służą tylko do sprawdzenia, że kod
    backtestu działa mechanicznie poprawnie. Do prawdziwej oceny strategii
    użyj rzeczywistych danych historycznych (np. z Yahoo Finance lub zewnętrznego dostawcy BID/ASK)."""
    rnd = random.Random(seed)
    price = 100.0
    bars = []
    for _ in range(n):
        change = rnd.uniform(-volatility, volatility) + drift
        open_p = price
        close_p = max(0.01, price + change)
        high_p = max(open_p, close_p) + rnd.uniform(0, volatility * 0.5)
        low_p = min(open_p, close_p) - rnd.uniform(0, volatility * 0.5)
        volume = rnd.randint(800000, 1200000)
        bars.append({'open': open_p, 'high': high_p, 'low': low_p, 'close': close_p, 'volume': volume})
        price = close_p
    return bars


def _score_at_index(bars, i, lookback=60):
    """Liczy scoring (analogiczny do bazowej części analyze_market, BEZ
    newsów i BEZ prawdziwego MTF - patrz zastrzeżenie w docstringu modułu)
    na oknie [i-lookback, i]. Zwraca (long_conf, short_conf, ind) albo None."""
    if i < lookback:
        return None
    window = bars[i - lookback:i + 1]
    data = {
        'prices': [b['close'] for b in window],
        'highs': [b['high'] for b in window],
        'lows': [b['low'] for b in window],
        'opens': [b['open'] for b in window],
        'volumes': [b['volume'] for b in window],
    }
    ind = tb.calculate_full_indicators(data)
    if not ind:
        return None

    p = ind['price']
    long_score = 0.0
    short_score = 0.0

    if ind['sma20']:
        long_score += 1 if p > ind['sma20'] else 0
        short_score += 1 if p <= ind['sma20'] else 0
    if ind['sma50']:
        long_score += 1 if p > ind['sma50'] else 0
        short_score += 1 if p <= ind['sma50'] else 0
    long_score += 1 if ind['rsi'] > 50 else 0
    short_score += 1 if ind['rsi'] <= 50 else 0
    if ind['vwap']:
        long_score += 1 if p > ind['vwap'] else 0
        short_score += 1 if p <= ind['vwap'] else 0

    if ind['nearest_level'] == 'SUPPORT':
        long_score += 0.5
    elif ind['nearest_level'] == 'RESISTANCE':
        short_score += 0.5

    bias = tb.patterns_directional_bias(ind['candlestick_patterns'])
    if bias == 'bull':
        long_score += 0.5
    elif bias == 'bear':
        short_score += 0.5

    if ind['order_flow']:
        if ind['order_flow']['delta_percent'] > 0:
            long_score += 0.5
        elif ind['order_flow']['delta_percent'] < 0:
            short_score += 0.5

    if ind['volume_profile']:
        if p > ind['volume_profile']['poc']:
            long_score += 0.5
        else:
            short_score += 0.5

    # Bez MTF-bonusu (+2 w produkcyjnym kodzie) - w tym uproszczonym
    # backteście nie mamy prawdziwych wyższych interwałów, więc pomijamy
    # tę część zamiast ją fałszować. Total punktów odpowiednio niższy.
    total_points = 6.0
    long_conf = min(1.0, max(0.0, long_score / total_points))
    short_conf = min(1.0, max(0.0, short_score / total_points))
    return long_conf, short_conf, ind


def _simulate_trade(bars, entry_idx, direction, entry, stop_loss, take_profit, max_bars=96,
                    spread_abs=0.0, commission_abs=0.0, slippage_abs=0.0, financing_abs=0.0):
    """Compatibility wrapper: next-bar entry, gap-aware fills and net R after costs."""
    result = simulate_trade(
        bars, entry_idx, direction, stop_loss, take_profit, max_bars=max_bars,
        spread_abs=spread_abs, commission_abs=commission_abs,
        slippage_abs=slippage_abs, financing_abs=financing_abs,
    )
    return result['outcome'], result['net_r']


def run_backtest(bars, thresholds=(0.5, 0.6, 0.7, 0.8, 0.9), lookback=60,
                  atr_sl_mult=1.5, atr_tp_mult=2.5, max_bars=96, cooldown_bars=5,
                  spread_abs=0.0, commission_abs=0.0, slippage_abs=0.0, financing_abs=0.0):
    """Przechodzi po danych historycznych bar po bar, generuje sygnały wg
    _score_at_index, symuluje wynik i agreguje statystyki DLA KAŻDEGO progu
    z `thresholds` osobno (żeby zobaczyć, jak win-rate/expectancy zmieniają
    się wraz z progiem pewności).

    cooldown_bars: po otwarciu sygnału, ile świec pomijamy zanim znów
    rozważymy nowy sygnał na tym samym oknie (żeby nie liczyć dziesiątek
    prawie identycznych, nakładających się sygnałów jako niezależnych prób)."""
    results = {}
    for threshold in thresholds:
        trades = []
        last_trade_idx = -cooldown_bars - 1
        for i in range(lookback, len(bars) - 1):
            if i - last_trade_idx < cooldown_bars:
                continue
            scored = _score_at_index(bars, i, lookback)
            if not scored:
                continue
            long_conf, short_conf, ind = scored
            if long_conf < threshold and short_conf < threshold:
                continue

            direction = 'LONG' if long_conf >= short_conf else 'SHORT'
            confidence = max(long_conf, short_conf)
            entry = ind['price']
            atr = ind['atr'] if ind['atr'] else 0
            if atr == 0:
                continue
            stop_loss = entry - atr_sl_mult * atr if direction == 'LONG' else entry + atr_sl_mult * atr
            take_profit = entry + atr_tp_mult * atr if direction == 'LONG' else entry - atr_tp_mult * atr

            outcome, r_multiple = _simulate_trade(
                bars, i, direction, entry, stop_loss, take_profit, max_bars,
                spread_abs, commission_abs, slippage_abs, financing_abs,
            )
            if outcome == 'invalid':
                continue
            trades.append({'index': i, 'direction': direction, 'confidence': confidence,
                            'outcome': outcome, 'r_multiple': r_multiple})
            last_trade_idx = i

        n = len(trades)
        wins = [t for t in trades if t['outcome'] == 'win']
        losses = [t for t in trades if t['outcome'] == 'loss']
        timeouts = [t for t in trades if t['outcome'] == 'timeout']
        win_rate = len(wins) / n if n else 0.0
        expectancy = sum(t['r_multiple'] for t in trades) / n if n else 0.0

        results[threshold] = {
            'n_trades': n,
            'wins': len(wins),
            'losses': len(losses),
            'timeouts': len(timeouts),
            'win_rate': win_rate,
            'expectancy_r': expectancy,
            'total_r': sum(t['r_multiple'] for t in trades),
        }
    return results


def walk_forward_backtest(bars, thresholds=(0.5, 0.6, 0.7, 0.8), *,
                          train_size=500, validation_size=150, test_size=100,
                          step=100, embargo_bars=0, lookback=60, max_bars=96,
                          cooldown_bars=5, min_validation_trades=10,
                          atr_sl_mult=1.5, atr_tp_mult=2.5,
                          spread_abs=0.0, commission_abs=0.0, slippage_abs=0.0,
                          financing_abs=0.0):
    """Calibrate the confidence threshold on validation, then evaluate once on OOS test.

    This is threshold-only walk-forward for the current fixed heuristic scorer;
    it does not pretend that the current numeric FeatureWeights model is trained
    by this historical run. Signal features use bars up to the signal close and
    trade simulation is clipped to the relevant validation/test boundary.
    """
    splits = chronological_walk_forward_splits(
        len(bars), train_size=train_size, validation_size=validation_size,
        test_size=test_size, step=step,
    )
    folds = []

    def evaluate_range(start, boundary_stop, threshold):
        trades, last_trade_idx = [], -cooldown_bars - 1
        for index in range(max(start, lookback), min(boundary_stop - 1, len(bars) - 1)):
            if index - last_trade_idx < cooldown_bars:
                continue
            scored = _score_at_index(bars, index, lookback)
            if not scored:
                continue
            long_conf, short_conf, indicators = scored
            if long_conf < threshold and short_conf < threshold:
                continue
            direction = 'LONG' if long_conf >= short_conf else 'SHORT'
            confidence = max(long_conf, short_conf)
            entry = indicators['price']
            atr = indicators.get('atr') or 0
            if atr <= 0:
                continue
            stop_loss = entry - atr_sl_mult * atr if direction == 'LONG' else entry + atr_sl_mult * atr
            target = entry + atr_tp_mult * atr if direction == 'LONG' else entry - atr_tp_mult * atr
            available_horizon = min(max_bars, boundary_stop - index - 1)
            if available_horizon <= 0:
                continue
            outcome, net_r = _simulate_trade(
                bars[:boundary_stop], index, direction, stop_loss, target, available_horizon,
                spread_abs, commission_abs, slippage_abs, financing_abs,
            )
            if outcome == 'invalid':
                continue
            trades.append({'outcome': outcome, 'r_multiple': net_r,
                           'direction': direction, 'confidence': confidence, 'index': index})
            last_trade_idx = index
        metrics = summarize_r_multiples([trade['r_multiple'] for trade in trades])
        metrics.update({
            'wins': sum(trade['outcome'] == 'win' for trade in trades),
            'losses': sum(trade['outcome'] == 'loss' for trade in trades),
            'timeouts': sum(trade['outcome'] == 'timeout' for trade in trades),
        })
        return metrics

    for train, validation, test in splits:
        val_start, val_stop = validation.start + embargo_bars, validation.stop - embargo_bars
        test_start = test.start + embargo_bars
        if val_start >= val_stop or test_start >= test.stop:
            continue
        candidates = []
        validation_by_threshold = {}
        for threshold in thresholds:
            metrics = evaluate_range(val_start, val_stop, threshold)
            validation_by_threshold[threshold] = metrics
            if metrics['n_trades'] >= min_validation_trades:
                candidates.append((metrics['expectancy_r'], threshold))
        if not candidates:
            folds.append({'status': 'insufficient_validation', 'train': train,
                          'validation': validation, 'test': test,
                          'validation_by_threshold': validation_by_threshold})
            continue
        _, selected = max(candidates, key=lambda item: item[0])
        test_metrics = evaluate_range(test_start, test.stop, selected)
        folds.append({
            'status': 'evaluated', 'train': train, 'validation': validation, 'test': test,
            'selected_threshold': selected,
            'validation_metrics': validation_by_threshold[selected],
            'test_metrics': test_metrics,
        })
    return folds


def print_report(results):
    print(f"{'Próg':>6} | {'N':>5} | {'Win%':>6} | {'Wygrane':>8} | {'Przegrane':>10} | {'Timeout':>8} | {'Śr. R':>7} | {'Suma R':>8}")
    print("-" * 80)
    for threshold, r in sorted(results.items()):
        print(f"{threshold:>6.0%} | {r['n_trades']:>5} | {r['win_rate']:>6.1%} | "
              f"{r['wins']:>8} | {r['losses']:>10} | {r['timeouts']:>8} | "
              f"{r['expectancy_r']:>7.2f} | {r['total_r']:>8.2f}")


def fetch_and_backtest_yahoo(market_name, interval='60m', range_period='2y',
                              thresholds=(0.5, 0.6, 0.7, 0.8, 0.9), **run_backtest_kwargs):
    """Pobiera dane Yahoo Finance do backtestu
    (get_market_data z trading_bot.py) - przydatne do porównania z wynikami
    z zewnętrznego dostawcy, albo gdy nie masz jeszcze skonfigurowanego źródła BID/ASK."""
    market_info = tb.MARKETS.get(market_name)
    if not market_info:
        raise ValueError(f"Nieznany rynek '{market_name}'. Dostępne: {list(tb.MARKETS.keys())}")

    print(f"Pobieram historię {market_name} z Yahoo Finance, interwał {interval}, zakres {range_period}...")
    data, source = tb.get_price_data(
        market_name, market_info['symbol'], interval=interval, range_period=range_period
    )
    if not data:
        raise RuntimeError("Nie udało się pobrać danych historycznych z dostępnych źródeł.")

    # Budujemy rekordy wierszami, zachowując timestampy i spójność OHLCV.
    fields = ('opens', 'highs', 'lows', 'prices', 'volumes')
    rows = zip(*(data.get(field, []) for field in fields))
    timestamps = data.get('timestamps', [])
    bars = []
    for index, (open_price, high, low, close, volume) in enumerate(rows):
        bar = {'open': open_price, 'high': high, 'low': low,
               'close': close, 'volume': volume}
        if index < len(timestamps):
            bar['timestamp'] = timestamps[index]
        bars.append(bar)
    if len(bars) < 61:
        raise RuntimeError(f"Za mało poprawnych świec do backtestu: {len(bars)} (źródło: {source}).")
    print(f"Pobrano {len(bars)} świec. Uruchamiam backtest...")
    results = run_backtest(bars, thresholds=thresholds, **run_backtest_kwargs)
    print_report(results)
    return results, bars


if __name__ == "__main__":
    print("Uruchamiam self-test na danych SYNTETYCZNYCH (tylko sprawdzenie mechaniki backtestu).")
    print("Wyniki na danych syntetycznych NIC nie mówią o realnej skuteczności strategii!\n")
    bars = generate_synthetic_data(n=800, seed=7)
    results = run_backtest(bars)
    print_report(results)
    print(
        "\nAby przetestować na prawdziwych danych:\n"
        "  Z Yahoo Finance (nie wymaga logowania):\n"
        "    from backtest import fetch_and_backtest_yahoo\n"
        "    results, bars = fetch_and_backtest_yahoo('APPLE', interval='60m', range_period='2y')"
    )


def load_xtb_cost_profile(market, path='cost_assumptions.json'):
    """Load the static XTB Standard cost snapshot without inventing unknown costs."""
    import json
    with open(path, encoding='utf-8') as handle:
        snapshot = json.load(handle)
    profile = snapshot.get('instruments', {}).get(market)
    if profile is None:
        raise ValueError(f'No XTB cost snapshot for instrument: {market}')
    return {
        'broker': snapshot.get('broker'),
        'account_type': snapshot.get('account_type'),
        'snapshot_date': snapshot.get('snapshot_date'),
        'instrument': market,
        'commission_bps_per_side': float(profile.get('commission_bps_per_side', 0.0)),
        'spread_bps': profile.get('spread_bps'),
        'slippage_bps_per_side': profile.get('slippage_bps_per_side'),
        'financing_daily_pct': dict(profile['financing_daily_pct']),
        'spread_source': 'Dukascopy historical BID/ASK proxy; XTB publishes variable spread only',
        'costs_complete': False,
    }


def run_portfolio_backtest(quote_bars, market, *, threshold=0.60, lookback=60,
                           atr_sl_mult=1.5, atr_tp_mult=2.5, max_bars=96,
                           cooldown_bars=5, pullback_gate=False,
                           cost_snapshot_path='cost_assumptions.json',
                           slippage_bps_per_side=None, initial_equity=1000.0,
                           risk_per_trade_pct=1.0, daily_loss_limit_r=2.0,
                           max_trades_per_day=3, eod_close=True,
                           weekend_close=True, session_timezone='Europe/Warsaw',
                           cost_mode='disabled'):
    """Run the deterministic scorer through the executable-quote portfolio engine.

    This is still a single-timeframe historical scorer (not the full live AI/MTF
    stack). The default cost-neutral mode executes at midpoint and excludes all
    costs. The legacy XTB cost snapshot is available only with cost_mode='included'.
    """
    from backtest_engine import simulate_portfolio
    from strategies.current import validate_pullback_entry

    if not quote_bars:
        raise ValueError('quote_bars must not be empty')
    mids = []
    for bar in quote_bars:
        bid_open, ask_open = float(bar['bid_open']), float(bar['ask_open'])
        bid_high, ask_high = float(bar['bid_high']), float(bar['ask_high'])
        bid_low, ask_low = float(bar['bid_low']), float(bar['ask_low'])
        bid_close, ask_close = float(bar['bid_close']), float(bar['ask_close'])
        mids.append({
            'open': (bid_open + ask_open) / 2.0,
            'high': (bid_high + ask_high) / 2.0,
            'low': (bid_low + ask_low) / 2.0,
            'close': (bid_close + ask_close) / 2.0,
            'volume': float(bar.get('volume', 0.0)),
        })

    profile = load_xtb_cost_profile(market, cost_snapshot_path)
    signals, last_signal_index = {}, -cooldown_bars - 1
    for index in range(lookback, len(mids) - 1):
        if index - last_signal_index < cooldown_bars:
            continue
        scored = _score_at_index(mids, index, lookback)
        if not scored:
            continue
        long_conf, short_conf, indicators = scored
        if max(long_conf, short_conf) < threshold:
            continue
        direction = 'LONG' if long_conf >= short_conf else 'SHORT'
        if pullback_gate:
            history = mids[max(0, index - 1):index + 1]
            if not validate_pullback_entry(
                direction, price=indicators['price'], sma20=indicators.get('sma20'),
                atr=indicators.get('atr'), rsi=indicators.get('rsi'),
                opens=[bar['open'] for bar in history],
                closes=[bar['close'] for bar in history],
            ):
                continue
        atr = float(indicators.get('atr') or 0.0)
        if atr <= 0 or not np.isfinite(atr):
            continue
        entry_reference = float(indicators['price'])
        signals[index] = {
            'direction': direction,
            'stop_loss': entry_reference - atr_sl_mult * atr if direction == 'LONG' else entry_reference + atr_sl_mult * atr,
            'take_profit': entry_reference + atr_tp_mult * atr if direction == 'LONG' else entry_reference - atr_tp_mult * atr,
            'confidence': max(long_conf, short_conf),
        }
        last_signal_index = index

    result = simulate_portfolio(
        quote_bars, signals, profile, max_bars=max_bars,
        slippage_bps_per_side=slippage_bps_per_side,
        daily_loss_limit_r=daily_loss_limit_r,
        max_trades_per_day=max_trades_per_day,
        eod_close=eod_close, weekend_close=weekend_close,
        session_timezone=session_timezone, initial_equity=initial_equity,
        risk_per_trade_pct=risk_per_trade_pct, cost_mode=cost_mode,
    )
    result.update({
        'market': market, 'signal_count': len(signals), 'threshold': threshold,
        'pullback_gate': pullback_gate, 'cost_profile': profile,
        'cost_mode': cost_mode, 'costs_applied': cost_mode != 'disabled',
        'slippage_status': ('disabled_by_research_policy' if cost_mode == 'disabled'
                            else 'unavailable_from_XTB_snapshot' if slippage_bps_per_side is None
                            else 'explicit_scenario'),
        'quote_source': 'Dukascopy BID/ASK proxy; not actual XTB fills',
    })
    return result
