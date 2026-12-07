"""Compare AI Observer output against deterministic decisions for identical signals."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ai_observer import compare_selections


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--observer-records", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    records = [json.loads(line) for line in
               Path(args.observer_records).read_text(encoding="utf-8").splitlines()
               if line.strip()]
    report = compare_selections(records)
    Path(args.output).parent.mkdir(parents=True, exist_ok=True)
    Path(args.output).write_text(json.dumps(report, indent=2, sort_keys=True) + "\n",
                                 encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
