# Pine-compatible research backtest engine

## Status

This module is being built as an isolated research execution layer. It does not
replace the existing walk-forward engine, selector, Shadow Mode or Risk Layer.
It does not place orders or connect to a broker.

Current implementation in `pine_compat.py`:

- deterministic OHLC bracket execution for long and short positions;
- stop-first handling when the stop and a target are both reachable in one bar;
- 50% partial take-profit at TP1;
- break-even stop for the remaining quantity after TP1;
- final take-profit for the remaining quantity at TP2;
- the custom simple-average RSI function `f_smaRsi()` used by the supplied
  Pine v5 scripts (not Wilder RSI / `ta.rsi`);
- the three-vote MTF trend score from `f_tfTrendScore()`.

## Execution assumptions

OHLC data do not reveal the tick sequence inside a candle. The emulator does
not infer a favorable path. If the active stop and a target are both touched
inside the same candle, the stop is filled first. If TP1 is reached and the
new break-even stop is also reachable in that candle, the remaining position
is closed at break-even. These conservative tie-break rules are explicit and
covered by unit tests.

The current kernel returns gross fills only. Under the project research policy,
spread, commission, slippage and financing remain disabled until a reliable
source of executable costs is available. Reports must say
`cost_mode=disabled`, `costs_applied=false`, and
`costs_complete=false`; gross returns are not estimates of net profitability.

## Parity levels

Do not label a result “TradingView parity” solely because the indicators look
similar. Parity is established separately for:

1. **Indicator parity** — exact formulas, warm-up behavior, NA handling,
   source series, and timeframe alignment.
2. **Signal parity** — all filters, thresholds, session/time-zone rules,
   confirmation delays, and order conditions.
3. **Execution parity** — order activation, fill timing, pyramiding, partial
   exits, stop movement, same-bar conflicts, and end-of-session behavior.
4. **Report parity** — initial capital, sizing, instrument point value,
   quantity rounding, and metric definitions.

The uploaded project report contains only partial Pine v5 source excerpts. The
full source for Core v1 and v2 is not present in the repository or attachment.
Consequently, the initial kernel is a reusable execution foundation, not a
claim that either Core version has been fully reconstructed. Missing rules
must be marked unknown and must not be silently guessed.

## Planned implementation sequence

1. **Execution kernel** — bracket fills, partial exits, break-even, intrabar
   ambiguity and regression tests.
2. **Pine indicator compatibility** — SMA, EMA, custom SMA-RSI, ATR/ADX,
   Bollinger Bands, stochastic and exact warm-up semantics.
3. **Causal MTF data adapter** — completed 1H/4H/1D bars only, timezone/DST
   correctness, no lookahead.
4. **Strategy adapters** — separate immutable implementations for Core v1,
   Core v2 and M15 Mean Reversion; unavailable historical news, macro, Vision
   AI or learned-model snapshots remain disabled rather than fabricated.
5. **Trade ledger and metrics** — deterministic trade-by-trade export,
   partial-fill accounting, per-instrument/year/regime statistics.
6. **Cross-validation** — regression fixtures, prefix-invariance tests,
   WFO/embargo, and a comparison against existing Stage 5 results on identical
   data. No parameter tuning on OOS or sealed hold-out.

## Reproducibility requirements

Every run must persist the code revision, strategy ID/version, parameter
snapshot, dataset fingerprint, timeframe, source-price side, timestamp range,
execution assumptions, cost policy, and report schema version. Strategy
variants are immutable; a changed rule requires a new strategy version.
