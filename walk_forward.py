"""Leakage-conscious walk-forward evaluation helpers for strategy research."""
from backtest_engine import chronological_walk_forward_splits, IndexSplit


def summarize_r_multiples(r_multiples):
    values = [float(value) for value in r_multiples]
    if not values:
        return {'n_trades': 0, 'expectancy_r': 0.0, 'profit_factor': 0.0,
                'win_rate': 0.0, 'max_drawdown_r': 0.0, 'total_r': 0.0}
    wins = sum(value for value in values if value > 0)
    losses = -sum(value for value in values if value < 0)
    equity = peak = drawdown = 0.0
    for value in values:
        equity += value
        peak = max(peak, equity)
        drawdown = max(drawdown, peak - equity)
    return {
        'n_trades': len(values),
        'expectancy_r': sum(values) / len(values),
        'profit_factor': wins / losses if losses else (float('inf') if wins else 0.0),
        'win_rate': sum(value > 0 for value in values) / len(values),
        'max_drawdown_r': drawdown,
        'total_r': sum(values),
    }


def run_walk_forward(bars, *, train_model, evaluate, thresholds,
                     train_size, validation_size, test_size, step=None,
                     embargo_bars=0, min_validation_trades=5):
    """Fit on train, choose threshold on validation, report once on untouched test.

    ``train_model(train_bars)`` must return a model. ``evaluate(bars, model,
    threshold)`` returns a mapping with ``r_multiples`` (or a mapping with
    ``trades`` containing ``r_multiple``). Test bars are never passed to either
    training or threshold selection.
    """
    if not isinstance(embargo_bars, int) or embargo_bars < 0:
        raise ValueError('embargo_bars must be a non-negative integer')
    results = []
    splits = chronological_walk_forward_splits(
        len(bars), train_size=train_size, validation_size=validation_size,
        test_size=test_size, step=step,
    )
    for train, validation, test in splits:
        train_stop = train.stop - embargo_bars
        validation_start = validation.start + embargo_bars
        validation_stop = validation.stop - embargo_bars
        test_start = test.start + embargo_bars
        if train_stop <= train.start or validation_start >= validation_stop or test_start >= test.stop:
            continue
        train_rows = bars[train.start:train_stop]
        validation_rows = bars[validation_start:validation_stop]
        test_rows = bars[test_start:test.stop]
        model = train_model(train_rows)

        candidates = []
        for threshold in thresholds:
            validation_result = evaluate(validation_rows, model, threshold)
            metrics = _metrics(validation_result)
            if metrics['n_trades'] >= min_validation_trades:
                candidates.append((metrics['expectancy_r'], threshold, metrics))
        if not candidates:
            results.append({'status': 'insufficient_validation',
                             'train': train, 'validation': validation, 'test': test})
            continue
        _, selected_threshold, validation_metrics = max(candidates, key=lambda row: row[0])
        test_result = evaluate(test_rows, model, selected_threshold)
        results.append({
            'status': 'evaluated', 'train': train, 'validation': validation, 'test': test,
            'selected_threshold': selected_threshold,
            'validation_metrics': validation_metrics,
            'test_metrics': _metrics(test_result),
        })
    return results


def _metrics(result):
    if 'r_multiples' in result:
        values = result['r_multiples']
    else:
        values = [trade['r_multiple'] for trade in result.get('trades', [])]
    return summarize_r_multiples(values)
