# Status refaktoryzacji — Trading Agent

**Stan na:** 2026-12-16  
**Repozytorium:** pewuns/trading-agent  
**Branch roboczy:** `refactor/current-strategy-rules`  
**PR:** #127 — Refactor: move current strategy entry rules into strategy module  
**Status PR:** otwarty, nie scalony.  
**Ostatni potwierdzony CI przed dodaniem tych dokumentów:** run #765, SUCCESS, commit `df3a5057f49074c77fa8fefff8cace77ff3562c6`.

Ten plik jest punktem wznowienia prac. Opisuje stan rzeczywisty, a nie deklarację ukończenia całej refaktoryzacji.

## 1. Co zostało zrobione

### Granice strategii

- Wprowadzono wspólny kontrakt w `strategies/interface.py`: MarketSnapshot, StrategyContext, StrategySignal, PositionPlan, PositionState, ExitDecision i Strategy.
- Dodano `StrategyRegistry` w `strategies/registry.py`, z jawnym przypisaniem instrument → strategy_id i osobną instancją strategii dla instrumentu.
- Wydzielono logikę aktualnej strategii nr 1 do `strategies/current.py` jako `CurrentStrategy` z ID `current_mtf_v1`.
- Dodano kandydata `trend_pullback_v1` w `strategies/trend_pullback.py`. Nie jest przypisany do produkcyjnych instrumentów.
- Wszystkie instrumenty nadal mają jawne przypisanie do `current_mtf_v1`.

### Aktualny zakres PR #127

- Przeniesiono `classify_support_resistance_reaction` i `validate_pullback_entry` do `strategies/current.py`.
- Zaktualizowano importy w `agent.py`, testach, `backtest.py` i `walk_forward_experiment.py`.
- Usunięto przestarzały top-level `strategy_rules.py`, aby nie utrzymywać drugiej kopii reguł.
- Dodano osobny protokół `CurrentStrategyRuntime` dla metod specyficznych dla bieżącego runtime MTF: `prepare_snapshot`, `build_context`, `evaluate`.
- `agent.py` jawnie korzysta z tego rozszerzonego kontraktu, nie dodając metod MTF do przenośnego protokołu Strategy.
- Test sprawdza, że CurrentStrategy spełnia runtime MTF, a TrendPullbackStrategy nie jest do niego sztucznie zmuszana.

### Walidacja

- Poprzedni run po przeniesieniu reguł i naprawie importów: #762 SUCCESS.
- Najnowszy potwierdzony run dla kontraktu CurrentStrategyRuntime: #765 SUCCESS dla SHA `df3a5057f49074c77fa8fefff8cace77ff3562c6`.
- Test kontraktu używa poprawnie inicjalizowanego `self.strategy` z setUp.
- PR #127 pozostaje otwarty. Nie został scalony.

## 2. Co nie jest jeszcze ukończone

### A. Domknięcie PR #127

- [ ] Przejrzeć finalny diff i opis PR.
- [ ] Po akceptacji scalić PR do main.
- [ ] Po merge sprawdzić post-merge CI i potwierdzić, że main zawiera wyłącznie jedną implementację reguł.
- [ ] Nie scalać automatycznie bez decyzji właściciela repozytorium.

### B. Uogólnienie runtime strategii — główny blocker

Obecny agent nadal wymaga MTF-specific API. Registry zwraca wspólny `Strategy`, natomiast agent wykonuje cast do `CurrentStrategyRuntime` i bezpośrednio wywołuje `prepare_snapshot/build_context/evaluate`.

- [ ] Ustalić docelowy typ: `CurrentStrategyRuntime` powinien jawnie rozszerzać wspólny Strategy albo zostać nazwany adapterem/runtime capability w sposób jednoznaczny.
- [ ] Usunąć poleganie wyłącznie na statycznym `cast`; dodać walidację capability/adaptera przy rejestracji lub resolve.
- [ ] Rozdzielić budowanie snapshotu MTF od wykonania strategii.
- [ ] Agent powinien wywoływać wspólne `generate_signal(snapshot, context)` oraz `manage_position(position, snapshot, context)`, a nie znać wewnętrzne metody konkretnej strategii.
- [ ] Zdefiniować wspólny builder snapshotu i konfigurację kontekstu dla strategii o różnych wymaganiach.
- [ ] Dodać testy kontraktowe dla strategii aktywnej i kandydatów, w tym negatywne testy niekompatybilnego adaptera.

Nie należy dopisywać metod MTF do ogólnego Strategy. Kandydat nie powinien implementować metod, których nie potrzebuje.

### C. Lifecycle pozycji

- [ ] Przenieść wywołanie decyzji o zarządzaniu pozycją na wspólny kontrakt strategii.
- [ ] Zachować istniejące zachowanie SignalManager: rozstrzyganie świec, SL/TP, forced exits, MAE/MFE, timeout, outcome i aktualizacje ledgerów.
- [ ] Zapobiec podwójnemu naliczaniu outcome lub podwójnemu aktualizowaniu modeli.
- [ ] Utrzymać integracje danych, powiadomień i persistence poza czystą logiką strategii.

### D. Porządek w testach i backtestach

- [ ] Utrzymać testy parytetu V1: score long/short, confidence, kierunek, odrzucenie przez próg, entry gate, SL/TP i finalny payload.
- [ ] Rozdzielić backtest dokładnie odtwarzający live V1 od uproszczonych proxy badawczych.
- [ ] Zweryfikować/deprecjonować starszą punktację w `backtest_mtf.py`, która nie jest zgodna z aktualnym scorerem produkcyjnym.
- [ ] Dodać testy no-look-ahead dla snapshotów i świec wejściowych.
- [ ] Każdy etap kończyć pełnym CI i kontrolą diffu; bez zmiany strategii produkcyjnej przy refaktorze.

### E. Nowa strategia V2 — osobny tor, nie część refaktoru V1

- [ ] Po audycie V1 przygotować specyfikację `mtf_confluence_v2` (nazwa robocza).
- [ ] Zachować `current_mtf_v1` jako benchmark i aktywną strategię.
- [ ] V2 rozwijać w oddzielnym module, z własnymi testami i wersją parametrów.
- [ ] Najpierw uruchomić V2 w backteście i shadow; nie przypisywać jej do instrumentów produkcyjnych bez formalnej walidacji i jawnej decyzji.
- [ ] Promocja wyłącznie per instrument, na podstawie forward-only danych i kompletnych kosztów.

## 3. Rzeczy już wydzielone poza agent.py

W repozytorium istnieją już m.in. moduły:
- data i routing źródeł danych;
- indicators i scoring;
- strategies i registry;
- signals, portfolio i risk-related helpers;
- learning, adaptive threshold, feature weights i near-miss;
- notifications, reporting i AI integrations.

Nie oznacza to, że agent.py jest już cienkim entrypointem. Nadal koordynuje kolejność analizy, integracje, runtime strategii, sizing, logging i lifecycle. Refaktoryzacja ma usuwać zależności warstwa po warstwie, bez przenoszenia I/O do klas strategii.

## 4. Niezmienniki projektu podczas dalszych prac

- Wszystkie instrumenty pozostają przypisane do `current_mtf_v1`.
- Nie zmieniać logiki, wag, progów, SL/TP, sizingu ani kolejności filtrów V1 w ramach czystej refaktoryzacji.
- Nie zmieniać harmonogramu GitHub Actions ani sekretów.
- Repozytorium `Trading-agent.V2` pozostaje nietknięte do osobnej decyzji.
- Nie dodawać sekretów ani danych wrażliwych do Git.
- Nie promować strategii automatycznie. StrategyRegistry jest rejestrem przypisań, nie selektorem jakości.
- Każda zmiana zachowania wymaga osobnego testu i osobnej decyzji; refaktoryzacja musi zachować parytet.
- Nie utożsamiać sukcesu workflow z potwierdzeniem przewagi strategii.

## 5. Kolejność wznowienia prac

1. Dokończyć PR #127 i zweryfikować merge.
2. Uogólnić runtime i adapter strategii, zachowując oddzielny MTF snapshot builder.
3. Podłączyć wspólny kontrakt do lifecycle pozycji i zabezpieczyć parytet.
4. Zbudować dokładniejszy replay V1 oraz telemetrię wkładu składników (szczegóły w `docs/CURRENT_STRATEGY_V1_AUDIT.md`).
5. Na podstawie audytu przygotować specyfikację i niezależną implementację V2.
6. Backtest → walk-forward → robustness/cost completeness → shadow forward-only → jawna promocja per instrument.

## 6. Dokumenty powiązane

- `docs/STRATEGY_ENGINE_AUDIT.md` — szersza historia wydzielania silnika strategii i dotychczasowe etapy.
- `docs/STRATEGY_CATALOG.md` — numery katalogowe i status strategii.
- `docs/CURRENT_STRATEGY_V1_AUDIT.md` — wyniki niniejszego audytu V1.
- `BACKLOG_LATER.md` — zadania odłożone i badawcze.
