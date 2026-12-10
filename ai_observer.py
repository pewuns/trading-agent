"""Independent, pre-outcome AI observer and deterministic-selector comparison."""
from __future__ import annotations
import hashlib, json, os
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Mapping
import requests
import time
from data.api_usage import APIUsageMonitor
from provider_controls import RateLimitManager, TokenBudgetManager
from provider_router import ProviderRouter

PROMPT_VERSION = "ai-observer-v1"
ALLOWED_DECISIONS = frozenset({"SELECT", "REJECT", "ABSTAIN"})
OUTCOME_KEYS = frozenset({"outcome","outcomes","pnl","profit","loss","realized_pnl","realized_return","return_r","net_r","gross_r","trade_result","win","won","is_win","exit_price","exit_timestamp"})
SYSTEM_PROMPT = """You are an independent trading-signal research observer. Evaluate only the supplied point-in-time signal and context. Do not invent missing data, execute or alter trades/strategies, or request/infer outcomes. Return JSON: decision (SELECT, REJECT, ABSTAIN), score and confidence (0..1), reasoning (string array), risk_flags (string array). Prefer ABSTAIN when evidence is incomplete."""

def _canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")

def _strip(value, reject=False, path="$"):
    if isinstance(value, Mapping):
        result = {}
        for key, item in value.items():
            if str(key).strip().lower() in OUTCOME_KEYS:
                if reject: raise ValueError(f"post-outcome field is forbidden at {path}.{key}")
                continue
            result[str(key)] = _strip(item, reject, f"{path}.{key}")
        return result
    if isinstance(value, (list, tuple)):
        return [_strip(item, reject, f"{path}[{i}]") for i,item in enumerate(value)]
    if isinstance(value, float) and not __import__("math").isfinite(value):
        raise ValueError(f"non-finite number at {path}")
    return value

def sanitize_pre_outcome_signal(signal: Mapping, *, reject_outcome_fields=False) -> dict:
    if not isinstance(signal, Mapping): raise TypeError("signal must be a mapping")
    clean = _strip(signal, reject_outcome_fields)
    missing = [k for k in ("signal_id","instrument","timestamp") if not clean.get(k)]
    if missing: raise ValueError(f"signal missing required fields: {', '.join(missing)}")
    _canonical(clean)
    return clean

class RoutedJSONEvaluator:
    """JSON-mode evaluator using the same router, quota gates and usage ledger as the bot."""
    OPERATION = "ai_observer"
    MAX_TOKENS = 1200

    def __init__(self, api_keys, models, router, usage_monitor, timeout=20, operation=OPERATION):
        self.api_keys = dict(api_keys)
        self.models = dict(models)
        self.router = router
        self.usage_monitor = usage_monitor
        self.timeout = timeout
        self.operation = operation
        self.model = self.models.get("mistral") or self.models.get("groq") or "unknown"

    def __call__(self, payload):
        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": json.dumps(payload, sort_keys=True, ensure_ascii=False)},
        ]
        candidates = self.router.candidates(
            self.operation, vision=False, messages=messages, max_tokens=self.MAX_TOKENS
        )
        candidates = [item for item in candidates if self.api_keys.get(item["provider"])]
        if not candidates:
            raise RuntimeError("No AI Observer provider is currently eligible or configured")
        for candidate in candidates:
            provider = candidate["provider"]
            model = self.models[provider]
            url = ("https://api.mistral.ai/v1/chat/completions" if provider == "mistral"
                   else "https://api.groq.com/openai/v1/chat/completions")
            request = {
                "model": model,
                "temperature": 0,
                "response_format": {"type": "json_object"},
                "messages": messages,
            }
            if provider == "groq" and model == "openai/gpt-oss-120b":
                request.update({
                    "max_completion_tokens": self.MAX_TOKENS,
                    "reasoning_effort": "low",
                    "include_reasoning": False,
                })
            else:
                request["max_tokens"] = self.MAX_TOKENS
            started = time.monotonic()
            response = None
            try:
                response = requests.post(
                    url,
                    headers={"Authorization": f"Bearer {self.api_keys[provider]}",
                             "Content-Type": "application/json"},
                    json=request,
                    timeout=self.timeout,
                )
                latency_ms = (time.monotonic() - started) * 1000
                metadata = {
                    "prompt_chars": sum(len(str(message.get("content", ""))) for message in messages),
                    "max_tokens": self.MAX_TOKENS,
                    "image_count": 0,
                    "image_bytes": 0,
                }
                self.usage_monitor.record(
                    provider, response.status_code, response.headers,
                    error=f"HTTP {response.status_code}" if response.status_code >= 400 else None,
                    operation=self.operation, model=model, latency_ms=latency_ms,
                    request_metadata=metadata,
                )
                if response.status_code >= 400:
                    continue
                body = response.json()
                usage = body.get("usage", {}) if isinstance(body, Mapping) else {}
                self.usage_monitor.record_token_usage(
                    provider, usage, model=model, operation=self.operation
                )
                content = body["choices"][0]["message"]["content"]
                result = json.loads(content)
                if not isinstance(result, Mapping):
                    continue
                result = dict(result)
                result["model"] = body.get("model", model)
                result["provider"] = provider
                result["usage"] = usage
                return result
            except (requests.RequestException, ValueError, KeyError, IndexError, TypeError):
                if response is None:
                    self.usage_monitor.record(
                        provider, None, error="network_or_response_error",
                        operation=self.operation, model=model,
                    )
                continue
        raise RuntimeError("All eligible AI Observer providers failed")


class MistralJSONEvaluator:
    def __init__(self, api_key, model="mistral-small-2506", timeout=20):
        if not api_key: raise ValueError("MISTRAL_API_KEY is required")
        self.api_key, self.model, self.timeout = api_key, model, timeout
    def __call__(self, payload):
        response = requests.post("https://api.mistral.ai/v1/chat/completions",
            headers={"Authorization": f"Bearer {self.api_key}", "Content-Type":"application/json"},
            json={"model":self.model,"temperature":0,"response_format":{"type":"json_object"},
                  "messages":[{"role":"system","content":SYSTEM_PROMPT},
                              {"role":"user","content":json.dumps(payload,sort_keys=True,ensure_ascii=False)}]},
            timeout=self.timeout)
        if response.status_code >= 400:
            try:
                error_body = response.json()
            except ValueError:
                error_body = response.text
            if isinstance(error_body, Mapping):
                detail = error_body.get("message") or error_body.get("detail") or error_body.get("error") or error_body
            else:
                detail = error_body
            raise RuntimeError(f"Mistral API returned HTTP {response.status_code}: {str(detail)[:500]}")
        body=response.json()
        result=json.loads(body["choices"][0]["message"]["content"])
        result["model"]=body.get("model",self.model)
        return result

def _unit(value, name):
    try: number=float(value)
    except (TypeError,ValueError): raise ValueError(f"{name} must be a number in [0,1]") from None
    if not 0 <= number <= 1 or not __import__("math").isfinite(number):
        raise ValueError(f"{name} must be a finite number in [0,1]")
    return number

def _deterministic(signal):
    decision=signal.get("deterministic",{}).get("decision","NO_STRATEGY")
    return "SELECT" if str(decision).upper() in {"SELECTED","SELECT"} else "ABSTAIN"

class AppendOnlyAuditLog:
    """Hash-chained JSONL ledger; integrity failures block further writes."""
    def __init__(self,path):
        self.path=Path(path); self.path.parent.mkdir(parents=True,exist_ok=True)
    def verify(self):
        previous="0"*64; count=0
        if not self.path.exists(): return {"valid":True,"records":0,"last_hash":previous}
        try:
            with self.path.open(encoding="utf-8") as handle:
                for number,line in enumerate(handle,1):
                    if not line.strip(): continue
                    record=json.loads(line); claimed=record.pop("record_hash")
                    if record.get("previous_hash") != previous:
                        return {"valid":False,"records":count,"line":number,"reason":"previous_hash_mismatch"}
                    if hashlib.sha256(_canonical(record)).hexdigest() != claimed:
                        return {"valid":False,"records":count,"line":number,"reason":"record_hash_mismatch"}
                    previous=claimed; count+=1
        except (OSError,ValueError,KeyError,TypeError):
            return {"valid":False,"records":count,"reason":"invalid_json_or_hash"}
        return {"valid":True,"records":count,"last_hash":previous}
    def append(self,record):
        state=self.verify()
        if not state["valid"]: raise ValueError("audit log integrity check failed; refusing to append")
        payload=dict(record); payload["previous_hash"]=state["last_hash"]
        payload["record_hash"]=hashlib.sha256(_canonical(payload)).hexdigest()
        with self.path.open("a",encoding="utf-8") as handle:
            handle.write(json.dumps(payload,sort_keys=True,ensure_ascii=False,allow_nan=False)+"\n")
            handle.flush(); os.fsync(handle.fileno())
        return payload

class AIObserver:
    def __init__(self,evaluator:Callable,*,model,prompt_version=PROMPT_VERSION,audit_log=None):
        if not callable(evaluator): raise TypeError("evaluator must be callable")
        if not model or not prompt_version: raise ValueError("model and prompt_version are required")
        self.evaluator,self.model,self.prompt_version,self.audit_log=evaluator,model,prompt_version,audit_log
    def evaluate(self,signal):
        clean=sanitize_pre_outcome_signal(signal)
        input_hash=hashlib.sha256(_canonical(clean)).hexdigest()
        payload={"prompt_version":self.prompt_version,"signal":clean,
                 "output_schema":{"decision":sorted(ALLOWED_DECISIONS),"score":"number in [0,1]",
                                  "confidence":"number in [0,1]","reasoning":"array of strings",
                                  "risk_flags":"array of strings"}}
        raw=self.evaluator(payload)
        if not isinstance(raw,Mapping): raise ValueError("AI evaluator must return an object")
        decision=str(raw.get("decision","")).upper()
        if decision not in ALLOWED_DECISIONS: raise ValueError(f"invalid AI decision: {decision!r}")
        reasoning,risk=raw.get("reasoning",[]),raw.get("risk_flags",[])
        if not isinstance(reasoning,list) or not all(isinstance(x,str) for x in reasoning): raise ValueError("reasoning must be an array of strings")
        if not isinstance(risk,list) or not all(isinstance(x,str) for x in risk): raise ValueError("risk_flags must be an array of strings")
        result={"recorded_at":datetime.now(timezone.utc).isoformat(),"signal_id":str(clean["signal_id"]),
            "instrument":str(clean["instrument"]),"signal_timestamp":str(clean["timestamp"]),
            "model":str(raw.get("model") or self.model),"provider":str(raw.get("provider") or "custom"),"prompt_version":self.prompt_version,
            "input_sha256":input_hash,"input_snapshot":clean,"ai_decision":decision,"ai_score":_unit(raw.get("score"),"score"),
            "ai_confidence":_unit(raw.get("confidence"),"confidence"),"reasoning":reasoning[:12],
            "risk_flags":risk[:12],"deterministic_decision":_deterministic(clean),
            "execution_enabled":False,"strategy_mutation_enabled":False,
            "cost_mode":"disabled","costs_complete":False}
        return self.audit_log.append(result) if self.audit_log else result

def compare_selections(records):
    if not isinstance(records,list): raise TypeError("records must be a list")
    ids=set(); disagreements=[]; ai_count=det_count=0
    for item in records:
        sid=str(item.get("signal_id",""))
        if not sid or sid in ids: raise ValueError("every comparison record needs a unique signal_id")
        ids.add(sid)
        det=str(item.get("deterministic_decision","ABSTAIN")).upper()
        ai=str(item.get("ai_decision","ABSTAIN")).upper()
        if det not in {"SELECT","ABSTAIN"} or ai not in ALLOWED_DECISIONS: raise ValueError(f"invalid comparison decision for {sid}")
        det_count += det=="SELECT"; ai_count += ai=="SELECT"
        if det != ("SELECT" if ai=="SELECT" else "ABSTAIN"):
            disagreements.append({"signal_id":sid,"deterministic_decision":det,"ai_decision":ai,"ai_score":item.get("ai_score")})
    n=len(records)
    return {"n_signals":n,"deterministic_selected":det_count,"ai_selected":ai_count,
        "agreement_rate":(n-len(disagreements))/n if n else None,"disagreements":disagreements,
        "cost_mode":"disabled","costs_complete":False,"deployment_eligible":False,
        "execution_enabled":False,"strategy_mutation_enabled":False}

def mistral_evaluator_from_env():
    usage_path = os.environ.get("API_USAGE_FILE", "api_usage.json")
    usage = APIUsageMonitor(usage_path)
    rate_limits = RateLimitManager(usage)
    token_budget = TokenBudgetManager(usage)
    router = ProviderRouter(rate_limits, token_budget)
    models = {
        "mistral": os.environ.get("AI_OBSERVER_MODEL", "mistral-small-2506"),
        "groq": os.environ.get("AI_OBSERVER_GROQ_MODEL", "openai/gpt-oss-120b"),
    }
    keys = {
        "mistral": os.environ.get("MISTRAL_API_KEY", ""),
        "groq": os.environ.get("GROQ_API_KEY", ""),
    }
    if not any(keys.values()):
        raise ValueError("MISTRAL_API_KEY or GROQ_API_KEY is required")
    return RoutedJSONEvaluator(keys, models, router, usage)
