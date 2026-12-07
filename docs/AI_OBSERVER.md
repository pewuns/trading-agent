# AI Observer and deterministic selection comparison

## Safety boundary

AI Observer is an independent research observer. It receives a point-in-time,
pre-outcome signal snapshot and returns SELECT, REJECT, or ABSTAIN with a score,
confidence, concise reasons, and risk flags. It has no broker, order, strategy
mutation, or selector-control interface. Its output never changes Stage 5,
Shadow Mode, strategy parameters, or execution.

All records remain research-only: `cost_mode=disabled`,
`costs_complete=false`, `execution_enabled=false`, and
`deployment_eligible=false`. Gross results must not be described as net
profitability. No live trading is enabled.

## Data leakage controls

- The observer recursively strips known post-outcome fields before building the
  model payload; strict mode can reject any such field.
- Model input is hashed (SHA-256) and the prompt version and returned model are
  stored with every assessment.
- The model sees only the supplied signal and point-in-time context. Outcomes
  must be joined only in a separate post-hoc analysis after the assessment is
  irrevocably recorded.
- The JSONL audit ledger is append-only and hash-chained. Any modification or
  broken chain fails verification and blocks further appends.
- Do not feed Stage 5 fold metrics or trade outcomes into the observer as signal
  features. A pre-outcome fixture should include only fields available at the
  original decision timestamp.

## Run

Set `MISTRAL_API_KEY` in the environment. The default model is
`mistral-small-2506`; optionally set `AI_OBSERVER_MODEL`.

```bash
python scripts/run_ai_observer.py \
  --signals fixtures/ai_observer/pre_outcome_signals.jsonl \
  --audit-log observer_audit/assessments.jsonl \
  --output observer_audit/assessments_export.jsonl

python scripts/compare_ai_selections.py \
  --observer-records observer_audit/assessments_export.jsonl \
  --output observer_audit/comparison.json
```

The comparison computes agreement and selection counts on the exact same signal
IDs. It reports disagreement cases but does not score trade profitability or
promote the AI selector. Run the same immutable input batch through both
selectors; do not compare different signal populations.

## Current eligibility

Stage 5 run 41 did not establish a stable frozen regime/strategy mapping. The
AI Observer can be exercised on immutable pre-outcome fixtures, but a live-data
forward comparison remains gated until an eligible deterministic selection
and sufficient new forward-only signals exist. Do not weaken selector
thresholds or synthesize eligibility to make the comparison run.

## Tests

`python -m unittest tests.test_ai_observer -v` (or
`python -m unittest discover -s tests -v`) covers leakage filtering, invalid
model decisions, audit tamper detection, and same-batch comparison.
