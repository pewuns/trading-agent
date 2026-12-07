# Dukascopy 3-year BID/ASK walk-forward — extended OOS windows

**Run date:** 2026-12-04  
**Data period:** 2024-01-01 00:00 UTC – 2026-12-03 23:00 UTC  
**Source:** Dukascopy hourly BID/ASK quotes; external CFD/market proxy, not XTB historical quotes.  
**Backtest:** 60m bars, 24-bar horizon, 4 expanding folds (`step=6000`), 250-bar validation windows, 1,000-bar OOS test windows, 24-bar embargo. Each strategy has 4,000 OOS bars per market before trade-selection filters.

## Data quality

See [`data_manifest.json`](data_manifest.json) for per-market bar counts, date range, spread percentiles, timestamp gaps, and zero-ATR counts. Across the six markets the dataset contains 153,032 hourly bars. Three BID/ASK timestamp mismatches were removed (two ASK-only GOLD bars, one ASK-only BITCOIN bar); only exact timestamp intersections were retained.

The feed includes flat/zero-range bars, particularly during closed CFD sessions. The experiment excludes rows with ATR <= 0 and skips entries where the entry spread is at least the 1.5×ATR risk distance. This prevents a tiny artificial risk denominator from creating extreme R values. Remaining missing-hour gaps are preserved; incomplete 4h/1d aggregates are excluded.

## Out-of-sample results

| Market | Strategy | Trades | Folds | Expectancy (R) | Profit factor | Max drawdown (R) | Win rate | Evidence threshold |
|---|---|---:|---:|---:|---:|---:|---:|---|
| EUR/USD | Baseline | 129 | 4 | -0.990 | 0.64 | 193.73 | 35.7% | meets |
| EUR/USD | Adaptive | 132 | 4 | -0.114 | 0.95 | 112.27 | 47.0% | meets |
| EUR/USD | Adaptive + S/R | 133 | 4 | 0.088 | 1.04 | 78.23 | 41.4% | meets |
| S&P500 | Baseline | 135 | 4 | -0.607 | 0.77 | 127.00 | 37.0% | meets |
| S&P500 | Adaptive | 130 | 4 | -1.787 | 0.44 | 236.68 | 34.6% | meets |
| S&P500 | Adaptive + S/R | 129 | 4 | -1.042 | 0.60 | 144.25 | 37.2% | meets |
| DAX | Baseline | 134 | 4 | -1.047 | 0.61 | 179.17 | 36.6% | meets |
| DAX | Adaptive | 133 | 4 | -1.353 | 0.52 | 180.83 | 42.9% | meets |
| DAX | Adaptive + S/R | 134 | 4 | -0.225 | 0.89 | 122.98 | 44.8% | meets |
| GOLD | Baseline | 135 | 4 | -0.084 | 0.96 | 87.31 | 37.0% | meets |
| GOLD | Adaptive | 123 | 4 | 0.009 | 1.00 | 66.26 | 44.7% | meets |
| GOLD | Adaptive + S/R | 133 | 4 | -0.186 | 0.91 | 85.65 | 42.9% | meets |
| BITCOIN | Baseline | 152 | 4 | -0.457 | 0.61 | 73.33 | 47.4% | meets |
| BITCOIN | Adaptive | 150 | 4 | 0.111 | 1.12 | 26.81 | 51.3% | meets |
| BITCOIN | Adaptive + S/R | 152 | 4 | -0.537 | 0.56 | 83.72 | 39.5% | meets |
| ETHEREUM | Baseline | 151 | 4 | -0.119 | 0.88 | 31.21 | 45.0% | meets |
| ETHEREUM | Adaptive | 140 | 4 | -0.168 | 0.85 | 34.64 | 45.0% | meets |
| ETHEREUM | Adaptive + S/R | 152 | 4 | -0.060 | 0.94 | 29.68 | 44.7% | meets |

All 18 market/strategy combinations meet the configured minimum sample threshold (at least 30 OOS trades and 3 folds). This is a more informative sample than the earlier 250-bar test-window run, which produced only about 30 trades per market.

## Fold consistency and interpretation

### EUR/USD
- Baseline: -0.990R pooled; folds: +1.65R (30 trades), -1.61R (33 trades), -1.17R (34 trades), -2.64R (32 trades).
- Adaptive: -0.114R pooled; folds: +1.25R (33 trades), +1.46R (33 trades), -2.19R (32 trades), -1.01R (34 trades).
- Adaptive + S/R: +0.088R pooled; folds: +0.14R (33 trades), +1.25R (33 trades), +0.45R (33 trades), -1.44R (34 trades).
### S&P500
- Baseline: -0.607R pooled; folds: -0.64R (33 trades), -0.90R (34 trades), +0.65R (34 trades), -1.54R (34 trades).
- Adaptive: -1.787R pooled; folds: -0.86R (28 trades), -3.23R (34 trades), -1.22R (34 trades), -1.68R (34 trades).
- Adaptive + S/R: -1.042R pooled; folds: -2.08R (33 trades), +0.48R (31 trades), -1.84R (31 trades), -0.69R (34 trades).
### DAX
- Baseline: -1.047R pooled; folds: +1.07R (33 trades), -2.29R (33 trades), +0.25R (34 trades), -3.19R (34 trades).
- Adaptive: -1.353R pooled; folds: -1.72R (33 trades), +1.50R (32 trades), -1.61R (34 trades), -3.42R (34 trades).
- Adaptive + S/R: -0.225R pooled; folds: +1.47R (33 trades), +1.30R (33 trades), -0.65R (34 trades), -2.92R (34 trades).
### GOLD
- Baseline: -0.084R pooled; folds: +1.91R (33 trades), -1.43R (34 trades), +1.12R (34 trades), -1.88R (34 trades).
- Adaptive: +0.009R pooled; folds: -0.68R (29 trades), +0.57R (34 trades), +1.21R (32 trades), -1.33R (28 trades).
- Adaptive + S/R: -0.186R pooled; folds: -0.29R (31 trades), +0.74R (34 trades), -0.02R (34 trades), -1.18R (34 trades).
### BITCOIN
- Baseline: -0.457R pooled; folds: -0.17R (38 trades), -0.63R (38 trades), -0.35R (38 trades), -0.68R (38 trades).
- Adaptive: +0.111R pooled; folds: -0.15R (37 trades), -0.38R (38 trades), +0.48R (38 trades), +0.50R (37 trades).
- Adaptive + S/R: -0.537R pooled; folds: -0.50R (38 trades), -1.17R (38 trades), -0.11R (38 trades), -0.37R (38 trades).
### ETHEREUM
- Baseline: -0.119R pooled; folds: -0.41R (38 trades), +0.17R (37 trades), -0.42R (38 trades), +0.19R (38 trades).
- Adaptive: -0.168R pooled; folds: -0.31R (38 trades), -0.32R (38 trades), -0.06R (38 trades), +0.11R (26 trades).
- Adaptive + S/R: -0.060R pooled; folds: +0.15R (38 trades), -0.04R (38 trades), -0.06R (38 trades), -0.29R (38 trades).

### Findings

- **No market shows a robust, production-ready edge after executable BID/ASK costs and XTB financing assumptions.**
- **BITCOIN adaptive** is the only clearly positive adaptive result (+0.111R, PF 1.12), but two of four folds are negative and max drawdown is 26.81R. The result is too small and unstable to deploy.
- **EUR/USD adaptive + S/R** is +0.088R (PF 1.04), but the last fold is -1.44R and max drawdown is 78.23R. This is effectively near breakeven with large drawdown.
- **GOLD adaptive** is +0.009R (PF 1.00), which is no meaningful edge.
- **ETHEREUM** is negative for baseline, adaptive, and adaptive + S/R. The S/R version is less negative, but still -0.060R.
- **S&P500 and DAX** are negative across all three strategies. S/R reduces the loss on DAX but does not make it profitable.
- S/R is not a general improvement: it materially worsens BTC adaptive performance (-0.537R vs +0.111R) and does not create positive expectancy elsewhere.
- Compared with the shorter 250-bar test-window run, larger OOS windows remove the apparent stronger results. This is evidence that the short-window outcomes were not stable.

## Cost model and limitations

- Long entries use ASK and exits BID; short entries use BID and exits ASK. Dukascopy spread is embedded in the execution prices rather than approximated with a fixed bps cost.
- XTB Standard commission and daily financing assumptions come from `cost_assumptions.json`. Financing uses UTC date-boundary rollover as a proxy.
- **Slippage and currency conversion are excluded.** Reports set `costs_complete=false`; this is not a complete XTB-cost backtest or a reconstruction of actual XTB executions.
- Dukascopy quotes are external CFD/market quotes and may differ from XTB prices, especially for index and crypto CFDs.
- Only four expanding OOS folds were used. Although each market/strategy has >100 selected trades, more independent dates and market regimes are needed.
- S/R remains observational and is not enabled in live scoring or execution.

## Decision

**Keep the production strategy unchanged. Do not enable the adaptive or S/R variants from these results.** Next, calibrate slippage from actual execution records and run a genuinely untouched later-period holdout after model and threshold choices are frozen. The data source is useful for research, but it does not provide XTB-specific spread or fill history.

## Artifacts

- `summary.csv` — compact metrics.
- `summary.json` — fold-level metrics and ablations.
- `data_manifest.json` — data quality and spread diagnostics.
- Raw quote CSVs remain local under Git-ignored `data/dukascopy/`.
