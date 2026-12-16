# Strategy 1 — replay and event telemetry specification

**Schema:** 1  
**Status:** implementation in PR #131; evaluation replay and first lifecycle events implemented, extended lifecycle replay remains in validation.  
**Scope:** incumbent strategy 1, current_mtf_v1. This is an observability/research contract, not a trading or execution change.

## Goals

1. Preserve enough point-in-time input to reproduce the live strategy decision.
2. Attribute every raw score point to an identifiable component without changing score arithmetic.
3. Record both accepted and rejected strategy evaluations.
4. Record every completed bar processed for an open signal and its eventual close.
5. Keep strategy policy pure; SignalManager remains responsible for persistence, learning and reporting.
6. Make incompleteness explicit. A historical proxy must never be labelled as an exact live replay.

## Event envelope

Every JSONL record has:
- schema_version: integer; current value 1.
- event_type: strategy_evaluation, position_bar or position_closed.
- event_id: unique event identifier.
- recorded_at: UTC time when the record was written.
- instrument and strategy identity: chronological number and stable technical strategy_id.

The strategy_evaluation event also records:
- decision timestamp and timeframe;
- complete MarketSnapshot: price, indicators, features and strategy-relevant context;
- StrategyContext parameters and risk fraction;
- StrategyEvaluation signal, diagnostics, rejection_stage and rejection_reason;
- source revision, config hash, price data source, spread source/value and costs_verified;
- replay_fidelity, either exact_live_v1 or incomplete_or_proxy.

## Score attribution

The V1 scorer exposes a components map with long and short contributions for:
- SMA20, SMA50, RSI, VWAP;
- support/resistance, candlestick bias, order flow, volume profile;
- MTF, divergence penalty, news, macro and chart AI.

For each side, the sum of components must equal the corresponding raw long_score/short_score. The blend with FeatureWeights is recorded separately as feature_weights_prediction. It is not counted as another manual score component.

This is an additive audit surface only. It must not alter any comparison, point, clamp, threshold, confidence or signal direction.

## Deterministic replay

The V1 replay uses:
- the recorded snapshot and strategy context;
- the exact strategy number and stable strategy ID;
- the stored FeatureWeights probability when the live model was ready.

It must not query a live data provider, news/AI service, adaptive-threshold store or mutable FeatureWeights state. The replay caller supplies the same strategy implementation and entry/spread callbacks. A replay is exact only when all required snapshot inputs are present and, if model blending was active, the frozen model prediction is present.

A replay comparison should check direction, confidence, threshold, SL/TP, score contributions, rejection stage/reason and signal metadata. Any missing input, changed strategy source revision or incompatible schema must downgrade the result to incomplete/non-comparable rather than silently filling defaults.

## Position lifecycle events

position_bar records:
- completed OHLC bar and close timestamp;
- bracket evaluation result (the existing execution guard remains authoritative; SL wins ties and gap fills are preserved);
- strategy manage_position decision when called;
- bars_held, MAE and MFE;
- execution_mode=signal_lifecycle_simulation and actual_broker_fill=false.

position_closed records:
- close source (bracket, strategy or forced);
- outcome, exit reason/price/time;
- gross and spread-adjusted R, net R only when costs_verified;
- MAE/MFE and strategy identity.

These events describe the agent's signal lifecycle simulation. The project does not place broker orders, and an OHLC reference price is not a broker fill.

## Storage and failure behavior

- Append-only UTF-8 JSONL under state/; production and existing AGENT_MODE shadow state use separate files.
- Each append is flushed and fsynced.
- Every record is schema-versioned and strict JSON; non-finite numeric values become null.
- Telemetry failures are logged and must not change strategy evaluation, signal creation, lifecycle outcome or learning.
- No API keys, tokens, credentials or other secrets belong in the event.
- Retention, file size and compression are operational concerns still to be measured.

## Known limitations / remaining work

- Live V1 has missing observed spread for configured instruments; costs_verified remains false. The event records this rather than inventing a spread.
- Source revision is taken from GITHUB_SHA when available; local runs may not have one.
- Historical Dukascopy proxy inputs do not contain all live news, macro, Vision, FeatureWeights, support/resistance and order-flow context. They are not exact_live_v1.
- Full multi-bar lifecycle replay parity and data-provider fingerprinting remain to be tested.
- Candidate strategies 2 and 3 are not production-assigned. Their position snapshots need strategy-specific indicator enrichment before any promotion.
