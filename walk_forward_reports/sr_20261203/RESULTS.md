# Walk-forward S/R — wyniki eksperymentu

Data uruchomienia: 2026-12-03. Interwał: 60m. Zakres: 2y. Horyzont etykiety: 24 bary. Porównanie OOS: baseline vs adaptive bez S/R vs adaptive + S/R.

## Wyniki

| Rynek | Bary | Transakcje OOS | Foldy | Baseline (R/trade) | Adaptive (R/trade) | Adaptive + S/R (R/trade) | Adekwatna próba? |
|---|---:|---:|---:|---:|---:|---:|:---:|
| EUR/USD | 12255 | 88 | 11 | 0.270 | -0.498 | -0.631 | tak |
| S&P500 | 3466 | 16 | 2 | -0.053 | 0.442 | 0.196 | nie |
| DAX | 4517 | 24 | 3 | 0.082 | -0.209 | -1.117 | nie |
| GOLD | 11402 | 80 | 10 | 0.301 | -0.354 | -0.123 | tak |
| BITCOIN | 17489 | 128 | 16 | -0.087 | -0.456 | 0.144 | tak |
| ETHEREUM | 17486 | 128 | 16 | -0.798 | -0.131 | -0.018 | tak |

## Najważniejsze obserwacje

- S/R nie daje stabilnej przewagi na całym uniwersum. Wśród czterech rynków z adekwatną próbą (>=30 transakcji OOS i >=3 foldy) dodatnie expectancy modelu adaptive + S/R wystąpiło tylko na BITCOIN (+0.144R/trade).
- EUR/USD: baseline +0.270R, adaptive -0.498R, adaptive + S/R -0.631R — S/R pogorszyło wynik względem modelu adaptacyjnego i baseline.
- GOLD: baseline +0.301R, adaptive -0.354R, adaptive + S/R -0.123R — S/R poprawiło model adaptacyjny, ale nie odwróciło go w wynik dodatni.
- BITCOIN: baseline -0.087R, adaptive -0.456R, adaptive + S/R +0.144R — jedyny wyraźnie dodatni wynik wariantu S/R w próbie uznanej za adekwatną; foldy nadal są zmienne.
- ETHEREUM: adaptive + S/R -0.018R — poprawa względem adaptive (-0.131R), ale nadal wynik ujemny / bliski zera.
- S&P500 (16 transakcji / 2 foldy) i DAX (24 / 3) nie spełniają progu minimalnej próby, więc ich wyniki nie są podstawą do wniosku.

## Ablation

- BITCOIN: pełny zestaw S/R jest dodatni, ale każda pojedyncza grupa cech w modelu ablation pozostaje ujemna. To może wskazywać na interakcje między grupami, ale wymaga niezależnej walidacji.
- EUR/USD: sama konfluencja MTF miała dodatnie expectancy (+0.186R), lecz pełny zestaw S/R był wyraźnie ujemny.
- GOLD: sama konfluencja MTF była bliska zera (+0.020R); pozostałe pojedyncze grupy były ujemne.
- ETHEREUM: sama jakość stref miała +0.109R, ale pełny zestaw S/R pozostał lekko ujemny.

## Ograniczenia i interpretacja

- Wszystkie dane w tym uruchomieniu pochodziły z Yahoo Finance. Brak `TWELVEDATA_API_KEY` i `CRYPTOCOMPARE_API_KEY` wymusił fallback Yahoo dla EUR/USD i krypto.
- Zastosowano wyłącznie ogólny koszt zastępczy 4 bps round-trip dla każdego instrumentu (`cost_is_instrument_specific=false`). To nie jest kalibracja spreadu, prowizji, poślizgu ani finansowania u XTB; wyniki są kierunkowe i mogą się istotnie zmienić po wprowadzeniu rzeczywistych kosztów.
- S/R nie powinno być włączane do produkcyjnego scoringu na podstawie tego eksperymentu. Wynik BTC jest interesujący, ale nie dowodzi stabilnej przewagi; potrzebne są koszty brokerowe, dłuższa walidacja, testy per reżim i niezależny okres OOS.
- Raport nie modyfikuje wag modelu, sygnałów live ani logiki egzekucji.

Pliki szczegółowe: `summary.csv` i `summary.json` (w tym fold details i wyniki ablation).
