# Strategy 04 — MTF Confluence V2 specification

**Catalog number:** 4  
**Canonical module:** `strategies/strategy_04_mtf_confluence_v2.py`  
**Stable strategy ID:** `mtf_confluence_v2`  
**Status:** specification approved for implementation; research candidate only  
**Production assignment:** none — every instrument remains on strategy 01

## 1. Design objective and boundaries

Build an independent, deterministic MTF trend-continuation strategy. The
strategy consumes a point-in-time `MarketSnapshot` and `StrategyContext`,
returns a `StrategyEvaluation`, and manages an existing position through
`manage_position`. It must not fetch data, call AI, persist files, send
notifications, mutate shared state, size a portfolio or place orders.

The evaluation pipeline is strictly ordered:

`REGIME → DIRECTION → SETUP → TRIGGER → RISK_VALIDATION`

A failure at any stage returns no signal and a stable rejection stage/reason.
No stage may be bypassed by confidence, AI output or a missing input.

## 2. Point-in-time input contract

All observations must come from completed candles available at or before
`snapshot.timestamp`. The neutral snapshot builder supplies a compact
`snapshot.context["timeframes"]` mapping for:

- `1d`: daily directional bias;
- `4h`: higher-timeframe directional confirmation;
- `1h`: execution trend and pullback setup;
- `15m`: trigger and local swing structure.

Each timeframe record contains only the derived fields needed by the strategy:
`trend`, `price`, `ema20`, `ema50`, `ema200`, `rsi`, `atr`,
`atr_percent`, and `macd_histogram`. The M15 record additionally contains
the last five completed highs/lows. The top-level snapshot context supplies
`regime`, `regime_strength` (ADX from the closed H1 series), and the last
completed M15 `entry_opens`/`entry_closes`.

The agent must not pass raw provider frames, pandas objects, future candles or
unbounded historical arrays into this strategy contract. Missing timeframe
records/fields are unknown, never positive confirmations.

## 3. Regime gate

Use the H1 ADX strength and the existing regime classification:

- `TREND` only when the regime label is TREND and ADX is finite and >= 22;
- `RANGE` is rejected as unsupported by this trend-continuation strategy;
- ADX in (18, 22), missing ADX, contradictory label/strength, or missing
  regime data is `UNKNOWN` and is rejected.

There is no partial credit or bonus for UNKNOWN. News, macro and AI sentiment
do not override this gate.

## 4. Direction and independent confluence

Use three independent timeframes but count correlated evidence only once per
confirmation group:

1. **Higher-timeframe group:** D1 and H4 must both have a known UP or DOWN trend
   and agree. This group contributes one confirmation, not two.
2. **Execution group:** H1 trend must agree with the higher-timeframe group.
   This contributes the second independent confirmation.

Require both groups (2/2). A missing or SIDEWAYS timeframe, a disagreement,
or an invalid value rejects at `direction`. M15 is not counted as another
trend vote; it is reserved for the trigger.

This avoids inflating confluence by repeatedly counting correlated EMA/price
conditions from the same timeframe.

## 5. Setup — H1 pullback in an established trend

For LONG:

- H1 EMA20 > EMA50;
- H1 price >= EMA50;
- H1 ATR is finite and positive;
- absolute distance from H1 price to EMA20 is <= 0.75 × H1 ATR.

For SHORT, invert the EMA and price relationships. If the trend is aligned but
the pullback is too extended or any required input is missing, reject at
`setup`.

## 6. Trigger — two completed M15 candles

Use the last two completed M15 candles only.

LONG trigger:
- previous candle is bearish;
- latest candle is bullish;
- latest close > previous close;
- latest close > M15 EMA20.

SHORT trigger is the exact inverse. Both candle opens/closes and M15 EMA20
must be finite. Do not use the forming candle or a price sampled after the
snapshot timestamp. A missing trigger input is a rejection, not a neutral
pass.

## 7. Structural risk and reward

Use the last five completed M15 highs/lows and M15 ATR:

- LONG stop = minimum of the five lows − 0.20 × M15 ATR;
- SHORT stop = maximum of the five highs + 0.20 × M15 ATR.

The resulting entry-to-stop distance must be between 0.80 and 2.50 × M15 ATR.
Otherwise reject at `risk_validation`.

Gross target distance is 2.0 × stop distance (gross RR 2.0:1). The candidate
must also retain net reward/risk >= 1.50 after the verified round-trip costs
listed below. The target and stop must satisfy the shared
`StrategySignal` directional price invariants.

## 8. Mandatory cost gate

Risk validation fails closed unless all of the following are present, finite,
and verified:

- round-trip spread cost in price units;
- round-trip commission in price units;
- round-trip slippage estimate in price units;
- financing estimate for the maximum holding horizon in price units;
- positive FX conversion rate into account currency;
- non-empty spread source and cost-model source;
- explicit `costs_verified=True`.

All cost amounts must be non-negative and spread must be strictly positive.
Convert the sum into account currency with the supplied FX rate, then require
net RR >= 1.50. Missing or unverified inputs reject the trade. A zero default,
an assumed spread, or the V1 behavior of skipping a missing-spread guard is
not permitted.

The current agent configuration does not yet provide a complete verified
commission/slippage/financing/FX cost model. Therefore this strategy is
expected to reject live snapshots at risk validation until a separately
reviewed cost-source integration is implemented. This is intentional
fail-closed behavior, not a reason to weaken the gate.

## 9. Confidence and auxiliary information

The returned `confidence` is a deterministic ranking score for sorting and
diagnostics, not a calibrated probability. The implementation uses:

`min(0.90, 0.70 + 0.05 × pullback_quality + 0.05 × regime_quality)`

where `pullback_quality = clamp(1 − H1_pullback_distance_ATR / 0.75, 0, 1)`
and `regime_quality = clamp((ADX − 22) / 20, 0, 1)`. The formula is covered
by deterministic tests. Do not call it a probability or use it as evidence of
win likelihood without calibration.

News, macro and AI/chart analysis are observational metadata only in the first
version. They cannot change regime, direction, setup, trigger, risk validation,
stop, target or confidence.

## 10. Position management

The shared lifecycle execution guard remains authoritative for stop/target
fills. Strategy 04 returns HOLD while its maximum holding horizon has not been
reached, and CLOSE with `max_holding_bars` at 48 completed M15 bars. It must
not duplicate bracket execution or claim broker fills.

## 11. Registry and deployment controls

Register a factory for `mtf_confluence_v2` so research/shadow runners can
resolve it by stable ID, but do not add it to `STRATEGY_ASSIGNMENTS`.
Do not alter any instrument's current mapping to `current_mtf_v1`. No
automatic selector or promotion path is introduced. Shadow evaluation is
forward-only and isolated from production signal generation.

## 12. Acceptance tests

Implementation is accepted only with deterministic tests covering:

- strategy number 4, stable ID and shared Strategy Protocol compliance;
- missing/invalid regime and contradictory regime/ADX;
- missing, sideways and disagreeing D1/H4/H1 directions;
- independent group counting (D1+H4 are one group);
- H1 pullback distance and EMA ordering boundaries;
- M15 completed-candle trigger for both directions and missing data;
- no-lookahead/closed-candle input contract;
- missing, non-finite, negative and unverified costs;
- FX conversion and net RR threshold boundaries;
- stop/target orientation and 0.80–2.50 ATR stop bounds;
- deterministic evaluation output and stable rejection stages;
- 48-bar position timeout;
- registry factory availability without changing production assignments.

The implementation must be a separate PR after this specification and V1
runtime-boundary cleanup are reviewed. It must not change strategy 01 scoring,
entry gates, risk parameters or live assignments.
