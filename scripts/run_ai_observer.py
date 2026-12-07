"""Run AI Observer on a pre-outcome JSONL signal fixture or forward-only batch.

Input JSONL must contain one point-in-time signal per line. Outcome fields are
stripped before the model call. No strategy, order, or broker interface exists.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ai_observer import AIObserver, AppendOnlyAuditLog, mistral_evaluator_from_env


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--signals", required=True, help="Pre-outcome JSONL input")
    parser.add_argument("--audit-log", required=True, help="Append-only observer JSONL ledger")
    parser.add_argument("--output", help="Optional JSONL export of observer records")
    parser.add_argument("--model", default=None)
    args = parser.parse_args()

    evaluator = mistral_evaluator_from_env()
    if args.model:
        evaluator.model = args.model
    log = AppendOnlyAuditLog(args.audit_log)
    observer = AIObserver(evaluator, model=evaluator.model, audit_log=log)
    outputs = []
    for line_number, line in enumerate(Path(args.signals).read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        signal = json.loads(line)
        outputs.append(observer.evaluate(signal))
    if args.output:
        Path(args.output).parent.mkdir(parents=True, exist_ok=True)
        with Path(args.output).open("w", encoding="utf-8") as handle:
            for item in outputs:
                handle.write(json.dumps(item, sort_keys=True, ensure_ascii=False) + "\n")
    print(json.dumps({"evaluated": len(outputs), "audit_log": args.audit_log,
                      "integrity": log.verify(), "execution_enabled": False,
                      "deployment_eligible": False}, indent=2))


if __name__ == "__main__":
    main()
