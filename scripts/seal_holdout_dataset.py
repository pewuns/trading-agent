"""Seal a genuinely unseen future dataset for one-time hold-out evaluation.

The input must be stored outside the repository. Set SEALED_HOLDOUT_KEY in
this manual operator shell; it is intentionally not passed to the scheduled
agent workflow and must differ from STATE_ENCRYPTION_KEY.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sealed_holdout import seal_dataset


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', required=True, help='fresh holdout CSV stored outside the repository')
    parser.add_argument('--vault-dir', required=True, help='private vault directory, normally outside the repository')
    parser.add_argument('--instrument', required=True)
    parser.add_argument('--timeframe', required=True)
    parser.add_argument('--first-timestamp')
    parser.add_argument('--last-timestamp')
    args = parser.parse_args()
    key = os.environ.get('SEALED_HOLDOUT_KEY')
    if not key:
        parser.error('SEALED_HOLDOUT_KEY must be set in this manual operator environment')
    source_path = Path(args.source).resolve()
    vault_path = Path(args.vault_dir).resolve()
    project_root = ROOT.resolve()
    if source_path.is_relative_to(project_root) or vault_path.is_relative_to(project_root):
        parser.error('source data and sealed vault must both be stored outside the repository')
    result = seal_dataset(
        source_path, vault_path, key=key, instrument=args.instrument,
        timeframe=args.timeframe, first_timestamp=args.first_timestamp,
        last_timestamp=args.last_timestamp,
    )
    result.pop('sealed_path', None)
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
