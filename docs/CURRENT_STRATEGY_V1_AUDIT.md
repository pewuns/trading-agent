# Audyt strategii nr 1 — current_mtf_v1

**Data audytu:** 2026-12-16  
**Zakres:** statyczny przegląd kodu na branchu `refactor/current-strategy-rules`, HEAD przed tym dokumentem: `df3a5057f49074c77fa8fefff8cace77ff3562c6`.  
**Status:** audyt kodu zakończony; audyt empiryczny pełnego live V1 pozostaje częściowo otwarty. Nie zmieniono logiki V1 ani przypisań instrumentów.

## 1. Wnioski zarządcze

1. **V1 pozostaje aktywną strategią wszystkich instrumentów.** W `agent.py` wszystkie wpisy MARKETS są przypisane do `current_mtf_v1`. Ten audyt nie zmienia tej konfiguracji.
2. **Potwierdzono istotną lukę filtra kosztowego:** żaden z 21 wpisów MARKETS nie definiuje `observed_spread_fraction`. Agent odczytuje tę wartość przez `market_info.get(...)`, więc w obecnej konfiguracji otrzymuje `None`. `CurrentStrategy.evaluate()` wywołuje filtr spreadu wyłącznie, gdy spread jest dostępny. W efekcie filtr spread/SL/TP jest obecnie pomijany dla wszystkich instrumentów.
3. **Confidence nie jest prawdopodobieństwem.** To znormalizowany ranking score, opcjonalnie mieszany 50/50 z wynikiem regresji logistycznej. Brakuje dowodu kalibracji do rzeczywistego prawdopodobieństwa sukcesu.
4. **Skala score nie jest spójna z mianownikiem 10.** Przy typowym zakresie sentymentów [-1, 1] maksymalny wynik jednej strony może dojść do 12.5, a confidence jest obcinane do 1.0. Występuje więc saturacja i utrata rozróżnienia między mocnymi sygnałami.
5. **Regime UNKNOWN dostaje pełny bonus trendowy.** W scorerze bonus 1.5 jest przypisywany dla każdego reżimu innego niż RANGE, w tym UNKNOWN. Brak ADX może zatem zwiększyć bonus zamiast go wyłączyć.
6. **Istnieją raporty walk-forward i selektor strategii**, ale nie stanowią one pełnej rekonstrukcji produkcyjnego V1. Historyczny proxy nie ma pełnych historycznych wejść AI/news/macro/FeatureWeights/S/R. Wymóg kompletnych kosztów prawidłowo blokuje promocję kandydatów.
7. **Nie ma podstaw do przebudowy V1 w miejscu.** Rekomendacja pozostaje taka sama: zamrozić V1 jako benchmark, a poprawki badać w oddzielnej strategii V2.

## 2. Zakres i przepływ produkcyjny

`analyze_market()` w `agent.py`:
- pobiera zamknięte świece 60m, oblicza wskaźniki i stosuje filtry zmienności oraz płynności;
- pobiera zamknięte świece 15m dla wejścia;
- oblicza analizę MTF, dywergencje i reżim na bazie ADX z 1h;
- dołącza ostatnie dostępne analizy news, makro i chart AI;
- buduje snapshot i kontekst strategii, a następnie wywołuje `CurrentStrategy.evaluate()`;
- dla odrzuceń zapisuje near-miss; dla sygnałów przekazuje wynik do sizingu i dalszego lifecycle.

Pobieranie danych, AI, telemetry, sizing i lifecycle nadal pozostają w orkiestracji agenta. Sama strategia jest deterministycznym adapterem logiki decyzyjnej dla dostarczonych danych.

## 3. Dokładna punktacja V1

Domyślne parametry:
- bazowy próg confidence: 0.60 (`CONFIDENCE_THRESHOLD`), dalej może go nadpisywać per-instrument `AdaptiveThreshold`;
- MTF bullish: 0.55; MTF bearish: 0.45;
- ADX trend threshold: 25;
- mianownik confidence: 10.0;
- chart AI wchodzi do scoringu od confidence 0.50.

| Składnik | LONG / SHORT | Waga |
|---|---|---:|
| Cena względem SMA20 | powyżej / poniżej | 1.0 |
| Cena względem SMA50 | powyżej / poniżej | 1.0 |
| RSI | >50 / <=50 | 1.0 |
| Cena względem VWAP | powyżej / poniżej | 1.0 |
| Reakcja S/R | kierunek reakcji | 0.5 w TREND/UNKNOWN; 1.0 w RANGE |
| Bias formacji świecowych | bull / bear | 0.5 |
| Order flow | delta >0 / <0 | 0.5 |
| Cena względem POC | powyżej / poniżej | 0.5 |
| MTF trend score | >0.55 / <0.45 | 1.5 poza RANGE; 0.75 w RANGE |
| Dywergencja | kara obu stron | -0.5 |
| News | tylko impact=high | 2.0 × dodatni/ujemny sentyment |
| Macro | impact=high/medium | 1.0 / 0.5 × sentyment |
| Chart AI | confidence >=0.50 | 1.0; 1.5 przy reversal_expected |

Szczegóły:
- Składniki SMA20, SMA50, RSI i VWAP dają łącznie do 4 punktów. POC i MTF dokładają kolejne głosy związane z położeniem ceny/trendem. To uzasadnia hipotezę o współliniowości, ale sam kod nie dowodzi, że ich korelacja w danych jest wysoka.
- S/R używane w scorerze pochodzi z `classify_support_resistance_reaction`. Osobna analiza MTF S/R jest w aktualnym agencie opisana jako obserwacyjna i nie wpływa na live confidence.
- RSI=50 jest przypisywane do SHORT (warunek LONG to ściśle >50).
- Dla TREND: przy sentymentach w zakresie [-1,1] suma maksymalnych dodatnich składników może wynieść 12.5 (4 + 0.5 + 0.5 + 0.5 + 0.5 + 1.5 + 2 + 1 + 1.5). Dla RANGE maksimum to 11.75. Obie wartości przekraczają mianownik 10.
- Confidence jest liczone jako score/10, obcinane do [0,1]. Nie ma osobnej kary za małą różnicę między long_confidence i short_confidence; kierunek wybiera większa wartość.
- News i macro sentiment w manualnym scorerze nie są ograniczane do [-1,1]. Feature builder ogranicza ich kopie używane przez model, ale sam score manualny nie wykonuje takiego clampowania.

### Blend modelu

Gdy `FeatureWeights.is_ready()` zwraca True:
- `long_confidence = 0.5 × manual_long_confidence + 0.5 × p_up`;
- `short_confidence = 0.5 × manual_short_confidence + 0.5 × (1-p_up)`.

Model to online logistic regression/SGD. W kodzie predykcja sigmoid nie jest kalibrowana na osobnym zbiorze kalibracyjnym. Sam fakt zwracania wartości z zakresu 0–1 nie czyni jej skalibrowanym prawdopodobieństwem.

Aktualny pipeline sygnału zapisuje `costs_verified=False`; near-miss również startuje z `costs_verified=False`, a tracker aktualizuje FeatureWeights tylko dla próbek z jawnym `costs_verified=True`. Nie należy zakładać, że model uczy się z bieżących sygnałów bez sprawdzenia stanu modelu i pochodzenia zatwierdzonych próbek.

## 4. Entry gate i ryzyko

### Pullback entry

`validate_pullback_entry()` wymaga:
- ATR dodatniego i ceny w odległości maksymalnie 1.5 ATR od SMA20;
- co najmniej dwóch zamkniętych świec 15m;
- LONG: poprzednia świeca spadkowa, ostatnia wzrostowa, ostatni close wyższy od poprzedniego, RSI <70;
- SHORT: poprzednia wzrostowa, ostatnia spadkowa, ostatni close niższy od poprzedniego, RSI >30;
- ostatni close musi być równy cenie wejścia przekazanej do walidatora.

Gate nie wymaga, aby cena była po właściwej stronie SMA20 ani nie wymaga osobnego minimalnego odstępu score między LONG i SHORT. Jest to prosty dwukandelowy trigger, a nie pełny model struktury pullbacku. Czy generuje nadmierny slippage lub fałszywe odbicia, wymaga testu na danych z realistycznym wykonaniem.

### SL/TP i spread

- SL = 1.5 ATR; TP = 2.5 ATR; nominalne RR = 1:1.67.
- Spread guard wymaga stop distance >=4×spread oraz target distance >=3×spread.
- **Potwierdzona luka konfiguracji:** MARKETS zawiera 21 instrumentów i żaden wpis nie ma `observed_spread_fraction`. Odczyt w agencie zwraca więc None. Strategia pomija spread guard, jeżeli spread_abs jest None. W praktyce obecna konfiguracja nie egzekwuje tego filtra.
- README projektu potwierdza, że agent nie pobiera rzeczywistych brokerowych kwotowań BID/ASK. Nie wolno traktować etykiety `spread_source='bid_ask'` jako dowodu rzeczywistego feedu brokera.
- To nie jest poprawka wprowadzana w tym audycie. V1 pozostaje bez zmian; dla V2 należy wymagać wiarygodnego źródła kosztów lub blokować sygnał.

## 5. Filtry przed strategią

### Zmienność (ATR%)

| Typ rynku | Maksymalny ATR% |
|---|---:|
| Forex | 1.5% |
| Index | 3.0% |
| Commodity | 5.0% |
| Crypto | 8.0% |
| Stock | 5.0% |
| Nieznany | 3.0% |

### Płynność (avg_volume)

| Typ rynku | Minimalny wolumen |
|---|---:|
| Forex | 1,000,000 |
| Index | 100,000 |
| Commodity | 1,000 |
| Crypto | 100 |
| Stock | 200,000 |
| Nieznany | 100,000 |

Wartości są progami bezwzględnymi, zależnymi od jednostki i skali źródła danych. Dodatkowo volume=0 przechodzi filtr jako „metryka niedostarczana”, a nie jako brak dowodu płynności. Bez normalizacji per provider/instrument filtr może zachowywać się nierówno. To wymaga osobnej walidacji na rzeczywistych feedach.

### Reżim

`detect_market_regime()` zwraca TREND dla ADX>=25, RANGE poniżej 25 i UNKNOWN, gdy ADX jest niedostępny. W scorerze UNKNOWN dostaje jednak ten sam bonus MTF co TREND (1.5), co należy traktować jako potwierdzony problem konstrukcyjny do naprawienia w V2.

## 6. Co potwierdzono, a co wymaga danych

### Potwierdzone problemy konstrukcyjne

1. Spread guard jest w praktyce nieaktywny dla wszystkich 21 obecnie skonfigurowanych instrumentów.
2. Mianownik 10 nie odpowiada maksymalnej punktacji; clamp do 1.0 powoduje saturację.
3. UNKNOWN otrzymuje pełny bonus MTF właściwy reżimowi trendowemu.
4. Manualny score i wynik ML są mieszane arbitralnie 50/50 bez wykazanej kalibracji.
5. Płynność opiera się na bezwzględnych progach wolumenu i przepuszcza volume=0.
6. Live backtest parity jest ograniczone: `backtest_mtf.py` zawiera starszą, uproszczoną punktację (m.in. progi MTF 0.6/0.4 i bonus 2.0/1.0), bez pełnego live entry gate, news/macro/chart AI i blendu FeatureWeights. Nie należy traktować go jako dokładnego backtestu produkcyjnego V1.

### Hipotezy wymagające danych

- SMA20/SMA50/VWAP/RSI/POC/MTF mogą być nadmiernie skorelowane i wielokrotnie liczyć ten sam czynnik.
- Pullback gate może wprowadzać konflikt z kierunkiem score lub dawać zbyt późne wejścia.
- Progi RSI 70/30 mogą być zbyt luźne albo nieadekwatne do reżimu.
- News/macro/chart AI mogą wnosić szum lub dominować wynik w określonych warunkach.
- Progi wolumenu mogą różnie działać między providerami i klasami aktywów.
- Sama relacja 1.5 ATR / 2.5 ATR nie mówi, czy expectancy po kosztach jest dodatnia.

### Braki telemetrii

Near-miss zapisuje m.in. stage, reason, confidence, threshold, direction, regime i price_source. Nie daje jednak kompletnej historii wkładu każdego składnika score ani pełnego, znormalizowanego snapshotu wejściowego. Dzienny cache zachowuje tylko najwyższy confidence na rynek. Bez event-level danych nie da się rzetelnie policzyć:
- przejść i odrzuceń na każdym etapie dla wszystkich cykli;
- korelacji i warunkowego IC poszczególnych cech;
- wkładu marginalnego po ablation;
- kalibracji confidence i wyników per reżim/instrument;
- różnicy między spreadem estymowanym a rzeczywistym kosztem wykonania.

## 7. Istniejące wyniki empiryczne — ograniczenia

### Porównanie entry gate, 2026-12-06

W repozytorium jest raport `walk_forward_reports/old_vs_new_entry_20261206/`. Porównuje ten sam deterministyczny baseline z wariantem dodającym live `validate_pullback_entry`; nie jest to pełna rekonstrukcja wszystkich wejść live V1.

| Instrument | Baseline: N / expectancy | Z entry gate: N / expectancy |
|---|---:|---:|
| EUR/USD | 130 / +0.201R | 82 / +0.222R |
| S&P500 | 136 / -0.713R | 89 / -0.926R |
| DAX | 134 / -0.826R | 78 / +0.557R |
| GOLD | 133 / -0.576R | 86 / +0.153R |
| BITCOIN | 150 / +0.040R | 118 / -0.335R |
| ETHEREUM | 150 / -0.064R | 117 / +0.098R |

Entry gate poprawił expectancy w 4 z 6 instrumentów, ale pogorszył ją w 2. Liczba transakcji spadła. To sygnał, że gate może być użyteczny zależnie od rynku, ale nie jest dowodem stabilnej przewagi ani wynikiem pełnego live V1.

Koszty w tym raporcie są niekompletne: spread to zewnętrzny proxy Dukascopy, slippage nieznany, prowizja ustawiona na 0, brak FX conversion. Nie można z tych liczb wnioskować o zysku netto ani gotowości produkcyjnej.

### Stage 5 / M15

Raport M15 z 2026-12-06 zwrócił NO_STRATEGY we wszystkich 111 foldach selektora. Current proxy i Trend Pullback miały ujemną expectancy na sześciu rynkach, ale były skonfigurowane głównie dla 1H i uruchomione na M15 bez przeskalowania okresów. To test przenośności, nie werdykt o produkcyjnym V1 na 1H. Proxy nie ma też pełnych historycznych news/macro/Vision AI, FeatureWeights i wejść S/R. Koszty pozostają niekompletne.

### Stage 5 / H1

W repozytorium odnotowano odświeżony H1 proxy na sześciu rynkach. Wyniki expectancy były bliskie zera: EUR/USD -0.078R, S&P500 +0.001R, DAX +0.081R, GOLD +0.056R, BITCOIN +0.023R, ETHEREUM +0.009R. Wszystkie wiersze oznaczono REVISE, nie deployment-approved. To nadal proxy dostępnych historycznie wejść, nie pełna rekonstrukcja live V1, a koszty nie były kompletne.

## 8. Rekomendowane działania

1. **Nie zmieniać V1** ani przypisań instrumentów w ramach tego audytu.
2. Dodać telemetrię zdarzeń z surowymi wejściami, wkładem każdego składnika, progiem, wersją strategii, spread source i rejection stage.
3. Zweryfikować rzeczywiste koszty na danych brokera: spread, prowizję, slippage, finansowanie i FX conversion. Nie oznaczać statycznej wartości jako BID/ASK.
4. Zbudować pełny replay V1 lub jasno oznaczony proxy; zachować identyczne snapshoty, zamknięte świece, entry gate i lifecycle.
5. Wykonać korelacje, IC/expectancy warunkowe, ablation grup cech i testy stabilności per instrument/reżim.
6. Zdefiniować nową strategię V2 osobno: regime → direction → setup → trigger → risk validation; ograniczyć redundantne głosy, rozdzielić ranking od prawdopodobieństwa i blokować brak wiarygodnych kosztów.
7. Walidować V2 przez niepokrywające się walk-forward, realistyczne koszty, sensitivity, Monte Carlo i shadow forward-only. Promocja tylko jawna i per instrument.

**Decyzja:** V1 pozostaje benchmarkiem i strategią aktywną. Ten dokument nie upoważnia do zmiany parametrów, przypisań, harmonogramu ani workflow.
