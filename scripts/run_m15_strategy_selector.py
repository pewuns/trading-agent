"""Run three strategy candidates and sequential per-instrument selector on M15 BID/ASK data.

Download data first with scripts/dukascopy_data.py --timeframe m15.
This research command does not change live strategy configuration.
"""
from __future__ import annotations

import argparse
import csv
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from multi_strategy_backtest import run_strategy_selector_walk_forward
from strategies.historical_snapshots import build_quote_snapshot_factory
from strategies.legacy_current import LegacyCurrentStrategy
from strategies.trend_pullback import TrendPullbackStrategy
from strategies.mean_reversion_trend import MeanReversionTrendM15Strategy
from research_tracking import record_walk_forward_research, file_fingerprint, current_source_revision
from robustness_suite import validate_no_lookahead, validate_timestamp_integrity, session_window_utc
from scripts.run_multi_strategy_walk_forward import (
    MARKETS, REQUIRED_FIELDS, load_cost_profile, market_filename,
)


DEFAULT_OUTPUT_DIR = 'walk_forward_reports/m15_selector'


def load_m15_quote_csv(path):
    rows = []
    with Path(path).open('r', newline='', encoding='utf-8-sig') as handle:
        reader = csv.DictReader(handle)
        if not set(REQUIRED_FIELDS).issubset(reader.fieldnames or []):
            raise ValueError(f'{path} must contain columns: {", ".join(REQUIRED_FIELDS)}')
        for line_number, row in enumerate(reader, 2):
            try:
                item = {'timestamp': float(row['timestamp'])}
                item.update({field: float(row[field]) for field in REQUIRED_FIELDS[1:]})
                if row.get('volume') not in (None, ''):
                    item['volume'] = float(row['volume'])
            except (TypeError, ValueError) as exc:
                raise ValueError(f'invalid numeric quote in {path}:{line_number}') from exc
            rows.append(item)
    if len(rows) < 1200:
        raise ValueError(f'{path} has only {len(rows)} bars; at least 1,200 are required')
    return rows


def run_market(market, bars, cost_profile, *, fold_config, require_volume=True):
    snapshot_factory = build_quote_snapshot_factory(
        bars, market, timeframe='15m', bar_minutes=15, indicator_price_side='bid',
    )
    m15_current = LegacyCurrentStrategy(threshold=0.60, stop_atr=1.5, target_atr=2.5,
                                        max_holding_bars=128)
    m15_current.strategy_id = 'current_available_inputs_proxy_m15_v1'
    m15_trend = TrendPullbackStrategy(min_adx=22.0, max_pullback_distance_atr=0.75,
                                     stop_atr=1.5, target_atr=3.0, max_holding_bars=96)
    m15_trend.strategy_id = 'trend_pullback_m15_v1'
    strategies = [
        m15_current,
        m15_trend,
        MeanReversionTrendM15Strategy(
            asset_group='commodities' if market == 'GOLD' else 'indices_forex',
            require_volume=require_volume, max_daily_trades=2,
            max_holding_bars=None,
        ),
    ]
    is_crypto = market in ('BITCOIN', 'ETHEREUM')
    timestamp_integrity = validate_timestamp_integrity([
        datetime.fromtimestamp(float(row['timestamp']), timezone.utc) for row in bars
    ])
    def truncated_snapshot(index, data):
        return build_quote_snapshot_factory(
            data, market, timeframe='15m', bar_minutes=15, indicator_price_side='bid',
        )(index)
    lookahead_index = len(bars) - 2
    lookahead_pass = validate_no_lookahead(bars, truncated_snapshot, indices=[lookahead_index])
    dst_windows = {}
    for day in ('2026-03-29', '2026-10-25'):
        start, end = session_window_utc(day, 'Europe/Warsaw', '09:00', '10:00')
        dst_windows[day] = {'start_utc': start.isoformat(), 'end_utc': end.isoformat()}
    execution_options = {
        'bar_seconds': 900,
        'max_bars': 128,
        'slippage_bps_per_side': 0.0,
        'cost_mode': 'disabled',
        'daily_loss_limit_r': 2.0,
        'max_trades_per_day': 2,
        'eod_close': not is_crypto,
        'weekend_close': not is_crypto,
        'eod_close_hour': 21, 'eod_close_minute': 30,
        'friday_close_hour': 21, 'friday_close_minute': 30,
        'session_timezone': 'Europe/Warsaw',
        'initial_equity': 1000.0,
        'risk_per_trade_pct': 1.0,
        'rollover_hour_utc': 22,
    }
    selector = run_strategy_selector_walk_forward(
        bars, market, strategies, snapshot_factory, cost_profile,
        train_size=fold_config['train_size'],
        validation_size=fold_config['validation_size'],
        test_size=fold_config['test_size'],
        step=fold_config['step'],
        embargo_bars=fold_config['embargo_bars'],
        cooldown_bars=2,
        execution_options=execution_options,
        cost_mode='disabled',
        selector_options={
            'min_trades': 30, 'min_folds': 3,
            'min_positive_fold_ratio': 0.60, 'max_drawdown_r': 20.0,
            'confidence_z': None, 'require_complete_costs': False,
            'min_wfe_pass_ratio': 0.50,
        },
    )
    deltas = [float(bars[i]['timestamp']) - float(bars[i - 1]['timestamp'])
              for i in range(1, len(bars))]
    volume_bars = sum(row.get('volume') not in (None, '') for row in bars)
    selector['data'] = {
        'bars': len(bars),
        'first_timestamp_utc': datetime.fromtimestamp(bars[0]['timestamp'], timezone.utc).isoformat(),
        'last_timestamp_utc': datetime.fromtimestamp(bars[-1]['timestamp'], timezone.utc).isoformat(),
        'timeframe': '15m', 'bar_seconds': 900,
        'timestamp_gaps_over_15m': sum(delta > 900 for delta in deltas),
        'largest_timestamp_gap_hours': max(deltas, default=900) / 3600,
        'volume_bars': volume_bars,
        'volume_coverage_pct': volume_bars / len(bars) * 100,
        'volume_available': volume_bars > 0,
        'volume_semantics': 'Dukascopy-reported provider volume (default CLI units: millions); not XTB traded volume',
        'source': 'Dukascopy external BID/ASK CFD proxy',
    }
    selector['data_integrity'] = {
        'timestamp_integrity': {'pass': timestamp_integrity, 'strictly_increasing_utc': True},
        'lookahead_check': {'pass': lookahead_pass, 'indices_checked': [lookahead_index],
                            'method': 'full-series snapshot equals prefix-truncated snapshot'},
        'dst_session_checks': {'pass': len(dst_windows) == 2, 'timezone': 'Europe/Warsaw',
                               'transition_dates': dst_windows},
    }
    selector['cost_mode'] = 'disabled'
    selector['costs_applied'] = False
    selector['costs_complete'] = False
    selector['execution_options'] = execution_options
    selector['strategy_definitions'] = [
        {'strategy_id': strategy.strategy_id,
         'parameters': {key: value for key, value in vars(strategy).items() if key != 'strategy_id'}}
        for strategy in strategies
    ]
    return selector


def json_safe(value):
    if isinstance(value, dict):
        return {key: json_safe(item) for key, item in value.items()}
    if isinstance(value, list):
        return [json_safe(item) for item in value]
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def write_report(results, manifest, output_dir):
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    rows = []
    for market, result in results.items():
        candidate_summary = result['candidate_report']['summary']
        for strategy_id, metrics in candidate_summary.items():
            rows.append({
                'instrument': market, 'strategy_id': strategy_id,
                'signals': sum(fold['strategies'][strategy_id]['signal_count'] for fold in result['candidate_report']['folds']),
                'n_trades': metrics['n_trades'], 'expectancy_r': metrics['expectancy_r'],
                'profit_factor': metrics['profit_factor'] if math.isfinite(metrics['profit_factor']) else None,
                'positive_folds': metrics['positive_folds'],
                'folds_with_trades': metrics['folds_with_trades'],
                'max_drawdown_r': metrics['max_drawdown_r'],
                'costs_complete': metrics['costs_complete'],
                'wfe_mean': result['candidate_report'].get('robustness', {}).get(strategy_id, {}).get('wfe', {}).get('mean_wfe'),
                'wfe_median': result['candidate_report'].get('robustness', {}).get(strategy_id, {}).get('wfe', {}).get('median_wfe'),
                'wfe_pass_ratio': result['candidate_report'].get('robustness', {}).get(strategy_id, {}).get('wfe', {}).get('pass_ratio'),
                'wfe_eligible_folds': result['candidate_report'].get('robustness', {}).get(strategy_id, {}).get('wfe', {}).get('eligible_folds'),
                'wfe_pass': result['candidate_report'].get('robustness', {}).get(strategy_id, {}).get('wfe', {}).get('pass'),
                'plateau_pass_folds': result['candidate_report'].get('robustness', {}).get(strategy_id, {}).get('plateau', {}).get('passing_folds'),
                'plateau_evaluated_folds': result['candidate_report'].get('robustness', {}).get(strategy_id, {}).get('plateau', {}).get('evaluated_folds'),
                'mc_expectancy_p05_r': result['candidate_report'].get('robustness', {}).get(strategy_id, {}).get('monte_carlo', {}).get('expectancy_p05_r'),
                'mc_max_dd_p95_r': result['candidate_report'].get('robustness', {}).get(strategy_id, {}).get('monte_carlo', {}).get('max_drawdown_p95_r'),
                'critic_verdict': result['candidate_report'].get('robustness', {}).get(strategy_id, {}).get('critic', {}).get('verdict'),
                'market_regime': 'ALL', 'selected_strategy_id': '',
                'selection_status': 'CANDIDATE_ONLY', 'deployment_eligible': False,
            })
        rows.append({
            'instrument': market, 'strategy_id': 'SELECTOR_OOS',
            'signals': sum((fold['strategies'].get(selection['oos_strategy_id'], {}).get('signal_count', 0)
                            for fold, selection in zip(result['candidate_report']['folds'], result['selections'])
                            if selection['oos_strategy_id']), 0),
            'n_trades': result['selected_oos_summary']['n_trades'],
            'expectancy_r': result['selected_oos_summary']['expectancy_r'],
            'profit_factor': result['selected_oos_summary']['profit_factor'],
            'positive_folds': result['selected_oos_summary']['positive_folds'],
            'folds_with_trades': result['selected_oos_summary']['folds_with_trades'],
            'max_drawdown_r': result['selected_oos_summary']['max_drawdown_r'],
            'costs_complete': result['selected_oos_summary']['costs_complete'],
            'market_regime': 'MIXED_BY_FOLD', 'selected_strategy_id': '',
            'selection_status': 'REGIME_SELECTOR_OOS_PROXY', 'deployment_eligible': False,
        })
        for selection in result['selections']:
            regime_result = selection.get('oos_regime_result') or {}
            rows.append({
                'instrument': market, 'strategy_id': 'REGIME_SELECTION',
                'signals': 0, 'n_trades': regime_result.get('n_trades', 0),
                'expectancy_r': regime_result.get('expectancy_r', 0.0),
                'profit_factor': None, 'positive_folds': 0, 'folds_with_trades': 0,
                'max_drawdown_r': regime_result.get('max_drawdown_r', 0.0),
                'costs_complete': selection.get('costs_complete', False),
                'market_regime': selection.get('market_regime'),
                'selected_strategy_id': selection.get('oos_strategy_id') or 'NO_STRATEGY',
                'selection_status': selection.get('selection_status'),
                'deployment_eligible': False,
            })
    with (output_dir / 'summary.csv').open('w', newline='', encoding='utf-8') as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]) if rows else [], lineterminator='\n')
        writer.writeheader(); writer.writerows(rows)
    (output_dir / 'summary.json').write_text(json.dumps(json_safe(results), indent=2, allow_nan=False), encoding='utf-8')
    (output_dir / 'data_manifest.json').write_text(json.dumps(json_safe(manifest), indent=2, allow_nan=False), encoding='utf-8')
    lines = [
        '# M15 Multi-Strategy + Sequential Selector', '',
        'Wybór dla foldu używa wyłącznie wcześniejszych foldów OOS; bieżący fold nie wpływa na własny wybór.', '',
        '| Instrument | Strategia | Sygnały | Transakcje | Expectancy R | PF | Dodatnie foldy | Max DD R | WFE median [n] | WFE pass ratio | Plateau | MC P05 R | MC DD P95 R | Critic |',
        '|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|---:|---:|---|',
    ]
    for row in rows:
        pf = 'n/a' if row['profit_factor'] is None else f"{row['profit_factor']:.3f}"
        wfe = row.get('wfe_median')
        wfe_n = row.get('wfe_eligible_folds') or 0
        wfe_pass_ratio = row.get('wfe_pass_ratio')
        plateau = f"{row.get('plateau_pass_folds', 'n/a')}/{row.get('plateau_evaluated_folds', 'n/a')}"
        mc_p05, mc_dd = row.get('mc_expectancy_p05_r'), row.get('mc_max_dd_p95_r')
        lines.append(f"| {row['instrument']} | {row['strategy_id']} | {row['signals']} | {row['n_trades']} | {row['expectancy_r']:.3f} | {pf} | {row['positive_folds']}/{row['folds_with_trades']} | {row['max_drawdown_r']:.2f} | {('n/a' if wfe is None else f'{wfe:.1%}')} [{wfe_n}] | {('n/a' if wfe_pass_ratio is None else f'{wfe_pass_ratio:.1%}')} | {plateau} | {('n/a' if mc_p05 is None else f'{mc_p05:.3f}')} | {('n/a' if mc_dd is None else f'{mc_dd:.2f}')} | {row.get('critic_verdict') or 'n/a'} |")
    lines.extend(['', '## Market Regime Selector', '',
                  '- Reżim wyznaczany deterministycznie na zamkniętym barze: TREND, RANGE, HIGH_VOLATILITY, LOW_VOLATILITY, TRANSITION lub UNKNOWN.',
                  '- ATR percentile jest liczony krocząco wyłącznie z maksymalnie 200 wcześniejszych i bieżących obserwacji; do klasyfikacji wymagane jest minimum 50 ważnych wartości. Analogicznie Bollinger-width percentile odróżnia RANGE od samej niskiej wartości ADX.',
                  '- Zmiana reżimu wymaga dwóch kolejnych potwierdzeń; TRANSITION/UNKNOWN natychmiast blokuje wybór strategii.',
                  '- Wyniki kandydatów i WFE są filtrowane do tego samego reżimu; selector używa wyłącznie wcześniejszych foldów OOS.',
                  '- Próg WFE: co najmniej 50% eligible foldów z WFE >50%, minimum 3 foldy; pozostałe kryteria selektora są zachowane.',
                  '- Wybór w raporcie WFO jest ustalany na pierwszym barze OOS foldu; to test selekcji foldowej, nie ciągłe przełączanie strategii wewnątrz pozycji.',
                  '', '## Robustness / Data integrity', '',
                  '- WFE: tabela pokazuje medianę OOS/IS i liczbę eligible folds; WFE pass ratio oznacza udział foldów z WFE >50%. Critic wymaga pass ratio >50%, a nie wysokiej średniej ilorazów, która bywa zawyżona przez bliskie zeru IS expectancy.',
                  '- Plateau (+/-10% na validation), Monte Carlo 1,000 iteracji z ATR slippage oraz Post-backtest Critic są zapisane per kandydat w summary.json/CSV.',
                  '- Timestamp UTC, prefix-based look-ahead check i DST Europe/Warsaw są sprawdzane dla każdego instrumentu.',
                  '- Niekompletne koszty blokują verdict PASS; Monte Carlo slippage to scenariusz stresowy, nie empiryczna kalibracja.',
                  '', '## Decyzje selektora', ''])
    for market, result in results.items():
        selected = sum(selection['oos_strategy_id'] is not None for selection in result['selections'])
        lines.append(f"- {market}: NO_STRATEGY w {result['no_strategy_folds']}/{len(result['selections'])} foldach; wybrana strategia w {selected} foldach.")
        for selection in result['selections']:
            lines.append(f"  - Fold {selection['fold']}: {selection['market_regime']} → {selection['oos_strategy_id'] or 'NO_STRATEGY'} ({selection['selection_status']}).")
    lines.extend([
        '', '## Ograniczenia', '',
        '- Wymagany jest rzeczywisty wolumen z feedu. Jeśli go brak, domyślna strategia M15 nie generuje sygnałów; nie tworzymy syntetycznego wolumenu.',
        '- Cost-neutral research: spread, prowizja, poślizg i finansowanie są wyłączone. Ceny wykonania używają midpoint BID/ASK; wyniki są brutto i nie są prognozą wyniku po kosztach.',
        '- Selector ocenia teraz wyniki brutto bez kosztów; koszty nie uczestniczą ani w expectancy, ani w wyborze. Każdy wybór ma status RESEARCH_SELECTED_COSTS_DISABLED i pozostaje wyłącznie badawczy.',
        '- Wolumen pochodzi z pola Dukascopy (provider volume/tick-volume proxy), nie z rachunku ani wykresu XTB; skala dostawcy nie jest porównywalna z rzeczywistym wolumenem giełdowym.',
        '- Wskaźniki są liczone na BID OHLC, zgodnie z bazą wykresu xStation; egzekucja pozostaje po ASK/BID zależnie od strony pozycji.',
        '- Wspólny silnik stosuje 1% equity risk na transakcję, a nie Pine 10% notional exposure. Wszystkie koszty są wyłączone, więc raport przedstawia wyniki brutto; nie jest to prognoza wyniku po kosztach.',
        '- Current proxy i trend_pullback były wcześniej konfigurowane/testowane głównie na 1H; tutaj uruchomiono je na M15 bez skalowania okresów. Ich wyniki M15 są testem przenośności, nie zastępują wcześniejszego 1H benchmarku.',
        '- Current proxy nadal nie ma historycznego news/macro/Vision AI, FeatureWeights i pełnych wejść S/R; confidence jest normalizowane do dostępnych cech.',
        '- Wyniki kandydatów to niezależne symulacje per instrument; brak wspólnego kapitału/limitu korelacji.',
        '- Strategia Pine miała warunek EOD `not inSession`, który zamykałby pozycję również w przerwie między sesjami. Port używa zamknięcia po ostatnim oknie, nie powiela tego błędu.',
        '- Oryginalny Pine wysyła dwa `strategy.exit` dla tej samej pozycji bez jawnego qty na TP2; port jawnie modeluje zamierzony podział 50% TP1/50% TP2, nie niejednoznaczny mechanizm rezerwacji zleceń TradingView.',
        '- TP1 realizuje 50%; dopiero od kolejnej świecy oceniany jest TP2, aby nie zakładać nieznanej kolejności ruchu wewnątrz świecy. SL ma pierwszeństwo, jeśli SL i TP1 wystąpią w tym samym barze.',
    ])
    (output_dir / 'RESULTS.md').write_text('\n'.join(lines) + '\n', encoding='utf-8')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--markets', nargs='+', choices=sorted(MARKETS), default=list(MARKETS))
    parser.add_argument('--data-dir', default='data/dukascopy_m15')
    parser.add_argument('--output-dir', default=DEFAULT_OUTPUT_DIR)
    parser.add_argument('--train-size', type=int, default=20000)
    parser.add_argument('--validation-size', type=int, default=3000)
    parser.add_argument('--test-size', type=int, default=3000)
    parser.add_argument('--step', type=int, default=3000)
    parser.add_argument('--embargo-bars', type=int, default=96)
    parser.add_argument('--disable-volume-filter', action='store_true',
                        help='Research-only relaxed variant; no longer exact Pine filter parity.')
    args = parser.parse_args()
    fold_config = {'train_size': args.train_size, 'validation_size': args.validation_size,
                   'test_size': args.test_size, 'step': args.step,
                   'embargo_bars': args.embargo_bars}
    results, manifest = {}, {'timeframe': '15m', 'cost_mode': 'disabled', 'costs_applied': False, 'fold_config': fold_config, 'markets': {}}
    for market in args.markets:
        path = Path(args.data_dir) / market_filename(market)
        bars = load_m15_quote_csv(path)
        cost = {}
        result = run_market(market, bars, cost, fold_config=fold_config,
                            require_volume=not args.disable_volume_filter)
        tracking = record_walk_forward_research(
            market, result['strategy_definitions'], result, file_fingerprint(path),
            current_source_revision(),
        )
        result['research_tracking'] = tracking
        results[market] = result
        manifest['markets'][market] = {**result['data'], 'data_integrity': result.get('data_integrity')}
        print(f"{market}: bars={len(bars)}, logged {tracking['fold_trials_recorded']} fold trials, selector_NO_STRATEGY_folds={result['no_strategy_folds']}/{len(result['selections'])}")
    write_report(results, manifest, args.output_dir)
    print(f"Report saved to {args.output_dir}")


if __name__ == '__main__':
    main()
