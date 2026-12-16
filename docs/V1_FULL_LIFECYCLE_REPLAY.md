# Strategy 1 — full position lifecycle replay

This replay layer complements the point-in-time V1 decision replay in
`signals.strategy_telemetry.replay_current_strategy_event`.

## Inputs

Use `replay_position_lifecycle(signal, bars, ...)` from
`signals.strategy_telemetry`. The signal is the persisted opening signal
record, including direction, entry, stop, target, timeframe, strategy ID and
risk metadata. Bars may be either:

- raw OHLCV mappings with `timestamp`, `open`, `high`, `low`, `close`,
  and `volume`; or
- persisted `position_bar` telemetry events produced by
  `build_position_bar_event`.

Bars must be strictly chronological and have unique, timezone-aware
timestamps. Invalid OHLC prices and malformed chronology are rejected. Missing
volume is not fabricated: the lifecycle can still be simulated from OHLC, but
`data_quality.complete` is false and the missing field is listed.

## Deterministic execution order

For each completed candle, replay:

1. Update MAE/MFE from that candle's high/low.
2. Evaluate the original stop/target bracket. Stop loss wins when both levels
   are touched in one candle; adverse stop gaps fill at the worse opening
   price, matching the existing lifecycle rule.
3. Only if neither bracket is touched, call the opening strategy's
   `manage_position` with that candle only. This avoids future-bar lookahead.
4. Stop processing after the first close.
5. If still open, apply only a caller-supplied forced exit with an explicit
   price, reason and timezone-aware timestamp. No hidden or inferred timeout
   price is introduced.

The result includes one replay event per processed candle, close reason/source,
exit price/time, bars held, MAE/MFE, gross R and spread-adjusted R, plus a
SHA-256 fingerprint of the ordered OHLCV input and a deterministic result hash.

## Fidelity and limitations

- `execution_mode` is always `signal_lifecycle_simulation` and
  `actual_broker_fill` is always false. This is not a broker execution
  reconstruction.
- `data_quality.complete` requires volume on every candle as well as valid
  OHLC. The fingerprint includes timestamps and all OHLCV values, including
  explicit null volume values.
- The current outcome calculator accounts for the recorded spread estimate;
  it does not independently reconstruct commission, slippage, financing or FX
  conversion. Net R remains null unless the signal explicitly marks costs as
  verified. A caller must not set that flag unless the full relevant cost
  profile has been verified externally.
- A complete OHLCV fingerprint does not by itself prove the historical data
  source or strategy source revision. Store those provenance values alongside
  the replay result before treating it as an auditable research run.
- Existing historical lifecycle records that predate volume capture remain
  replayable as incomplete simulations, not exact historical executions.

The live signal manager continues to own persistence, notifications, learning
updates and forced-exit policy. The replay function is pure with respect to
those services and does not change V1 production assignments or execution.
