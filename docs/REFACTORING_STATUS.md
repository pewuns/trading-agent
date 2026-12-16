# Status refaktoryzacji — Trading Agent

**Stan na:** 2026-12-16  
**Repozytorium:** pewuns/trading-agent  
**Ostatni merge kodu:** c733f91c7efc62db5186426ab6abbe0c3bd23fc5  
**Aktualny etap:** etap 5 — walidacja kosztów i shadow-forward strategii nr 4; V1 replay lifecycle zakończony.  
**Zasada:** każda zmiana zachowania wymaga osobnego testu i pełnego CI; refaktoryzacja nie może zmieniać aktywnej strategii nr 1.

## Zakończone

1. **PR #127 — ekstrakcja reguł strategii nr 1:** MERGED. Reguły S/R i pullback są w module strategii nr 1; usunięto top-level strategy_rules.py.
2. **PR #128 — wspólny runtime strategii:** MERGED jako 52ae077b78ac564949c0fb1a0b467d19c59967e4. PR CI #768 i post-merge #769 zakończone SUCCESS.
   - Dodano StrategyEvaluation i wspólne Strategy.evaluate(snapshot, context).
   - Agent buduje neutralny MarketSnapshot przez strategies.snapshot.build_market_snapshot i korzysta z StrategyRegistry.resolve(...) oraz wspólnego evaluate().
   - Strategie badawcze otrzymały adapter evaluate().
3. **PR #129 — numeracja chronologiczna:** MERGED jako 3d75350b6b69504421d19d0505cc51f1c619ed6b. PR CI #770 i post-merge #771 SUCCESS.
   - Strategia nr 1: strategies/strategy_01_current.py; adapter badawczy: strategies/strategy_01_legacy_current.py.
   - Strategia nr 2: strategies/strategy_02_trend_pullback.py.
   - Strategia nr 3: strategies/strategy_03_mean_reversion_trend.py.
   - Klasy implementacji mają strategy_number; starsze moduły są cienkimi shimami importowymi, bez duplikacji logiki. Techniczne strategy_id pozostały niezmienione.
4. **PR #130 — integracja zarządzania pozycją:** MERGED jako d79bf32cff03c124555c3813dc5040114f6d63de. PR CI #774 i post-merge #775 SUCCESS; pełny zestaw 764 testów przeszedł.
   - SignalManager nadal odpowiada za pobieranie świec, zapis, MAE/MFE, timeout/session exit, outcome, ledger, circuit breaker i reporting.
   - Dla każdej nowej zamkniętej świecy najpierw wykonywany jest dotychczasowy execution guard SL/TP (SL wygrywa remis; zachowane gap fills). Jeśli nie zamknął pozycji, manager wywołuje strategy.manage_position(position, snapshot, context).
   - StrategyRegistry.resolve_by_id() rozwiązuje strategię zapisaną na sygnale, a nie aktualne przypisanie instrumentu. Chroni to już otwarte pozycje przed zmianą mapowania w przyszłości.
   - Nowe sygnały zapisują strategy_id, strategy_number, parametry i metadane strategii; starsze sygnały bez ID używają bieżącego przypisania jako zgodności wstecznej.
   - Forced exits i księgowanie outcome pozostają w SignalManager. Nie przeniesiono I/O ani uczenia do klas strategii.

5. **PR #131 — replay i telemetry strategii nr 1:** MERGED jako 1d8e250162eecbcd1ce5100973a3bac9345609a4. PR CI #793 i post-merge #794 SUCCESS; pełny zestaw 767 testów przeszedł.
   - Score ma addytywny breakdown wkładów long/short; suma wkładów odtwarza raw score, bez zmiany logiki.
   - Dodano schema v1 i append-only JSONL: strategy_evaluation, position_bar, position_closed.
   - Rejestrowane są wejściowe snapshoty, kontekst, parametry, score diagnostics, rejection, strategia nr/ID, source revision, źródło danych i pochodzenie spreadu.
   - Replay V1 używa zapisanego FeatureWeights prediction oraz weryfikuje strategy ID/number, config hash i source revision.
   - Telemetry ma osobne pliki dla live i shadow; błędy zapisu nie mogą zmienić decyzji ani lifecycle.

6. **PR #132 — pełny replay lifecycle V1:** MERGED jako c733f91c7efc62db5186426ab6abbe0c3bd23fc5. PR CI #809 i post-merge #810 SUCCESS; 775 testów przeszło.
   - Dodano deterministyczny replay wieloświecowego lifecycle na OHLCV lub zapisanych zdarzeniach position_bar.
   - Zachowano priorytet SL nad TP, gap fills, strategię wyjścia i jawnie przekazany forced exit.
   - Dodano bars_held, MAE/MFE, close source/reason, exit price/time, R, fingerprint OHLCV i deterministyczny hash.
   - Wolumen jest przenoszony do aligned bars i telemetry; brak wolumenu pozostaje jawny i oznacza niekompletne dane.
   - Replay pozostaje symulacją lifecycle sygnału, nie odtworzeniem filli brokera; pełne koszty i źródła danych muszą być zweryfikowane osobno.

## Etap 5 — model kosztów strategii nr 4

- [x] Audyt potwierdził, że agent nie wykonuje zleceń i nie pobiera wykonywalnych BID/ASK brokera.
- [x] Dodano inwentarz `risk/cost_model_v1.json` dla wszystkich 21 instrumentów; nieznane wartości pozostają null, status każdego rynku to `blocked`.
- [x] Zdefiniowano jednostki round-trip i wymagane źródła spreadu, prowizji, slippage, finansowania oraz FX w `docs/COST_MODEL_V1.md`.
- [ ] Ustalić brokera/venue, dokładne produkty wykonywane i walutę rachunku.
- [ ] Zebrać specyfikacje kontraktów i taryfy, następnie dane BID/ASK oraz demo/paper fills dla walidacji poślizgu.
- [ ] Dopiero po ręcznym zatwierdzeniu per instrument zaimplementować adapter runtime i odblokować shadow-forward. Do tego czasu strategia nr 4 pozostaje fail-closed.

## Numeracja strategii

| Numer | Kanoniczny plik implementacji | Kod / techniczne ID | Status |
|---:|---|---|---|
| 1 | strategies/strategy_01_current.py | CurrentStrategy.strategy_number = 1; current_mtf_v1 | Aktywna dla wszystkich instrumentów |
| 1 | strategies/strategy_01_legacy_current.py | Adapter badawczy nr 1; current_available_inputs_proxy_v1 | Tylko badania |
| 2 | strategies/strategy_02_trend_pullback.py | TrendPullbackStrategy.strategy_number = 2; trend_pullback_v1 | Kandydat |
| 3 | strategies/strategy_03_mean_reversion_trend.py | MeanReversionTrendM15Strategy.strategy_number = 3; mean_reversion_trend_m15_v1 | Kandydat |
| 4 | strategies/strategy_04_mtf_confluence_v2.py | MTFConfluenceV2Strategy.strategy_number = 4; mtf_confluence_v2 | Kandydat, factory zarejestrowana, brak przypisań produkcyjnych |

Numery są trwałe i chronologiczne według pierwszego pojawienia się niezależnej logiki. Kolejna nowa niezależna strategia otrzyma nr 5; adaptery i interwały nie otrzymują nowych numerów. Nie zmieniać technicznych strategy_id, aby zachować kompatybilność historycznych ledgerów i raportów.

## Etap 2 — domknięcie wspólnego runtime

- [x] Wspólny StrategyEvaluation i evaluate(snapshot, context).
- [x] Agent nie wywołuje już CurrentStrategyRuntime.prepare_snapshot/build_context; snapshot budowany jest poza strategią.
- [x] Usunięto nieużywany CurrentStrategyRuntime oraz metody prepare_snapshot/build_context; przygotowanie snapshotu i StrategyContext pozostaje po stronie agenta.

## Etap 3 — SignalManager / pozycje

- [x] Wspólne manage_position(position, snapshot, context) jest wywoływane przez SignalManager.
- [x] Zachowana kolejność: najpierw SL/TP na OHLC, następnie strategia; forced exits po przetworzeniu świec.
- [x] MAE/MFE, bars_held, timeout/session exit, outcome, R, ledger, circuit breaker i reporting pozostają po stronie SignalManager.
- [x] Testy strategii, priorytetu SL, resolve_by_id i parytetu lifecycle.
- [ ] Wzbogacić snapshot zarządzania pozycji o wymagane wskaźniki dla strategii kandydackich, zanim jakakolwiek strategia nr 2/3 zostanie przypisana produkcyjnie. Obecne wszystkie instrumenty pozostają na nr 1.

## Etap 4 — replay i telemetry V1 (częściowo zakończony)

Zakres wdrożony w PR #131:
- [x] Dodano komponentowy breakdown score (long/short contribution) bez zmiany sumy, confidence, wag ani progów.
- [x] Dodano schema_version=1 i append-only JSONL dla zdarzeń strategy_evaluation, position_bar i position_closed.
- [x] Zapis wejściowego snapshotu, kontekstu, parametrów, diagnostics, rejection stage/reason, strategii nr/ID, source revision, data source, spread provenance i costs_verified.
- [x] Zapis per-bar OHLC, bracket evaluation, strategy decision, bars_held, MAE/MFE oraz zamknięcia i R.
- [x] Replay strategii nr 1 odtwarza zapisany FeatureWeights prediction, nie aktualny, potencjalnie zmieniony stan modelu.
- [x] Potwierdzono CI PR #131 i post-merge (#793 / #794; 767 testów).
- [x] Dodano replay pełnego lifecycle z sekwencją wielu świec, SL/TP, strategy exit, forced exit i testem deterministyczności.
- [x] Dodano SHA-256 fingerprint uporządkowanych OHLCV oraz walidację kompletności; historyczne braki wolumenu są oznaczane jako incomplete, nie exact.
- [ ] Zweryfikować rozmiar, retencję i koszt zapisu telemetry w długim okresie.

Specyfikacja: docs/STRATEGY_REPLAY_TELEMETRY_V1.md.

## Etap 5 — mtf_confluence_v2

- [x] Zatwierdzono chronologiczną numerację: nowa niezależna logika otrzymuje numer 4.
- [x] Opracowano szczegółową specyfikację w docs/STRATEGY_04_MTF_CONFLUENCE_V2_SPEC.md (regime → direction → setup → trigger → risk validation).
- [x] Zdefiniowano niezależne grupy confluence D1/H4 i H1; brak danych/UNKNOWN nie jest potwierdzeniem.
- [x] Zdefiniowano fail-closed kosztów: spread, commission, slippage, financing i FX conversion muszą być kompletne i zweryfikowane.
- [x] AI/news/makro są wyłącznie pomocnicze, confidence jest ranking score, nie prawdopodobieństwem.
- [x] Zaimplementowano strategies/strategy_04_mtf_confluence_v2.py z numerem 4 i stable ID mtf_confluence_v2.
- [x] Dodano testy regime/direction/setup/trigger/risk, oba kierunki, kosztowe granice, determinism, ranking score i timeout 48 barów.
- [x] Zarejestrowano factory strategii 4 wyłącznie do resolve_by_id; STRATEGY_ASSIGNMENTS nadal zawiera wyłącznie current_mtf_v1.
- [x] Snapshot agenta dostarcza zamknięte, kompaktowe D1/H4/H1/M15 inputs.
- [x] Brak któregokolwiek kosztu/proweniencji lub costs_verified=True odrzuca wejście; aktualna konfiguracja rynków nie dostarcza pełnego modelu, więc strategia 4 obecnie fail-closed.
- [ ] Uzupełnić zweryfikowane źródła kosztów (spread, commission, slippage, financing, FX) per instrument.
- [ ] Uruchomić izolowany shadow-forward dopiero po dostarczeniu kosztów; nie wpływa na produkcyjne sygnały.
- [ ] Strategia nr 1 pozostaje benchmarkiem i produkcyjną strategią wszystkich instrumentów.

## Etap 6 — walidacja V2

- [ ] Chronologiczny walk-forward bez look-ahead i z niepokrywającymi się foldami.
- [ ] Testy odporności, ablation, sensitivity, Monte Carlo i pełne koszty.
- [ ] Shadow forward-only bez wpływu na produkcyjne sygnały.
- [ ] Promocja wyłącznie po osobnej, jawnej decyzji per instrument.

## Niezmienniki

- Wszystkie instrumenty pozostają przypisane do current_mtf_v1 (strategia nr 1).
- Numery katalogowe są trwałe i zapisane w nazwach plików oraz jako strategy_number w kodzie.
- Techniczne strategy_id pozostają zgodne wstecznie.
- Nie zmieniać harmonogramu/workflow ani sekretów.
- Repozytorium Trading-agent.V2 pozostaje nietknięte.
- Nie zmieniać logiki scoringu, progów, wejść, SL/TP, sizingu ani przypisań strategii nr 1.
- Telemetry i replay są obserwowalnością/research; nie mogą wpływać na decyzję ani zatrzymać generowania sygnału.
- Nie utożsamiać zielonego CI z dowodem przewagi strategii.
