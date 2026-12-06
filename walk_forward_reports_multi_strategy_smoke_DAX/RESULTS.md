# Multi-Strategy Walk-Forward

Wszystkie strategie otrzymały identyczne świece BID/ASK, foldy OOS, ustawienia kosztów i zasady wykonania.

| Instrument | Strategia | Transakcje | Foldy | Dodatnie foldy | Expectancy (R) | PF | Max DD (R) | Win rate | Koszty kompletne |
|---|---|---:|---:|---:|---:|---:|---:|---:|---|
| DAX | current_available_inputs_proxy_v1 | 285 | 4 | 3 | 0.047 | 1.089 | 25.78 | 42.8% | False |
| DAX | trend_pullback_v1 | 30 | 4 | 3 | 0.305 | 1.642 | 3.00 | 50.0% | False |

## Ograniczenia

- Koszty używają prowizji i finansowania z historycznej tabeli XTB; spread pochodzi z Dukascopy BID/ASK i nie jest spreadem XTB.
- Poślizg XTB jest nieznany; scenariusz używa placeholdera 0 i `costs_complete=false`.
- Brak FX conversion, kalendarza potrójnego swapu i rzeczywistych filli XTB.
- `current_available_inputs_proxy_v1` nie ma historycznych newsów, makro, Vision AI, FeatureWeights, wolumenu/POC i pełnych MTF S/R.
- `trend_pullback_v1` używa tylko zamkniętych 1h oraz kompletnych 4h/1d bucketów; volume-derived inputs are omitted when absent.
- Strategie są zamrożone; train/validation nie służą do strojenia ani wyboru zwycięzcy. Wyniki nie aktywują automatycznie żadnej strategii.
- Kapitał resetuje się na początku każdego foldu; account PnL jest przybliżeniem w R bez konwersji walut.

## Artefakty

- `summary.csv` — porównanie metryk per instrument i strategia.
- `summary.json` — pełne wyniki foldów i transakcji.
- `data_manifest.json` — źródła, okresy, parametry i założenia.
