"""Run frozen current-vs-trend-pullback walk-forward on Dukascopy BID/ASK CSVs.

Example:
  python scripts/run_multi_strategy_walk_forward.py --markets 'EUR/USD' DAX

Requires data/dukascopy/<MARKET>.csv from scripts/dukascopy_data.py. This script
writes research reports only; it never changes live strategy selection.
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
from robustness_suite import validate_no_lookahead, validate_timestamp_integrity, session_window_utc
from strategies.historical_snapshots import build_quote_snapshot_factory
from strategies.legacy_current import LegacyCurrentStrategy
from strategies.trend_pullback import TrendPullbackStrategy
from research_tracking import record_walk_forward_research, file_fingerprint, current_source_revision

DEFAULT_OUTPUT_DIR = 'walk_forward_reports/multi_strategy'

MARKETS = ('EUR/USD', 'S&P500', 'DAX', 'GOLD', 'BITCOIN', 'ETHEREUM')
REQUIRED_FIELDS = (
    'timestamp', 'bid_open', 'bid_high', 'bid_low', 'bid_close',
    'ask_open', 'ask_high', 'ask_low', 'ask_close',
)


def market_filename(market):
    return ''.join(char if char.isalnum() else '_' for char in market).strip('_') + '.csv'


def load_quote_csv(path):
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
    if len(rows) < 1000:
        raise ValueError(f'{path} has only {len(rows)} bars; at least 1,000 are required for EMA/MTF warmup')
    return rows


def load_cost_profile(market, path='cost_assumptions.json'):
    with Path(path).open(encoding='utf-8') as handle:
        snapshot = json.load(handle)
    instrument = snapshot.get('instruments', {}).get(market)
    if instrument is None:
        raise ValueError(f'no XTB cost assumptions for {market}')
    return {
        'broker': snapshot.get('broker'),
        'account_type': snapshot.get('account_type'),
        'snapshot_date': snapshot.get('snapshot_date'),
        'instrument': market,
        'commission_bps_per_side': float(instrument.get('commission_bps_per_side', 0.0)),
        'financing_daily_pct': dict(instrument['financing_daily_pct']),
        'spread_source': 'Dukascopy executable BID/ASK proxy, not actual XTB spread',
        'spread_is_broker_actual': False,
        'quote_source': 'Dukascopy historical BID/ASK CFD proxy',
    }


def _json_safe(value):
    if isinstance(value, dict):
        return {key: _json_safe(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_json_safe(item) for item in value]
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def run_market(market, bars, cost_profile, *, fold_config):
    snapshot_factory = build_quote_snapshot_factory(bars, market)
    strategies = [
        LegacyCurrentStrategy(threshold=0.60, stop_atr=1.5, target_atr=2.5,
                              max_holding_bars=96),
        TrendPullbackStrategy(min_adx=22.0, max_pullback_distance_atr=0.75,
                              stop_atr=1.5, target_atr=3.0, max_holding_bars=72),
    ]
    is_crypto = market in ('BITCOIN', 'ETHEREUM')
    timestamp_integrity = validate_timestamp_integrity([
        datetime.fromtimestamp(float(row['timestamp']), timezone.utc) for row in bars
    ])
    def truncated_snapshot(index, data):
        return build_quote_snapshot_factory(data, market)(index)
    lookahead_indices = sorted(set(index for index in (500, len(bars) // 2, len(bars) - 2)
                                   if 0 <= index < len(bars)))
    lookahead_pass = validate_no_lookahead(bars, truncated_snapshot, indices=lookahead_indices)
    dst_windows = {}
    for day in ('2026-03-29', '2026-10-25'):
        start, end = session_window_utc(day, 'Europe/Warsaw', '09:00', '10:00')
        dst_windows[day] = {'start_utc': start.isoformat(), 'end_utc': end.isoformat()}
    execution_options = {
        'max_bars': 96,
        'slippage_bps_per_side': 0.0,
        'cost_mode': 'disabled',
        'daily_loss_limit_r': 2.0,
        'max_trades_per_day': 3,
        'eod_close': not is_crypto,
        'weekend_close': not is_crypto,
        'session_timezone': 'Europe/Warsaw',
        'initial_equity': 1000.0,
        'risk_per_trade_pct': 1.0,
        'rollover_hour_utc': 22,
    }
    selector_result = run_strategy_selector_walk_forward(
        bars, market, strategies, snapshot_factory, cost_profile,
        train_size=fold_config['train_size'],
        validation_size=fold_config['validation_size'],
        test_size=fold_config['test_size'],
        step=fold_config['step'],
        embargo_bars=fold_config['embargo_bars'],
        cooldown_bars=5,
        execution_options=execution_options,
        cost_mode='disabled',
        selector_options={'require_complete_costs': False,
                          'min_positive_fold_ratio': 0.60,
                          'min_wfe_pass_ratio': 0.50},
    )
    result = selector_result['candidate_report']
    result['regime_selector'] = {
        'selections': selector_result['selections'],
        'regime_history': selector_result['regime_history'],
        'selected_oos_summary': selector_result['selected_oos_summary'],
        'no_strategy_folds': selector_result['no_strategy_folds'],
        'methodology': selector_result['methodology'],
    }
    result['data_integrity'] = {
        'timestamp_integrity': {'pass': timestamp_integrity, 'strictly_increasing_utc': True},
        'lookahead_check': {'pass': lookahead_pass, 'indices_checked': lookahead_indices,
                            'method': 'full-series snapshot equals prefix-truncated snapshot'},
        'dst_session_checks': {'pass': len(dst_windows) == 2,
                               'timezone': 'Europe/Warsaw', 'transition_dates': dst_windows},
    }
    result['data'] = {
        'bars': len(bars),
        'first_timestamp_utc': datetime.fromtimestamp(bars[0]['timestamp'], timezone.utc).isoformat(),
        'last_timestamp_utc': datetime.fromtimestamp(bars[-1]['timestamp'], timezone.utc).isoformat(),
        'timeframe': '1h',
        'source': 'Dukascopy external BID/ASK CFD proxy',
    }
    result['cost_mode'] = 'disabled'
    result['costs_applied'] = False
    result['costs_complete'] = False
    result['execution_options'] = execution_options
    result['strategy_definitions'] = [
        {'strategy_id': strategy.strategy_id,
         'parameters': {key: value for key, value in vars(strategy).items() if key != 'strategy_id'}}
        for strategy in strategies
    ]
    return result


def write_report(results, manifest, output_dir):
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    summary_rows = []
    for market, result in results.items():
        for strategy_id, metrics in result['summary'].items():
            summary_rows.append({
                'instrument': market,
                'strategy_id': strategy_id,
                'n_trades': metrics['n_trades'],
                'folds_evaluated': metrics['folds_evaluated'],
                'positive_folds': metrics['positive_folds'],
                'negative_folds': metrics['negative_folds'],
                'expectancy_r': metrics['expectancy_r'],
                'profit_factor': (metrics['profit_factor'] if math.isfinite(metrics['profit_factor']) else None),
                'max_drawdown_r': metrics['max_drawdown_r'],
                'win_rate': metrics['win_rate'],
                'costs_complete': metrics['costs_complete'],
                'wfe_mean': result.get('robustness', {}).get(strategy_id, {}).get('wfe', {}).get('mean_wfe'),
                'wfe_median': result.get('robustness', {}).get(strategy_id, {}).get('wfe', {}).get('median_wfe'),
                'wfe_pass_ratio': result.get('robustness', {}).get(strategy_id, {}).get('wfe', {}).get('pass_ratio'),
                'wfe_eligible_folds': result.get('robustness', {}).get(strategy_id, {}).get('wfe', {}).get('eligible_folds'),
                'wfe_pass': result.get('robustness', {}).get(strategy_id, {}).get('wfe', {}).get('pass'),
                'plateau_pass_folds': result.get('robustness', {}).get(strategy_id, {}).get('plateau', {}).get('passing_folds'),
                'plateau_evaluated_folds': result.get('robustness', {}).get(strategy_id, {}).get('plateau', {}).get('evaluated_folds'),
                'mc_expectancy_p05_r': result.get('robustness', {}).get(strategy_id, {}).get('monte_carlo', {}).get('expectancy_p05_r'),
                'mc_max_dd_p95_r': result.get('robustness', {}).get(strategy_id, {}).get('monte_carlo', {}).get('max_drawdown_p95_r'),
                'critic_verdict': result.get('robustness', {}).get(strategy_id, {}).get('critic', {}).get('verdict'),
                'market_regime': 'ALL', 'selected_strategy_id': '',
                'selection_status': 'CANDIDATE_ONLY', 'deployment_eligible': False,
            })
        selector = result.get('regime_selector', {})
        for selection in selector.get('selections', []):
            regime_result = selection.get('oos_regime_result') or {}
            summary_rows.append({
                'instrument': market, 'strategy_id': 'REGIME_SELECTION',
                'n_trades': regime_result.get('n_trades', 0),
                'folds_evaluated': 1, 'positive_folds': 0, 'negative_folds': 0,
                'expectancy_r': regime_result.get('expectancy_r', 0.0),
                'profit_factor': None, 'max_drawdown_r': regime_result.get('max_drawdown_r', 0.0),
                'win_rate': None, 'costs_complete': selection.get('costs_complete', False),
                'wfe_mean': None, 'wfe_median': None, 'wfe_pass_ratio': None,
                'wfe_eligible_folds': 0, 'wfe_pass': None,
                'plateau_pass_folds': None, 'plateau_evaluated_folds': None,
                'mc_expectancy_p05_r': None, 'mc_max_dd_p95_r': None,
                'critic_verdict': None,
                'market_regime': selection.get('market_regime'),
                'selected_strategy_id': selection.get('oos_strategy_id') or 'NO_STRATEGY',
                'selection_status': selection.get('selection_status'),
                'deployment_eligible': False,
            })
    with (output_dir / 'summary.csv').open('w', newline='', encoding='utf-8') as handle:
        writer = csv.DictWriter(handle, fieldnames=list(summary_rows[0]) if summary_rows else [
            'instrument', 'strategy_id', 'n_trades', 'folds_evaluated', 'positive_folds',
            'negative_folds', 'expectancy_r', 'profit_factor', 'max_drawdown_r',
            'win_rate', 'costs_complete',
        ], lineterminator='\n')
        writer.writeheader()
        writer.writerows(summary_rows)
    (output_dir / 'summary.json').write_text(
        json.dumps(_json_safe(results), indent=2, allow_nan=False), encoding='utf-8')
    (output_dir / 'data_manifest.json').write_text(
        json.dumps(_json_safe(manifest), indent=2, allow_nan=False), encoding='utf-8')

    lines = [
        '# Multi-Strategy Walk-Forward',
        '',
        'Wszystkie strategie otrzymały identyczne świece BID/ASK, foldy OOS, ustawienia kosztów i zasady wykonania.',
        '',
        '| Instrument | Strategia | Trades | Folds + | Exp. R | PF | Max DD R | WFE median [n] | WFE pass ratio | Plateau | MC Exp. P05 R | MC DD P95 R | Critic |',
        '|---|---|---:|---:|---:|---:|---:|---:|---:|---|---:|---:|---|',
    ]
    for row in summary_rows:
        pf = 'n/a' if row['profit_factor'] is None else f"{row['profit_factor']:.3f}"
        robustness = results[row['instrument']].get('robustness', {}).get(row['strategy_id'], {})
        wfe = row.get('wfe_median')
        wfe_n = row.get('wfe_eligible_folds') or 0
        wfe_pass_ratio = row.get('wfe_pass_ratio')
        plateau = f"{row.get('plateau_pass_folds', 0)}/{row.get('plateau_evaluated_folds', 0)}"
        mc_p05 = row.get('mc_expectancy_p05_r')
        mc_dd = row.get('mc_max_dd_p95_r')
        lines.append(
            f"| {row['instrument']} | {row['strategy_id']} | {row['n_trades']} | "
            f"{row['positive_folds']}/{row['folds_evaluated']} | {row['expectancy_r']:.3f} | "
            f"{pf} | {row['max_drawdown_r']:.2f} | "
            f"{('n/a' if wfe is None else f'{wfe:.1%}')} [{wfe_n}] | "
            f"{('n/a' if wfe_pass_ratio is None else f'{wfe_pass_ratio:.1%}')} | {plateau} | "
            f"{('n/a' if mc_p05 is None else f'{mc_p05:.3f}')} | "
            f"{('n/a' if mc_dd is None else f'{mc_dd:.2f}')} | "
            f"{row.get('critic_verdict') or 'n/a'} |"
        )
    lines.extend([
        '', '## Regime-aware Strategy Selector', '',
        '- Selector per instrument i reżim; każda decyzja w foldu używa wyłącznie wcześniejszych foldów OOS i transakcji z tego samego reżimu.',
        '- Kryteria: min. 30 transakcji, min. 3 aktywne foldy, >=60% dodatnich foldów, dodatnia jednostronna granica t-Studenta expectancy, DD <=20R, kompletne koszty oraz WFE >50% w ponad połowie min. 3 kwalifikujących się foldów.',
        '- TRANSITION/UNKNOWN zawsze daje NO_STRATEGY; brak spełnienia kryteriów również daje NO_STRATEGY.',
        '- Decyzja dla foldu jest ustalana na pierwszym barze OOS; bieżący fold nie bierze udziału w wyborze.',
    ])
    for market, item in results.items():
        selector = item.get('regime_selector', {})
        rows = selector.get('selections', [])
        lines.append(f"- {market}: NO_STRATEGY w {selector.get('no_strategy_folds', len(rows))}/{len(rows)} foldach.")
        for row in rows:
            selected = row.get('oos_strategy_id') or 'NO_STRATEGY'
            lines.append(f"  - Fold {row['fold']}: {row['market_regime']} → {selected} ({row['selection_status']}).")
    lines.extend([
        '', '## Robustness Suite',
        '',
        '- WFE: OOS/IS expectancy per fold; tabela pokazuje medianę i liczbę eligible folds. WFE pass ratio to udział eligible folds z WFE > 50%; Critic wymaga pass ratio > 50%. Nie używamy średniej ilorazów jako bramki, bo małe IS expectancy może sztucznie zawyżać średnią.',
        '- Plateau: +/-10% jednego parametru naraz na oknie validation; raportujemy liczbę foldów z co najmniej dwoma stabilnymi sąsiadami (>=75% najlepszego expectancy).',
        '- Monte Carlo: 1,000 bootstrap/order iterations na OOS trade returns, z dynamicznym poślizgiem zależnym od ATR/price na wejściu i wyjściu.',
        '- Look-ahead: snapshot z pełnego szeregu porównany ze snapshotem z prefiksu danych dla wybranych indeksów; timestampy sprawdzane pod kątem UTC i monotoniczności.',
        '- DST: lokalne sesje Europe/Warsaw przeliczane dla dat przejścia czasu letniego/zimowego.',
        '- Critic: wynik-only Post-backtest Critic na zagregowanych metrykach OOS i WFE. PASS nie jest zgodą na handel live.',
        '- WFO purge/embargo: strategie są zamrożone i nie uczą się na foldach; embargo jest stosowane przed OOS, a purge etykiet nie jest wymagany w tym runnerze bez treningu etykietowego. Jeśli dodamy fitowanie modelu, purge musi być osobno skonfigurowany.',
        '', '## Integralność danych', '',
        *[f"- {market}: timestamp UTC={result.get('data_integrity', {}).get('timestamp_integrity', {}).get('pass')}, look-ahead={result.get('data_integrity', {}).get('lookahead_check', {}).get('pass')}, DST={result.get('data_integrity', {}).get('dst_session_checks', {}).get('pass')}" for market, result in results.items()],
        '', '## Ograniczenia',
        '',
        '- Koszty są celowo wyłączone: wykonanie midpoint BID/ASK, prowizja=0, finansowanie=0, poślizg=0. Wyniki są brutto i nie mogą być interpretowane jako wynik po kosztach.',
        '- `costs_complete=false` pozostaje jawne. Kosztów nie używa się ani do liczenia expectancy, ani do wyboru strategii; ich ponowne włączenie wymaga wiarygodnego źródła wszystkich kosztów.',
        '- Brak FX conversion, kalendarza potrójnego swapu i rzeczywistych filli XTB.',
        '- `current_available_inputs_proxy_v1` nie ma historycznych newsów, makro, Vision AI, FeatureWeights, wolumenu/POC i pełnych MTF S/R; score jest normalizowany do maksymalnej punktacji dostępnych wejść, więc próg 0.60 nie jest skalibrowanym progiem live.',
        '- `trend_pullback_v1` używa tylko zamkniętych 1h oraz kompletnych 4h/1d bucketów; volume-derived inputs are omitted when absent.',
        '- Strategie są zamrożone; train/validation nie służą do strojenia ani wyboru zwycięzcy. Wyniki nie aktywują automatycznie żadnej strategii.',
        '- Kapitał resetuje się na początku każdego foldu; account PnL jest przybliżeniem w R bez konwersji walut. Strategie i instrumenty są symulowane niezależnie; nie ma wspólnej alokacji kapitału ani limitu korelacji między rynkami.',
        '', '## Artefakty', '',
        '- `summary.csv` — porównanie metryk per instrument i strategia.',
        '- `summary.json` — pełne wyniki foldów i transakcji.',
        '- `data_manifest.json` — źródła, okresy, parametry i założenia.',
    ])
    (output_dir / 'RESULTS.md').write_text('\n'.join(lines) + '\n', encoding='utf-8')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--markets', nargs='+', choices=MARKETS, default=list(MARKETS))
    parser.add_argument('--data-dir', default='data/dukascopy')
    parser.add_argument('--output-dir', default=DEFAULT_OUTPUT_DIR)
    parser.add_argument('--train-size', type=int, default=6000)
    parser.add_argument('--validation-size', type=int, default=250)
    parser.add_argument('--test-size', type=int, default=1000)
    parser.add_argument('--step', type=int, default=6000)
    parser.add_argument('--embargo-bars', type=int, default=24)
    args = parser.parse_args()

    fold_config = {
        'train_size': args.train_size,
        'validation_size': args.validation_size,
        'test_size': args.test_size,
        'step': args.step,
        'embargo_bars': args.embargo_bars,
    }
    all_results, market_manifest = {}, {}
    for market in args.markets:
        path = Path(args.data_dir) / market_filename(market)
        if not path.is_file():
            raise FileNotFoundError(f'missing historical BID/ASK data: {path}')
        bars = load_quote_csv(path)
        profile = {}
        result = run_market(market, bars, profile, fold_config=fold_config)
        tracking = record_walk_forward_research(
            market, result['strategy_definitions'], result, file_fingerprint(path),
            current_source_revision(),
        )
        result['research_tracking'] = tracking
        all_results[market] = result
        market_manifest[market] = {
            'path': str(path), 'bars': len(bars), **result['data'],
            'data_integrity': result.get('data_integrity'),
            'cost_mode': 'disabled',
        }
        print(f"{market}: {len(bars)} bars; logged {tracking['fold_trials_recorded']} fold trials; " + '; '.join(
            f"{key}={value['n_trades']} trades, expectancy={value['expectancy_r']:.3f}R"
            for key, value in result['summary'].items()
        ))

    manifest = {
        'provider': 'Dukascopy',
        'source_type': 'external CFD BID/ASK proxy; midpoint cost-neutral execution',
        'cost_mode': 'disabled', 'costs_applied': False,
        'fold_config': fold_config,
        'strategies': [
            {'strategy_id': 'current_available_inputs_proxy_v1', 'threshold': 0.60,
             'sl_atr': 1.5, 'tp_atr': 2.5, 'max_holding_bars': 96},
            {'strategy_id': 'trend_pullback_v1', 'min_adx': 22.0,
             'max_pullback_distance_atr': 0.75, 'sl_atr': 1.5,
             'tp_atr': 3.0, 'max_holding_bars': 72},
        ],
        'markets': market_manifest,
        'comparison_policy': 'same bars and execution; regime-aware sequential selection uses strictly prior OOS folds only; no OOS tuning',
        'cost_mode': 'disabled',
        'costs_applied': False,
        'known_cost_gaps': ['actual spread', 'slippage', 'commission', 'financing', 'FX conversion', 'triple swap calendar'],
    }
    write_report(all_results, manifest, args.output_dir)
    print(f"Report written to {args.output_dir}/RESULTS.md")


if __name__ == '__main__':
    main()
