# Dukascopy 3-year BID/ASK walk-forward results

**Run date:** 2026-12-04  
**Data period:** 2024-01-01 00:00 UTC – 2026-12-03 23:00 UTC  
**Source:** Dukascopy hourly BID/ASK quotes; external proxy, not XTB historical quotes.  
**Backtest:** 60m bars, 24-bar horizon, 4 expanding walk-forward folds (`step=6000`), 250-bar validation and 250-bar test windows, 24-bar embargo.

## Data coverage and quote quality

| Instrument | Bars | Missing hourly gaps | Max gap (h) | Median spread (bps) | P95 spread (bps) | Zero-ATR rows |
|---|---:|---:|---:|---:|---:|---:|
| BITCOIN | 25,613 | 19 | 10 | 7.4425 | 16.9726 | 0 |
| DAX | 25,445 | 187 | 29 | 1.7244 | 4.1261 | 5,553 |
| ETHEREUM | 25,614 | 18 | 10 | 17.8575 | 32.3641 | 0 |
| EUR/USD | 25,455 | 177 | 28 | 0.3699 | 6.3081 | 5,155 |
| GOLD | 25,452 | 180 | 29 | 1.7764 | 7.4266 | 5,425 |
| S&P500 | 25,453 | 179 | 30 | 0.9171 | 1.1679 | 5,427 |

All six markets have about 25.4k hourly bars. Three BID/ASK timestamp mismatches were found (two ASK-only GOLD bars and one ASK-only BITCOIN bar); the downloader dropped those rows and retained exact timestamp intersections. Market closures and remaining missing quotes create gaps; incomplete 4h/1d resampling buckets are excluded.

The feed includes flat/zero-range bars, especially during closed CFD sessions. The experiment excludes rows with ATR <= 0 and skips entries where the entry spread is at least the 1.5×ATR risk distance. This prevents a tiny artificial risk denominator from creating extreme R values.

## Out-of-sample results

| Market | Strategy | Trades | Folds | Expectancy (R) | Profit factor | Max drawdown (R) | Win rate | Evidence threshold |
|---|---|---:|---:|---:|---:|---:|---:|---|
| EUR/USD | Baseline | 28 | 4 | -0.543 | 0.80 | 50.94 | 42.9% | below |
| EUR/USD | Adaptive | 28 | 4 | 0.514 | 1.23 | 47.47 | 50.0% | below |
| EUR/USD | Adaptive + S/R | 29 | 4 | 1.041 | 1.58 | 22.49 | 44.8% | below |
| S&P500 | Baseline | 29 | 4 | 2.691 | 2.55 | 18.53 | 44.8% | below |
| S&P500 | Adaptive | 28 | 4 | -4.834 | 0.17 | 141.92 | 35.7% | below |
| S&P500 | Adaptive + S/R | 28 | 4 | -1.224 | 0.57 | 56.57 | 42.9% | below |
| DAX | Baseline | 28 | 4 | 0.430 | 1.15 | 29.00 | 46.4% | below |
| DAX | Adaptive | 28 | 4 | -3.091 | 0.32 | 86.56 | 39.3% | below |
| DAX | Adaptive + S/R | 28 | 4 | -1.248 | 0.63 | 65.66 | 42.9% | below |
| GOLD | Baseline | 29 | 4 | -0.452 | 0.81 | 45.71 | 34.5% | below |
| GOLD | Adaptive | 27 | 4 | 1.585 | 2.95 | 8.89 | 44.4% | below |
| GOLD | Adaptive + S/R | 28 | 4 | 0.693 | 1.35 | 32.68 | 46.4% | below |
| BITCOIN | Baseline | 32 | 4 | -0.944 | 0.37 | 30.19 | 37.5% | meets |
| BITCOIN | Adaptive | 32 | 4 | 0.455 | 1.60 | 5.99 | 59.4% | meets |
| BITCOIN | Adaptive + S/R | 32 | 4 | 0.102 | 1.12 | 9.51 | 40.6% | meets |
| ETHEREUM | Baseline | 32 | 4 | 0.017 | 1.02 | 12.51 | 50.0% | meets |
| ETHEREUM | Adaptive | 30 | 4 | 0.309 | 1.32 | 12.87 | 53.3% | meets |
| ETHEREUM | Adaptive + S/R | 32 | 4 | 0.250 | 1.27 | 8.85 | 46.9% | meets |

Minimum evidence is at least 30 out-of-sample trades and 3 folds. Only BITCOIN and ETHEREUM meet this threshold across the three strategy variants; the other markets have 27–29 trades and remain exploratory.

## Interpretation

- **BITCOIN:** adaptive model +0.455R (32 trades, 4 folds), versus baseline -0.944R. Adaptive + S/R falls to +0.102R. Adaptive fold expectancy was positive in 3 of 4 folds. Preliminary only.
- **ETHEREUM:** adaptive +0.309R (30 trades, 4 folds), versus baseline +0.017R; adaptive + S/R +0.250R. Adaptive results are concentrated in the final fold (+2.343R); the first three folds were slightly negative. Fragile.
- **S&P500:** baseline +2.691R, but only 29 trades; adaptive and adaptive + S/R are negative. Insufficient sample.
- **GOLD:** adaptive +1.585R, but only 27 trades; baseline is negative. Insufficient sample.
- **EUR/USD:** adaptive +0.514R and adaptive + S/R +1.041R, but only 28–29 trades. Insufficient sample.
- **DAX:** baseline +0.430R; both adaptive variants are negative. Only 28 trades.
- S/R does not consistently improve the adaptive model and reduces expectancy for both evidence-qualified crypto markets.

## Cost model and limitations

- Long entries use ASK and exits BID; short entries use BID and exits ASK. Dukascopy spread is embedded in execution prices, not approximated by a fixed bps charge.
- XTB Standard commission and daily financing assumptions come from `cost_assumptions.json`. Financing uses UTC date-boundary rollover as a proxy.
- **Slippage and currency conversion are excluded.** Reports mark `costs_complete=false`; this is not a complete XTB-cost backtest or historical XTB execution reconstruction.
- Dukascopy CFD quotes may differ from XTB prices, especially for index and crypto CFDs.
- The expanding walk-forward has four OOS test windows per market. Despite three years of history, only around 30 selected trades per market pass the validation thresholds. This is too little to authorize production changes.
- S/R remains observational and is not enabled in live scoring or execution.

## Decision

**Do not enable adaptive or S/R changes in production based on this experiment.** Continue collecting a larger independent out-of-sample sample, calibrate slippage from actual execution records, and compare the external quote feed against contemporaneous XTB quotes if available. The only preliminary signal is adaptive scoring on BTC and ETH; ETH is especially dependent on one fold.

## Artifacts

- `summary.csv` — compact market/strategy metrics.
- `summary.json` — full fold-level metrics and ablations.
- `data_manifest.json` — coverage, spread and quality diagnostics.
- Raw CSVs are stored locally under Git-ignored `data/dukascopy/` and are intentionally not committed.
