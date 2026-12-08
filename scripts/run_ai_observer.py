"""Run AI Observer on pre-outcome JSONL snapshots; no order/broker interface."""
from __future__ import annotations
import argparse,json
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path: sys.path.insert(0,str(ROOT))
from ai_observer import AIObserver,AppendOnlyAuditLog,mistral_evaluator_from_env

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--signals",required=True); parser.add_argument("--audit-log",required=True)
    parser.add_argument("--output"); parser.add_argument("--model")
    args=parser.parse_args()
    evaluator=mistral_evaluator_from_env()
    if args.model:
        evaluator.model=args.model
        if hasattr(evaluator, 'models'):
            evaluator.models['mistral']=args.model
    log=AppendOnlyAuditLog(args.audit_log)
    observer=AIObserver(evaluator,model=evaluator.model,audit_log=log)
    outputs=[]
    for line in Path(args.signals).read_text(encoding="utf-8").splitlines():
        if line.strip(): outputs.append(observer.evaluate(json.loads(line)))
    if args.output:
        Path(args.output).parent.mkdir(parents=True,exist_ok=True)
        Path(args.output).write_text("".join(json.dumps(x,sort_keys=True,ensure_ascii=False)+"\n" for x in outputs),encoding="utf-8")
    print(json.dumps({"evaluated":len(outputs),"audit_log":args.audit_log,"integrity":log.verify(),
        "execution_enabled":False,"deployment_eligible":False},indent=2))
if __name__=="__main__": main()
