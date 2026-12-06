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
4. Multi-Strategy Backtester: ten sam snapshot, quote bars, koszty i foldy; wersje strategii/parametrów zapisane w wynikach.
5. Strategy Selector per instrument z jawnie dozwolonym `NO_STRATEGY`, minimalną próbą, ograniczeniem niepewności i brakiem strojenia na OOS.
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
