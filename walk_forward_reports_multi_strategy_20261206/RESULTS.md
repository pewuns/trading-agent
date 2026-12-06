# Multi-Strategy Walk-Forward

Wszystkie strategie otrzymały identyczne świece BID/ASK, foldy OOS, ustawienia kosztów i zasady wykonania.

| Instrument | Strategia | Transakcje | Foldy | Dodatnie foldy | Expectancy (R) | PF | Max DD (R) | Win rate | Koszty kompletne |
|---|---|---:|---:|---:|---:|---:|---:|---:|---|
| EUR/USD | current_available_inputs_proxy_v1 | 272 | 4 | 1 | -0.065 | 0.884 | 37.88 | 37.5% | False |
| EUR/USD | trend_pullback_v1 | 46 | 4 | 2 | 0.117 | 1.217 | 8.06 | 41.3% | False |
| S&P500 | current_available_inputs_proxy_v1 | 264 | 4 | 1 | -0.120 | 0.799 | 41.45 | 37.1% | False |
| S&P500 | trend_pullback_v1 | 37 | 4 | 2 | -0.052 | 0.914 | 10.47 | 35.1% | False |
| DAX | current_available_inputs_proxy_v1 | 285 | 4 | 3 | 0.047 | 1.089 | 25.78 | 42.8% | False |
| DAX | trend_pullback_v1 | 30 | 4 | 3 | 0.305 | 1.642 | 3.00 | 50.0% | False |
| GOLD | current_available_inputs_proxy_v1 | 276 | 4 | 2 | 0.043 | 1.085 | 22.40 | 43.8% | False |
| GOLD | trend_pullback_v1 | 46 | 4 | 3 | 0.111 | 1.231 | 5.86 | 39.1% | False |
| BITCOIN | current_available_inputs_proxy_v1 | 259 | 4 | 3 | -0.022 | 0.965 | 27.00 | 39.0% | False |
| BITCOIN | trend_pullback_v1 | 47 | 4 | 3 | -0.003 | 0.996 | 10.33 | 36.2% | False |
| ETHEREUM | current_available_inputs_proxy_v1 | 254 | 4 | 0 | -0.123 | 0.810 | 40.21 | 35.8% | False |
| ETHEREUM | trend_pullback_v1 | 62 | 4 | 1 | -0.133 | 0.806 | 20.37 | 32.3% | False |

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
