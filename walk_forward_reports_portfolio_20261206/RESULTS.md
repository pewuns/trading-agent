# Portfolio walk-forward — baseline vs pullback gate

**Dane:** Dukascopy 1H BID/ASK, 2024-01-01 do 2026-12-03 UTC. **4 expanding folds na instrument**, train 6000, validation 250, OOS 1000, krok 6000, embargo 24. Próg 0.60 zamrożony. Segmenty train/validation wyznaczają granice expanding folds, ale nie są używane do fitowania modelu ani strojenia progu (scorer jest deterministyczny).

## Wyniki OOS (pełna symulacja pozycji)

| Instrument | Wariant | Transakcje | Foldy | Expectancy (R) | PF | Max DD (R) | Win rate | Średni kapitał końcowy/fold |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| EUR/USD | Baseline | 173 | 4/4 | -0.058 | 0.890 | 16.17 | 41.6% | 973.57 |
| EUR/USD | Baseline + filtr wejścia | 61 | 4/4 | -0.175 | 0.675 | 14.16 | 32.8% | 973.34 |
| S&P500 | Baseline | 164 | 4/4 | -0.068 | 0.880 | 17.71 | 39.6% | 972.03 |
| S&P500 | Baseline + filtr wejścia | 56 | 4/4 | -0.004 | 0.993 | 6.13 | 41.1% | 999.03 |
| DAX | Baseline | 181 | 4/4 | +0.129 | 1.277 | 18.08 | 47.0% | 1061.87 |
| DAX | Baseline + filtr wejścia | 44 | 4/4 | +0.301 | 1.823 | 3.74 | 52.3% | 1033.16 |
| GOLD | Baseline | 164 | 4/4 | -0.066 | 0.876 | 28.75 | 41.5% | 973.39 |
| GOLD | Baseline + filtr wejścia | 47 | 4/4 | -0.111 | 0.788 | 10.62 | 40.4% | 986.82 |
| BITCOIN | Baseline | 158 | 4/4 | -0.115 | 0.831 | 28.02 | 37.3% | 954.96 |
| BITCOIN | Baseline + filtr wejścia | 60 | 4/4 | -0.191 | 0.744 | 20.67 | 36.7% | 973.74 |
| ETHEREUM | Baseline | 159 | 4/4 | -0.136 | 0.792 | 26.78 | 35.8% | 946.45 |
| ETHEREUM | Baseline + filtr wejścia | 56 | 4/4 | -0.207 | 0.695 | 12.95 | 33.9% | 970.93 |

## Wyniki poszczególnych foldów

| Instrument | Wariant | Fold 1 | Fold 2 | Fold 3 | Fold 4 |
|---|---|---:|---:|---:|---:|
| EUR/USD | Baseline | -0.18R (41) | -0.11R (46) | +0.04R (45) | +0.01R (41) |
| EUR/USD | Filtr wejścia | +0.13R (15) | -0.18R (17) | -0.27R (13) | -0.38R (16) |
| S&P500 | Baseline | -0.14R (43) | +0.18R (42) | -0.24R (41) | -0.06R (38) |
| S&P500 | Filtr wejścia | -0.27R (17) | +0.25R (12) | +0.17R (14) | -0.07R (13) |
| DAX | Baseline | -0.22R (43) | +0.21R (48) | +0.11R (41) | +0.37R (49) |
| DAX | Filtr wejścia | +0.08R (12) | +0.70R (11) | +0.12R (10) | +0.31R (11) |
| GOLD | Baseline | -0.07R (41) | -0.21R (39) | -0.23R (39) | +0.20R (45) |
| GOLD | Filtr wejścia | +0.12R (16) | -0.01R (9) | -0.39R (15) | -0.17R (7) |
| BITCOIN | Baseline | +0.02R (33) | +0.09R (46) | -0.20R (44) | -0.41R (35) |
| BITCOIN | Filtr wejścia | +0.28R (13) | +0.09R (16) | +0.10R (14) | -1.05R (17) |
| ETHEREUM | Baseline | -0.10R (42) | +0.07R (39) | -0.13R (42) | -0.41R (36) |
| ETHEREUM | Filtr wejścia | +0.09R (15) | -0.46R (13) | -0.21R (15) | -0.30R (13) |
## Interpretacja i ograniczenia

- Obie wersje używają identycznych foldów OOS, tego samego deterministycznego scorera, poziomów ATR, limitów portfelowych i modelu kosztów. Nowy wariant różni się wyłącznie bramką `validate_pullback_entry`.
- Symulator egzekwuje wejście na następnym open, ASK/BID zależnie od strony, SL/TP na executable-side OHLC, stop wygrywa konflikt SL/TP, obsługuje gap-stop, max holding, dzienny limit straty 2R, limit 3 transakcji dziennie oraz zamknięcia EOD/weekend (crypto bez wymuszonego EOD/weekend).
- Koszty: prowizja 0 z przyjętej tabeli XTB; finansowanie per instrument z `cost_assumptions.json` i rollover proxy 22:00 UTC; spread z historycznego Dukascopy BID/ASK, a nie rzeczywistego spreadu XTB. Poślizg jest nieznany: placeholder 0, więc wszystkie wyniki mają `costs_complete=false`. Nie uwzględniono FX conversion ani kalendarza potrójnego swapu.
- Kapitał początkowy 1000 jest resetowany dla każdego folda; ryzyko 1% bieżącego kapitału na transakcję. `Max DD (R)` w tabeli jest liczone na chronologicznie sklejonej sekwencji OOS; `max_fold_drawdown_r` w CSV pokazuje najgorszy drawdown pojedynczego folda. Średni kapitał końcowy jest średnią z czterech niezależnie resetowanych foldów. PnL kapitałowy jest tylko przybliżeniem, bo brak konwersji walut i specyfikacji kontraktów XTB.
- Scorer to uproszczona, pojedyncza rama czasowa z `backtest._score_at_index`; nie obejmuje pełnego live MTF, newsów, makro, Mistral/Groq Vision ani adaptacyjnych wag. To nie jest pełna replika produkcyjnego agenta.
- Godziny EOD/Friday są jawnie przyjętymi ustawieniami symulatora, nie potwierdzonym harmonogramem każdego instrumentu XTB.

**Wniosek operacyjny:** nie aktywować automatycznie nowego filtra ani nie traktować dodatniego wyniku pojedynczego rynku jako dowodu przewagi. Wymagany jest test z rzeczywistym poślizgiem XTB i nietknięty holdout po zamrożeniu modelu/parametrów.

## Artefakty

- `summary.csv` — zagregowane metryki.
- `summary.json` — metryki foldów i instrumentów.
- `data_manifest.json` — metodologia i założenia kosztowe.
