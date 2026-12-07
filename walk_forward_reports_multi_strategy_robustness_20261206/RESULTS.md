# Multi-Strategy Walk-Forward

Wszystkie strategie otrzymały identyczne świece BID/ASK, foldy OOS, ustawienia kosztów i zasady wykonania.

| Instrument | Strategia | Trades | Folds + | Exp. R | PF | Max DD R | WFE median [n] | WFE pass ratio | Plateau | MC Exp. P05 R | MC DD P95 R | Critic |
|---|---|---:|---:|---:|---:|---:|---:|---:|---|---:|---:|---|
| EUR/USD | current_available_inputs_proxy_v1 | 443 | 4/5 | -0.015 | 0.971 | 24.63 | n/a [0] | n/a | 1/5 | -0.365 | 164.06 | REVISE |
| EUR/USD | trend_pullback_v1 | 65 | 2/5 | -0.089 | 0.840 | 14.09 | n/a [0] | n/a | 0/5 | -0.568 | 38.36 | REVISE |
| S&P500 | current_available_inputs_proxy_v1 | 407 | 3/5 | 0.042 | 1.085 | 15.40 | -194.7% [1] | 0.0% | 2/5 | -0.295 | 123.03 | REVISE |
| S&P500 | trend_pullback_v1 | 77 | 1/5 | -0.131 | 0.767 | 17.00 | n/a [0] | n/a | 2/5 | -0.556 | 44.66 | REVISE |
| DAX | current_available_inputs_proxy_v1 | 371 | 1/4 | -0.008 | 0.985 | 18.30 | n/a [0] | n/a | 0/4 | -0.334 | 125.77 | REVISE |
| DAX | trend_pullback_v1 | 60 | 2/4 | -0.149 | 0.732 | 9.79 | n/a [0] | n/a | 2/4 | -0.610 | 38.18 | REVISE |
| GOLD | current_available_inputs_proxy_v1 | 455 | 1/5 | -0.011 | 0.980 | 32.37 | n/a [0] | n/a | 1/5 | -0.328 | 152.36 | REJECT |
| GOLD | trend_pullback_v1 | 66 | 2/5 | -0.091 | 0.824 | 14.36 | n/a [0] | n/a | 0/5 | -0.529 | 36.03 | REVISE |
| BITCOIN | current_available_inputs_proxy_v1 | 442 | 2/7 | -0.102 | 0.843 | 62.64 | n/a [0] | n/a | 4/7 | -0.420 | 188.55 | REJECT |
| BITCOIN | trend_pullback_v1 | 102 | 3/7 | -0.142 | 0.796 | 21.05 | n/a [0] | n/a | 4/7 | -0.577 | 61.18 | REVISE |
| ETHEREUM | current_available_inputs_proxy_v1 | 452 | 3/7 | -0.130 | 0.800 | 69.51 | n/a [0] | n/a | 2/7 | -0.431 | 198.18 | REJECT |
| ETHEREUM | trend_pullback_v1 | 83 | 2/7 | -0.131 | 0.813 | 14.43 | -2.1% [1] | 0.0% | 2/7 | -0.548 | 48.50 | REVISE |

## Robustness Suite

- WFE: OOS/IS expectancy per fold; tabela pokazuje medianę i liczbę eligible folds. WFE pass ratio to udział eligible folds z WFE > 50%; Critic wymaga pass ratio > 50%. Nie używamy średniej ilorazów jako bramki, bo małe IS expectancy może sztucznie zawyżać średnią.
- Plateau: +/-10% jednego parametru naraz na oknie validation; raportujemy liczbę foldów z co najmniej dwoma stabilnymi sąsiadami (>=75% najlepszego expectancy).
- Monte Carlo: 1,000 bootstrap/order iterations na OOS trade returns, z dynamicznym poślizgiem zależnym od ATR/price na wejściu i wyjściu.
- Look-ahead: snapshot z pełnego szeregu porównany ze snapshotem z prefiksu danych dla wybranych indeksów; timestampy sprawdzane pod kątem UTC i monotoniczności.
- DST: lokalne sesje Europe/Warsaw przeliczane dla dat przejścia czasu letniego/zimowego.
- Critic: wynik-only Post-backtest Critic na zagregowanych metrykach OOS i WFE. PASS nie jest zgodą na handel live.
- WFO purge/embargo: strategie są zamrożone i nie uczą się na foldach; embargo jest stosowane przed OOS, a purge etykiet nie jest wymagany w tym runnerze bez treningu etykietowego. Jeśli dodamy fitowanie modelu, purge musi być osobno skonfigurowany.

## Integralność danych

- EUR/USD: timestamp UTC=True, look-ahead=True, DST=True
- S&P500: timestamp UTC=True, look-ahead=True, DST=True
- DAX: timestamp UTC=True, look-ahead=True, DST=True
- GOLD: timestamp UTC=True, look-ahead=True, DST=True
- BITCOIN: timestamp UTC=True, look-ahead=True, DST=True
- ETHEREUM: timestamp UTC=True, look-ahead=True, DST=True

## Ograniczenia

- Koszty używają prowizji i finansowania z historycznej tabeli XTB; spread pochodzi z Dukascopy BID/ASK i nie jest spreadem XTB.
- Poślizg XTB jest nieznany; scenariusz używa placeholdera 0 i `costs_complete=false`.
- Brak FX conversion, kalendarza potrójnego swapu i rzeczywistych filli XTB.
- `current_available_inputs_proxy_v1` nie ma historycznych newsów, makro, Vision AI, FeatureWeights, wolumenu/POC i pełnych MTF S/R; score jest normalizowany do maksymalnej punktacji dostępnych wejść, więc próg 0.60 nie jest skalibrowanym progiem live.
- `trend_pullback_v1` używa tylko zamkniętych 1h oraz kompletnych 4h/1d bucketów; volume-derived inputs are omitted when absent.
- Strategie są zamrożone; train/validation nie służą do strojenia ani wyboru zwycięzcy. Wyniki nie aktywują automatycznie żadnej strategii.
- Kapitał resetuje się na początku każdego foldu; account PnL jest przybliżeniem w R bez konwersji walut. Strategie i instrumenty są symulowane niezależnie; nie ma wspólnej alokacji kapitału ani limitu korelacji między rynkami.

## Artefakty

- `summary.csv` — porównanie metryk per instrument i strategia.
- `summary.json` — pełne wyniki foldów i transakcji.
- `data_manifest.json` — źródła, okresy, parametry i założenia.
