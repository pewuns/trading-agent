# Status refaktoryzacji — Trading Agent

**Stan na:** 2026-12-16  
**Repozytorium:** pewuns/trading-agent  
**Main:** 52ae077b78ac564949c0fb1a0b467d19c59967e4  
**Ostatni zamknięty etap:** PR #128 — wspólny kontrakt oceny strategii, MERGED.  
**Aktualny branch:** refactor/chronological-strategy-numbering  
**Cel bieżącego PR:** utrwalenie numeracji chronologicznej w nazwach plików i kodzie.

## Zakończone

1. PR #127 — ekstrakcja reguł strategii nr 1: MERGED do main. Reguły S/R i pullback są w module strategii nr 1; usunięto top-level strategy_rules.py.
2. PR #128 — wspólny runtime strategii: MERGED do main jako 52ae077b78ac564949c0fb1a0b467d19c59967e4. Run PR #128 / Actions #768 zakończył się SUCCESS: instalacja zależności i pełny zestaw testów jednostkowych przeszły.
   - Dodano StrategyEvaluation i wspólne Strategy.evaluate(snapshot, context).
   - Agent buduje neutralny MarketSnapshot przez strategies.snapshot.build_market_snapshot i korzysta z StrategyRegistry.resolve(...) oraz wspólnego evaluate().
   - Strategie badawcze otrzymały adapter evaluate().
   - Nie zmieniono wag, progów, reguł wejścia, SL/TP, sizingu, przypisań instrumentów ani workflow.
3. Numeracja chronologiczna — w trakcie PR: katalog już definiuje kolejność 1–3. Implementacje są przenoszone do plików strategy_01_..., strategy_02_..., strategy_03_...; klasy i adaptery otrzymują strategy_number. Stare ścieżki pozostają cienkimi shimami importowymi, bez duplikowania logiki. Techniczne strategy_id pozostają niezmienione.

## Numeracja strategii

| Numer | Implementacja | Kod / techniczne ID | Status |
|---:|---|---|---|
| 1 | strategies/strategy_01_current.py | CurrentStrategy.strategy_number = 1; current_mtf_v1 | Aktywna dla wszystkich instrumentów |
| 1 | strategies/strategy_01_legacy_current.py | Adapter badawczy nr 1; current_available_inputs_proxy_v1 | Tylko badania |
| 2 | strategies/strategy_02_trend_pullback.py | TrendPullbackStrategy.strategy_number = 2; trend_pullback_v1 | Kandydat |
| 3 | strategies/strategy_03_mean_reversion_trend.py | MeanReversionTrendM15Strategy.strategy_number = 3; mean_reversion_trend_m15_v1 | Kandydat |

## Co pozostało

### Etap 2 — dokończenie kontraktu runtime
- [ ] Usunąć nieużywany już CurrentStrategyRuntime i stare metody przygotowania snapshotu/kontekstu z klasy CurrentStrategy, po potwierdzeniu, że nie są wymagane przez testy ani inne konsumenty.
- [ ] Zweryfikować pełny CI po PR z numeracją.

### Etap 3 — integracja zarządzania pozycją z SignalManager
- [ ] Prześledzić pełny lifecycle: świeca, SL/TP, forced exits, MAE/MFE, timeout, outcome, ledger i aktualizacje modeli.
- [ ] Wpiąć wspólne manage_position(position, snapshot, context) bez przenoszenia I/O i side-effectów do strategii.
- [ ] Zachować kolejność rozstrzygania świec i uniknąć podwójnego księgowania outcome/model updates.
- [ ] Dodać testy parytetu lifecycle dla strategii nr 1.

### Etap 4 — replay i telemetria V1
- [ ] Zapisywać wejściowy snapshot, cechy, wkłady każdego składnika score, threshold, numer i ID strategii, wersję schematu, źródło kosztów, odrzucenie, wykonanie i outcome.
- [ ] Zapewnić deterministyczny replay live V1; jawnie oznaczać niepełne dane historyczne i proxy.

### Etap 5 — mtf_confluence_v2
- [ ] Przygotować specyfikację i niezależną implementację strategii nr 4 dopiero po potwierdzeniu jej odrębności.
- [ ] Zachować strategię nr 1 jako benchmark i aktywną strategię produkcyjną.
- [ ] Brak spread/cost input ma blokować wejście; confidence nie jest prawdopodobieństwem bez kalibracji.
- [ ] AI/news/makro pozostają początkowo sygnałami pomocniczymi, a nie skorelowanymi głosami score.

### Etap 6 — walidacja V2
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
- Nie zmieniać zachowania strategii nr 1 w ramach refaktoryzacji.
- Nie utożsamiać zielonego CI z dowodem przewagi strategii.
