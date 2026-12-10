# Audyt i plan wydzielenia silnika strategii

## Stan wyjściowy (2026-12-06)

`agent.py` jest obecnie jednocześnie orkiestratorem cyklu, warstwą integracji danych/AI, filtrem ryzyka, scorerem strategii, warstwą sizingu oraz właścicielem lifecycle sygnałów. `analyze_market()` wykonuje te odpowiedzialności w jednym przebiegu.

### Granice odpowiedzialności znalezione w `agent.py`

1. **Dane i kontekst:** pobranie 1h i 15m, odrzucanie niedomkniętych świec, wskaźniki, MTF, dywergencje, reżim, news, makro, Vision i MTF S/R.
2. **Strategia/scoring:** głosy SMA20/SMA50/RSI/VWAP; S/R zależne od reżimu; bias świecowy; order flow; POC; bonus MTF; kara za dywergencję; news high impact; makro medium/high; chart AI z wagą reversal; opcjonalny blend FeatureWeights 50/50.
3. **Warunki wejścia:** confidence threshold per instrument, `validate_pullback_entry`, spread-vs-stop/target guard.
4. **Ryzyko i pozycja:** SL/TP z ATR, sizing przez fractional Kelly / performance stats.
5. **Lifecycle i obserwowalność:** near-miss, shadow score, sygnały, learning ledger, Telegram i późniejsze monitorowanie otwartych sygnałów przez `SignalManager`.

### Pierwsza ekstrakcja

Deterministyczny scoring i blend modelu zostały przeniesione do `strategies/current.py`. `agent.analyze_market()` nadal pobiera dane, przygotowuje kontekst, wykonuje filtry, loguje i zwraca ten sam kontrakt sygnału. Nie zmieniono progów, wag, kolejności składników, model blend, SL/TP, sizingu ani cyklu sygnału.

Celowo NIE przeniesiono jeszcze `SignalManager`, pobierania danych, news/AI, sizingu ani side-effectów. Najpierw utrwalamy kontrakt i testy, następnie w kolejnych etapach wydzielimy wspólny interfejs strategii i osobny silnik lifecycle.

## Ryzyka wymagające zachowania przy refaktorze

- Niedomknięte świece: `analyze_market()` filtruje 1h oraz 15m według `decision_at`; nie wolno wprowadzić look-ahead.
- S/R MTF jest obecnie obserwacyjne i nie wpływa na live confidence.
- `validate_pullback_entry` jest aktywnym filtrem wejścia, nie tylko wskaźnikiem.
- FeatureWeights wpływa na confidence dopiero po `is_ready()`, przez blend 50/50.
- `AdaptiveThreshold` jest per instrument.
- SL/TP: 1.5 ATR / 2.5 ATR; sizing przez istniejący fractional Kelly.
- `SignalManager` aktualizuje MAE/MFE, lifecycle, outcome i modele; nie wolno dublować aktualizacji ani rozstrzygać świec inaczej.
- Rzeczywiste koszty execution nie są w pełni znane; `costs_verified=False` pozostaje bez zmian.

## Następne kroki architektury

1. Dokończyć charakterystykę i testy parytetu obecnego scorera, następnie przenieść całą logikę strategii (nie integracje) do klasy `CurrentStrategy`.
2. Wprowadzić wspólne modele `MarketSnapshot`, `StrategySignal`, `PositionPlan`, `ExitDecision` i protokół `Strategy`; najpierw adapter legacy bez zmiany zachowania.
3. Dodać `AlternativeStrategy` jako osobny, deterministyczny moduł z własną konfiguracją i testami.
4. **Multi-Strategy Backtester — wdrożony:** wspólne BID/ASK, snapshoty punktowe, koszty, lifecycle pozycji, OOS walk-forward i raporty per strategia/instrument.
5. **Strategy Selector — wdrożony:** per instrument, jawny `NO_STRATEGY`, minimalna próba/foldy, dolna granica expectancy, stabilność, DD i kompletność kosztów; wybór tylko na podstawie wcześniejszych OOS foldów.
6. Shadow Mode z osobnym ledgerem, niezmiennym feedem i techniczną blokadą execution; shadow nie może tworzyć/zmieniać rzeczywistych zleceń.

## Kryterium braku zmiany zachowania

Przed i po każdym refaktorze muszą być identyczne dla tych samych wejść: score long/short, confidence, direction, threshold result, entry filter result, SL/TP, position size, sizing method oraz finalny payload sygnału. Dodatkowo pełny dotychczasowy zestaw testów musi przechodzić.

## Wspólny kontrakt strategii — etap 2

`strategies/interface.py` definiuje neutralne wobec konkretnej strategii modele:

- `MarketSnapshot` — punktowy, oznaczony czasem obraz rynku i cechy wejściowe;
- `StrategySignal` — kierunek, confidence, entry, identyfikator strategii i metadane;
- `PositionPlan` — SL, TP, ryzyko i opcjonalny maksymalny czas trzymania;
- `PositionState` — pozycja przekazywana do logiki zarządzania;
- `ExitDecision` — HOLD/CLOSE z powodem i opcjonalną ceną referencyjną;
- `StrategyContext` — parametry i kontekst kapitału bez globalnego stanu;
- `Strategy` — protokół `generate_signal()` + `manage_position()`.

Kontrakt waliduje m.in. strefę czasową timestampów, confidence 0–1, dodatnie ceny, poprawną stronę SL/TP oraz zakres ryzyka. Strategie mają być deterministyczne i pozbawione I/O: nie pobierają danych, nie zapisują stanu, nie wysyłają Telegrama i nie składają zleceń. Integracja legacy z pełnym `SignalManager` zostanie wykonana w kolejnym etapie po testach parytetu.

## Druga strategia — etap 3

`strategies/trend_pullback.py` implementuje niezależny kandydat `trend_pullback_v1`:

- zgodność EMA20/EMA50/EMA200 i kierunku wyższego interwału;
- minimalny ADX (domyślnie 22);
- RSI w zakresie 50–68 dla LONG i 32–50 dla SHORT;
- potwierdzony pullback w stronę EMA20 oraz odległość nie większa niż 0,75 ATR;
- SL 1,5 ATR, TP 3 ATR i limit trzymania 72 świec;
- jawny `manage_position()` z konserwatywnym rozstrzyganiem świecy dotykającej jednocześnie SL i TP (SL wygrywa), obsługą gapu i limitem czasu.

Confidence jest wyłącznie ranking score, a nie skalibrowanym prawdopodobieństwem. Strategia nie pobiera danych, nie zapisuje stanu i nie składa zleceń. Nie jest podłączona do live trading.

## Multi-Strategy Backtester — etap 4

`multi_strategy_backtest.py` uruchamia strategie osobno, ale na tych samych wejściowych BID/ASK bars, timestampach, foldach OOS i profilu kosztów. Każda strategia dostaje `MarketSnapshot` przez `snapshot_factory`, generuje `StrategySignal`, a wspólny `simulate_portfolio()` odpowiada za wykonanie next-bar-open, BID/ASK, spread, prowizję, finansowanie, poślizg scenariuszowy, limity dzienne, SL/TP i zamknięcia sesyjne. Per-signal `max_holding_bars` i `manage_position()` są respektowane.

`strategies/historical_snapshots.py` rekonstruuje 4h i 1d wyłącznie z kompletnych bucketów, dostępnych najpóźniej na timestampie decyzji. Test porównujący snapshot przy pełnej historii i historii uciętej po świecy decyzji chroni przed look-ahead. `strategies/legacy_current.py` używa wydzielonego scoring core jako proxy z normalizacją do maksymalnej punktacji dostępnych wejść (próg 0.60 nie jest progiem live); brak historycznych news/makro/Vision/FeatureWeights, pełnych S/R i danych wolumenowych jest raportowany, a nie uzupełniany fikcyjnymi wartościami.

Uruchomienie na sześciu rynkach: `python scripts/run_multi_strategy_walk_forward.py`. Wymagane są pliki Dukascopy `data/dukascopy/*.csv`; runner nie pobiera ich automatycznie. Raport zawiera transakcje, expectancy, PF, drawdown i rozrzut foldów. Koszty pozostają niekompletne: spread Dukascopy nie jest spreadem XTB, a poślizg jest nieznany. Framework nie wybiera zwycięzcy i nie wpływa na live trading.

### Wynik pierwszego porównania sześciu rynków (2026-12-06)

Dane Dukascopy 1h BID/ASK obejmują 2024-01-01–2026-12-03: 153 032 świece w sześciu instrumentach. Zastosowano cztery expanding folds na instrument, 6 000 train / 250 validation / 1 000 OOS, krok 6 000 i embargo 24 świece. Obie strategie były zamrożone; train/validation nie służyły do strojenia.

- `trend_pullback_v1`: EUR/USD +0,117R (46 transakcji), S&P500 -0,052R (37), DAX +0,305R (30), GOLD +0,111R (46), BITCOIN -0,003R (47), ETHEREUM -0,133R (62).
- `current_available_inputs_proxy_v1`: EUR/USD -0,065R (272), S&P500 -0,120R (264), DAX +0,047R (285), GOLD +0,043R (276), BITCOIN -0,022R (259), ETHEREUM -0,123R (254).

Nie uznajemy tego za dowód przewagi: próby trend-pullback są małe w poszczególnych foldach, wyniki różnią się między rynkami, a koszty pozostają niekompletne (`costs_complete=false`). Dodatkowo baseline jest proxy z normalizacją dostępnych wejść, nie pełną repliką live confidence. Nie aktywować strategii ani nie stroić selektora na tych wynikach. Pełny raport: `walk_forward_reports/multi_strategy_20261206/RESULTS.md`.

Symulacje są niezależne per instrument i strategię; nie agregują jednego wspólnego rachunku, korelacji ani limitów łącznej ekspozycji. To pozostaje do rozbudowy/oceny przed użyciem Strategy Selector.

## Strategy Selector — etap 5

`strategy_selector.py` udostępnia jawny wybór per instrument albo `NO_STRATEGY`. Kandydat musi spełnić jednocześnie: minimum 30 transakcji, minimum 3 foldy z transakcjami, co najmniej 60% dodatnich foldów, dodatnią jednostronną dolną granicę 95% przedziału t-Studenta dla expectancy (wariancja liczona po foldach, nie po pojedynczych transakcjach), max drawdown do 20R oraz kompletne koszty. Wartości są konfigurowalne, ale runner M15 używa konserwatywnych ustawień domyślnych.

`run_strategy_selector_walk_forward()` dla folda N używa wyłącznie wyników kandydatów z foldów wcześniejszych. OOS foldy muszą być niepokrywające się (`step >= test_size`); bieżący fold nie może wybierać samego siebie. Pierwszy fold zawsze zwraca `NO_STRATEGY`. Przy aktualnych danych kosztowych (spread Dukascopy nie jest spreadem XTB, slippage nieznany) `costs_complete=false`, więc selector domyślnie odrzuca wszystkich kandydatów. Nie zmieniamy progu, aby wymusić wybór.

## Trzecia strategia — Mean Reversion Trend M15

`strategies/mean_reversion_trend.py` implementuje `mean_reversion_trend_m15_v1` jako oddzielnego kandydata. Odtwarza Bollinger(20,2), EMA200 + slope(16), RSI7, Stochastic(5,3,3), ATR14, sesje 09:00–14:30 i 15:45–21:30 Europe/Warsaw, potwierdzenie wybicia high/low świecy setupowej na kolejnej świecy, limit 2 wejść dziennie, SL 1.5 ATR (1.9 dla GOLD), TP1 1.1 ATR / 50%, TP2 2 ATR / pozostałe 50%, break-even po TP1 i wyjścia RSI/Stochastic/opposite signal. Nie dodano arbitralnego limitu świec (Pine go nie ma); sizing pozostaje wspólnym 1% risk/trade zamiast Pine 10% notional, a koszty pochodzą z przyjętego profilu XTB, nie z nagłówka Pine.

Wspólny `simulate_portfolio()` obsługuje partial close z proporcjonalnym naliczaniem prowizji/finansowania dla zamkniętej i pozostającej części. SL wygrywa, jeśli w tym samym barze dotknięto SL i TP1. Po TP1 TP2 jest sprawdzane od następnego bara, aby nie zakładać intrabar sequence. W Pine `if useEodClose and not inSession` zamykałoby pozycję również w przerwie pomiędzy oknami; port nie powiela tego zachowania i zamyka po ostatnim oknie.

`build_quote_snapshot_factory()` obsługuje M15, buduje kompletne 4h/1d z 16/96 świec M15 i udostępnia tylko zamknięte bucket-y. Runner liczy wskaźniki M15 na BID OHLC (zgodnie z bazą wykresu xStation), a egzekucję pozostawia na executable BID/ASK. Wolumen jest przenoszony z danych BID wyłącznie wtedy, gdy rzeczywiście występuje w źródle. Domyślne `require_volume=True` wymaga pełnych 20 świec wolumenu; brak wolumenu oznacza brak sygnału, nie syntetyczne wartości.

Runner: `scripts/run_m15_strategy_selector.py`; downloader: `scripts/dukascopy_data.py --timeframe m15`. Runner porównuje wszystkie trzy strategie na tym samym M15 feedzie, tych samych foldach, BID/ASK i kosztach. Dane M15 nie zostały jeszcze pobrane, więc nie ma wyników backtestu i nie deklarujemy przewagi nowej strategii.

## Wyniki M15 i decyzja (2026-12-06)

Pobrano 480,477 świec M15 BID/ASK dla sześciu rynków (2024-01-01–2026-12-03). Provider volume był obecny w 100% barów, ale nie jest to rzeczywisty wolumen transakcyjny XTB. Walk-forward: train 20,000 / validation 3,000 / OOS test 3,000 / step 3,000 / embargo 96 barów; łącznie 111 foldów. Selector zwrócił `NO_STRATEGY` w 111/111 foldach. `mean_reversion_trend_m15_v1` osiągnęła +0.192R i PF 1.577 na S&P500, ale tylko 9 transakcji; na pozostałych rynkach 0–3 transakcje i brak potwierdzonej przewagi. Current proxy i trend pullback miały ujemną expectancy na wszystkich sześciu instrumentach, ale były wcześniej konfigurowane głównie na 1H i uruchomiono je tu na M15 bez skalowania okresów; to test przenośności, nie zastępstwo ich benchmarku 1H. Current proxy dodatkowo nie ma historycznych news/macro/Vision AI, FeatureWeights ani pełnych wejść S/R. Koszty nadal niekompletne: spread Dukascopy jest proxy, nie rzeczywistym spreadem XTB; slippage pozostaje niezmierzony. Decyzja: nie aktywować żadnej strategii. Pełny raport: `walk_forward_reports/m15_selector_20261206/RESULTS.md`.


## Research governance — etap 1 (2026-12-06)

- Dodano append-only Experiment Log per instrument. Każdy agregat strategii i każdy fold z runnerów 1H/M15 jest osobną próbą; log przechowuje fingerprint danych, split, parametry, metryki i source revision.
- Dodano immutable Strategy Archive per instrument. Parametry i config hash są archiwizowane razem ze strategią i eksperymentem źródłowym; zmiana parametrów bez zmiany wersji jest blokowana.
- `sealed_holdout` jest odrzucany przez log dostępny agentom. Dedykowany vault/evaluator został wdrożony w etapie 2; brak jeszcze świeżego, nietkniętego zbioru danych.
- Katalogi `research_experiments/` i `strategy_archive/` są zapisywane wyłącznie w zaszyfrowanym runtime cache Actions, nie w Git.
- Runner zapisuje agregat oraz wszystkie foldy walk-forward. Agentowe hipotezy/odrzucenia przed backtestem zostaną podłączone wraz z Research Swarm; API logu już obsługuje statusy `rejected` i `failed`.


## Sealed hold-out — etap 2 (2026-12-06)

- Dodano szyfrowany vault z AES-256-CBC + HMAC-SHA256; PBKDF2-HMAC-SHA256 600k iteracji wyprowadza osobne klucze enc/mac. HMAC jest weryfikowany przed odszyfrowaniem.
- Hold-out jest odszyfrowywany wyłącznie do pamięci; szczegółowy wynik jest szyfrowany osobno. Publiczny receipt/ledger nie ujawnia metryk.
- Jeden fingerprint datasetu może być oceniony tylko raz, w jednej paczce zamrożonych kandydatów (maks. 50). `consumed.json` zabezpiecza przed powtórzeniem również po częściowym błędzie zapisu ledgera.
- Klucz `SEALED_HOLDOUT_KEY` jest niezależny od `STATE_ENCRYPTION_KEY` i celowo nie występuje w scheduled `agent.yml`. Vault nie jest w Git ani w runtime cache agenta.
- Nie zapieczętowano istniejących danych Dukascopy, ponieważ były już używane w eksperymentach. Potrzebny jest nowy, późniejszy okres danych po zamrożeniu strategii, progów, kosztów i batcha kandydatów.
