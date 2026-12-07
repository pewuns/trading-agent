"""Freeze a regime-to-strategy map from a Stage-5 sequential selector report.

Example:
  python scripts/freeze_shadow_selection.py --report walk_forward_reports_multi_strategy/summary.json \
      --instrument DAX --output shadow_selection_DAX.json
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from shadow_mode import freeze_shadow_selection


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report', required=True, help='Stage-5 summary.json')
    parser.add_argument('--instrument', required=True)
    parser.add_argument('--output', required=True)
    parser.add_argument('--min-folds', type=int, default=3)
    parser.add_argument('--min-selection-ratio', type=float, default=0.75)
    parser.add_argument('--cost-mode', choices=('disabled', 'included'))
    args = parser.parse_args()

    report_path = Path(args.report)
    report = json.loads(report_path.read_text(encoding='utf-8'))
    if args.instrument not in report:
        raise KeyError(f'instrument {args.instrument!r} is absent from {report_path}')
    instrument_result = report[args.instrument]
    selections = instrument_result.get('selections')
    if selections is None:
        selections = instrument_result.get('regime_selector', {}).get('selections')
    if not isinstance(selections, list):
        raise ValueError('report does not contain sequential regime selector selections')
    definitions = instrument_result.get('strategy_definitions', [])
    strategy_ids = [item['strategy_id'] for item in definitions if item.get('strategy_id')]
    if not strategy_ids:
        raise ValueError('report has no frozen strategy definitions')

    data = instrument_result.get('data', {})
    activation_timestamp = data.get('last_timestamp_utc')
    if not activation_timestamp:
        raise ValueError('Stage-5 report is missing data.last_timestamp_utc; cannot define a forward-only shadow start')
    cost_mode = args.cost_mode or instrument_result.get('cost_mode') or report.get('cost_mode')
    if cost_mode != 'disabled':
        raise ValueError('Stage-5 report must explicitly declare cost_mode=disabled before freezing Shadow selection')
    manifest = freeze_shadow_selection(
        selections, strategy_ids, min_folds=args.min_folds,
        min_selection_ratio=args.min_selection_ratio,
        activation_after_bar_timestamp=activation_timestamp,
        cost_mode=cost_mode,
    )
    manifest['source_report'] = str(report_path)
    manifest['source_report_sha256'] = __import__('hashlib').sha256(
        report_path.read_bytes()).hexdigest()
    # Source provenance is part of the immutable manifest digest.
    manifest.pop('manifest_sha256')
    payload = json.dumps(manifest, sort_keys=True, separators=(',', ':'))
    manifest['manifest_sha256'] = __import__('hashlib').sha256(payload.encode('utf-8')).hexdigest()
    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(manifest, indent=2, sort_keys=True), encoding='utf-8')
    print(json.dumps({
        'instrument': args.instrument,
        'output': str(output_path),
        'selection_by_regime': manifest['selection_by_regime'],
        'diagnostics': manifest['diagnostics'],
        'deployment_eligible': False,
    }, indent=2))


if __name__ == '__main__':
    main()
