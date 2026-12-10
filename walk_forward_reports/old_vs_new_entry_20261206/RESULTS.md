# Dukascopy walk-forward: stara logika vs nowy filtr wejścia

**Data uruchomienia:** 2026-12-06 04:58 UTC  
**Dane:** 1H BID/ASK Dukascopy, 2024-01-01 do 2026-12-03 23:00 UTC  
**Test:** 4 expanding walk-forward folds; train 6,000 wierszy, validation 250, OOS 1,000, krok 6,000; embargo 24 świece; horyzont 24 świece.  
**Próg:** zamrożony 0.60, bez dobierania go na OOS. Stare i nowe wejścia mają identyczne okresy OOS dla każdego instrumentu.

## Wyniki OOS

| Instrument | Wariant | Transakcje | Foldy | Expectancy (R) | PF | Max DD (R) | Win rate |
|---|---|---:|---:|---:|---:|---:|---:|
| EUR/USD | Stara logika (baseline) | 130 | 4/4 | +0.201 | 1.097 | 47.18 | 46.9% |
| EUR/USD | Nowa logika (filtr wejścia) | 82 | 4/4 | +0.222 | 1.215 | 21.17 | 46.3% |
| S&P500 | Stara logika (baseline) | 136 | 4/4 | -0.713 | 0.694 | 136.25 | 44.9% |
| S&P500 | Nowa logika (filtr wejścia) | 89 | 4/4 | -0.926 | 0.511 | 102.52 | 47.2% |
| DAX | Stara logika (baseline) | 134 | 4/4 | -0.826 | 0.723 | 161.07 | 46.3% |
| DAX | Nowa logika (filtr wejścia) | 78 | 4/4 | +0.557 | 1.471 | 25.44 | 52.6% |
| GOLD | Stara logika (baseline) | 133 | 4/4 | -0.576 | 0.710 | 98.99 | 50.4% |
| GOLD | Nowa logika (filtr wejścia) | 86 | 4/4 | +0.153 | 1.154 | 18.84 | 51.2% |
| BITCOIN | Stara logika (baseline) | 150 | 4/4 | +0.040 | 1.043 | 20.00 | 50.7% |
| BITCOIN | Nowa logika (filtr wejścia) | 118 | 4/4 | -0.335 | 0.695 | 45.40 | 41.5% |
| ETHEREUM | Stara logika (baseline) | 150 | 4/4 | -0.064 | 0.933 | 29.68 | 46.0% |
| ETHEREUM | Nowa logika (filtr wejścia) | 117 | 4/4 | +0.098 | 1.110 | 17.87 | 43.6% |

## Fold consistency nowego filtra wejścia

| Instrument | OOS expectancy per fold (R) |
|---|---|
| EUR/USD | +1.513 (25 trans.), -0.879 (19 trans.), +0.383 (19 trans.), -0.537 (19 trans.) |
| S&P500 | -1.822 (23 trans.), -0.114 (22 trans.), -0.745 (23 trans.), -0.993 (21 trans.) |
| DAX | +0.457 (19 trans.), -0.146 (22 trans.), -0.138 (21 trans.), +2.555 (16 trans.) |
| GOLD | -0.012 (21 trans.), +0.186 (22 trans.), +0.324 (22 trans.), +0.103 (21 trans.) |
| BITCOIN | -0.219 (30 trans.), -0.429 (29 trans.), -0.218 (30 trans.), -0.482 (29 trans.) |
| ETHEREUM | -0.243 (30 trans.), +0.349 (29 trans.), +0.091 (30 trans.), +0.212 (28 trans.) |

## Interpretacja

- Nowy filtr ograniczył liczbę transakcji na każdym rynku. Nie poprawił wyników uniwersalnie.
- Największa poprawa wystąpiła na DAX (expectancy -0.826R → +0.557R; PF 0.723 → 1.471) i GOLD (-0.576R → +0.153R). GOLD ma jednak niewielką przewagę, a test nie obejmuje poślizgu.
- ETHEREUM poprawił expectancy (-0.064R → +0.098R), ale przewaga jest mała.
- EUR/USD poprawił expectancy tylko nieznacznie (+0.201R → +0.222R), przy mniejszej liczbie transakcji.
- S&P500 pogorszył się (-0.713R → -0.926R). BITCOIN pogorszył się (+0.040R → -0.335R), a wszystkie cztery foldy nowego wariantu były ujemne.
- DAX ma dodatnie pooled expectancy, ale dwa środkowe foldy są blisko zera/ujemne; wynik zależy mocno od foldów 1 i 4. To nie jest jeszcze dowód stabilnej przewagi.

## Ważne ograniczenia — nie utożsamiać z pełnym backtestem produkcyjnym

1. To porównanie izoluje nową bramkę `validate_pullback_entry` (korekta dwóch świec, RSI i odległość od SMA20 <= 1.5 ATR) na wspólnym deterministycznym scorerze bazowym. Nie odtwarza całego produkcyjnego scoringu `agent.py` (news, makro, Vision AI, online FeatureWeights, dynamiczne thresholdy) ani starej strategii Pine 1:1.
2. `--no-sr` pomija kosztowną rekonstrukcję S/R/MTF w tym eksperymencie. Wsparcia/opory nadal wpływają na produkcyjny scorer, lecz nie zostały osobno odtworzone w tym porównaniu.
3. Nie zasymulowano jeszcze EOD/weekend exits, dziennego limitu strat i limitu transakcji jako elementów symulacji pozycji. Wyniki nie obejmują więc pełnego wpływu nowych zasad sesyjnych/ryzyka.
4. BID/ASK jest historycznym proxy Dukascopy, nie rzeczywistymi fillami XTB. Spread jest w cenach wykonania; prowizja 0 i historyczne finansowanie z tabeli kosztów są dodane. Slippage i FX conversion są wyłączone (`costs_complete=false`).
5. Pozycja jest oceniana w uproszczonym horyzoncie 24 świec z ryzykiem 1.5 ATR; nie odtwarza pełnej ścieżki stop/target ani rzeczywistego zarządzania pozycją.
6. Dane obejmują świece godzinowe, a nie ticki; nie da się wiarygodnie odtworzyć intrabar kolejności SL/TP ani spreadu w momencie wykonania.

**Wniosek:** wynik uzasadnia dalsze badanie filtra wejścia na DAX, GOLD i ETH, ale nie uzasadnia jego bezwarunkowego wdrożenia na wszystkich instrumentach. Nie zmieniajmy jeszcze aktywnej strategii na podstawie tych rezultatów. Następny krok to pełna symulacja pozycji z EOD/weekend, SL/TP, dziennym limitem straty oraz kosztami poślizgu z rzeczywistych filli.

## Artefakty

- `summary.csv` — porównanie zagregowane.
- `summary.json` — metryki i foldy.
- `data_manifest.json` — dane i konfiguracja.
