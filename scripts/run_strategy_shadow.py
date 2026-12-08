"""Run one deterministic strategy-shadow cycle; never places broker orders.

Example:
  python scripts/run_strategy_shadow.py --market DAX --timeframe 1h \
      --data-file data/dukascopy/DAX.csv --selection-manifest shadow_selection_DAX.json
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from shadow_mode import run_shadow_cycle
from state_paths import state_path
from strategies.historical_snapshots import build_quote_snapshot_factory
from strategies.legacy_current import LegacyCurrentStrategy
from strategies.trend_pullback import TrendPullbackStrategy
from strategies.mean_reversion_trend import MeanReversionTrendM15Strategy
from strategies.interface import StrategyContext
from scripts.run_multi_strategy_walk_forward import (
    MARKETS, load_quote_csv, market_filename,
)
from scripts.run_m15_strategy_selector import load_m15_quote_csv


def _safe(value):
    if isinstance(value, dict):
        return {key: _safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_safe(item) for item in value]
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def build_strategies(market, timeframe):
    if timeframe == '1h':
        return [
            LegacyCurrentStrategy(threshold=0.60, stop_atr=1.5, target_atr=2.5,
                                  max_holding_bars=96),
            TrendPullbackStrategy(min_adx=22.0, max_pullback_distance_atr=0.75,
                                  stop_atr=1.5, target_atr=3.0, max_holding_bars=72),
        ]
    current = LegacyCurrentStrategy(threshold=0.60, stop_atr=1.5, target_atr=2.5,
                                    max_holding_bars=128)
    current.strategy_id = 'current_available_inputs_proxy_m15_v1'
    trend = TrendPullbackStrategy(min_adx=22.0, max_pullback_distance_atr=0.75,
                                  stop_atr=1.5, target_atr=3.0, max_holding_bars=96)
    trend.strategy_id = 'trend_pullback_m15_v1'
    return [
        current,
        trend,
        MeanReversionTrendM15Strategy(
            asset_group='commodities' if market == 'GOLD' else 'indices_forex',
            require_volume=True, max_daily_trades=2, max_holding_bars=None,
        ),
    ]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--market', required=True, choices=sorted(MARKETS))
    parser.add_argument('--timeframe', choices=('1h', '15m'), default='1h')
    parser.add_argument('--data-file')
    parser.add_argument('--selection-manifest', required=True)
    parser.add_argument('--ledger')
    parser.add_argument('--cycle-id')
    parser.add_argument('--summary-output')
    args = parser.parse_args()

    data_dir = 'data/dukascopy' if args.timeframe == '1h' else 'data/dukascopy_m15'
    data_path = Path(args.data_file or (Path(data_dir) / market_filename(args.market)))
    bars = load_quote_csv(data_path) if args.timeframe == '1h' else load_m15_quote_csv(data_path)
    manifest_path = Path(args.selection_manifest)
    selection_manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
    strategies = build_strategies(args.market, args.timeframe)
    if args.timeframe == '1h':
        snapshot_factory = build_quote_snapshot_factory(
            bars, args.market, timeframe='1h', bar_minutes=60,
            indicator_price_side='mid',
        )
        bar_seconds = 3600
        max_bars, daily_trades = 96, 3
        close_hour, close_minute = 22, 30
    else:
        snapshot_factory = build_quote_snapshot_factory(
            bars, args.market, timeframe='15m', bar_minutes=15,
            indicator_price_side='bid',
        )
        bar_seconds = 900
        max_bars, daily_trades = 128, 2
        close_hour, close_minute = 21, 30
    is_crypto = args.market in ('BITCOIN', 'ETHEREUM')
    cost_profile = {}
    ledger_path = Path(args.ledger or
                       (Path('shadow_strategy_ledger') / f'{args.market.replace("/", "_")}_{args.timeframe}.jsonl'))
    result = run_shadow_cycle(
        bars, args.market, strategies, snapshot_factory, cost_profile,
        selection_manifest, ledger_path, cycle_id=args.cycle_id,
        context=StrategyContext(risk_fraction=0.01),
        execution_options={
            'bar_seconds': bar_seconds, 'max_bars': max_bars,
            'slippage_bps_per_side': 0.0,
            'cost_mode': 'disabled',
            'daily_loss_limit_r': None, 'max_trades_per_day': None,
            'apply_strategy_daily_limit': False,
            'eod_close': not is_crypto, 'weekend_close': not is_crypto,
            'eod_close_hour': close_hour, 'eod_close_minute': close_minute,
            'friday_close_hour': 21, 'friday_close_minute': 30,
            'session_timezone': 'Europe/Warsaw',
            'initial_equity': 1000.0, 'risk_per_trade_pct': 1.0,
            'rollover_hour_utc': 22,
        },
    )
    summary = {
        key: result[key] for key in (
            'mode', 'instrument', 'timeframe', 'as_of', 'cycle_id',
            'latest_regime', 'selection_by_regime', 'signal_count',
            'trade_count', 'open_position_count', 'events_appended',
            'ledger_event_count', 'ledger_path', 'costs_complete',
            'cost_mode', 'costs_applied', 'risk_layer',
            'execution_enabled', 'notifications_enabled', 'broker_calls',
            'deployment_eligible',
        )
    }
    output = json.dumps(_safe(summary), indent=2, allow_nan=False)
    print(output)
    if args.summary_output:
        Path(args.summary_output).write_text(output + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
