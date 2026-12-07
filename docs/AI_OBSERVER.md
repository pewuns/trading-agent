# AI Observer and deterministic selection comparison

## Safety boundary
AI Observer is an independent research observer. It receives a point-in-time,
pre-outcome signal snapshot and returns SELECT, REJECT, or ABSTAIN with a score,
confidence, reasons, and risk flags. It has no broker, order, strategy mutation,
or selector-control interface. It never changes Stage 5, Shadow Mode, strategy
parameters, or execution.

All records remain research-only: `cost_mode=disabled`,
`costs_complete=false`, `execution_enabled=false`, and
`deployment_eligible=false`. Gross results are not net profitability.

## Leakage and audit controls
- Known post-outcome fields are recursively stripped before model input;
  strict validation can reject any such field.
- Every assessment records model, prompt version, input SHA-256, decision,
  score, confidence, reasons and risk flags.
- Only point-in-time features and context may be supplied. Outcomes belong in
  a separate post-hoc join after the assessment is durably recorded.
- JSONL audit entries form a SHA-256 hash chain. Tampering breaks verification
  and prevents further appends.
- Never pass Stage 5 fold metrics or trade outcomes as signal features.

## Run
Set `MISTRAL_API_KEY`; default model is `mistral-small-2506`. Optionally set
`AI_OBSERVER_MODEL`.

```bash
python scripts/run_ai_observer.py --signals fixtures/ai_observer/pre_outcome_signals.jsonl --audit-log observer_audit/assessments.jsonl --output observer_audit/export.jsonl
python scripts/compare_ai_selections.py --observer-records observer_audit/export.jsonl --output observer_audit/comparison.json
```

The comparison measures agreement and selection counts over the same signal IDs;
it does not score profitability or promote an AI selector. For a valid study,
freeze one identical batch and run both selectors against it.

## Current eligibility
Stage 5 run 41 did not establish a stable frozen regime/strategy mapping. The
AI Observer may be exercised on immutable pre-outcome fixtures, but a live-data
forward comparison remains gated until an eligible deterministic selection
and sufficient new forward-only signals exist. Do not weaken selector gates
or synthesize eligibility.

## Tests
Run `python -m unittest discover -s tests -v`.
