# Backlog — do sprawdzenia później

Lista kontrolna rzeczy celowo odłożonych na późniejszy etap. Nie traktować poniższych punktów jako potwierdzonych błędów; część wymaga danych brokera lub osobnego eksperymentu. Aktualizować status i dopisywać wynik weryfikacji.

## Dane, egzekucja i koszty
- [ ] Zebrać rzeczywiste fill'e XTB: referencyjny executable BID/ASK w chwili zlecenia, fill price, side, instrument, timestamp i order ID; skalibrować poślizg per instrument i porę dnia.
- [ ] Porównać spread Dukascopy z rzeczywistymi spreadami XTB na tych samych timestampach; obecne BID/ASK Dukascopy jest wyłącznie proxy.
- [ ] Uzupełnić specyfikacje kontraktów XTB, wielkości tick/pip, wartość punktu, minimalny wolumen, krok wolumenu i walutę rozliczeniową.
- [ ] Dodać przewalutowanie PnL i kosztów do waluty rachunku oraz testy poprawności FX conversion.
- [ ] Zweryfikować harmonogram finansowania/rollover per instrument, dni potrójnego swapu, święta i wyjątki brokera.
- [ ] Zweryfikować godziny sesji, EOD i weekend close per instrument zamiast używać ogólnych godzin symulatora.
- [ ] Ocenić wpływ brakujących świec, płaskich świec i luk sesyjnych na ATR, sygnały, SL/TP oraz wyniki.
- [ ] Zmierzyć wpływ opóźnienia feedu, rozjazdu timestampów i dostępności BID/ASK na wykonanie.

## Stage 6 — Shadow Mode i symulacyjny Risk Layer
- [x] Shadow uruchamiany wyłącznie na danych po zamrożonym timestampie raportu Stage 5; historia wcześniejsza służy wyłącznie do rozgrzania wskaźników.
- [x] Koszty wyłączone w selekcji i Shadow do czasu znalezienia wiarygodnego dostawcy: midpoint BID/ASK, brak spreadu, prowizji, poślizgu i finansowania; wyniki brutto oznaczone `costs_complete=false`.
- [x] Niezależny risk overlay w symulacji: 1% equity ryzyka na transakcję, -3% dzienny kill switch, max 2 pozycje jednocześnie, max 2% otwartego ryzyka, max 3 wejścia dziennie.
- [ ] Rozszerzyć Risk Layer o wspólne limity ekspozycji i korelacji między instrumentami; obecny limit jest agregowany per instrument.
- [ ] Rozszerzyć dzienny kill switch o niezrealizowany PnL (mark-to-market) i testy luk cenowych; obecna blokada bazuje na zrealizowanym PnL.
- [ ] Zdefiniować i przetestować wymuszone zamknięcie otwartych pozycji po aktywacji dziennego kill switch; obecna wersja blokuje tylko nowe wejścia.
- [ ] Dodać okresową walidację Shadow na kolejnych nowych świecach i raporty driftu.

## Kolejny etap — AI signal analysis and selection comparison
- [x] AI jako niezależny obserwator pre-outcome: `ai_observer.py`, Mistral JSON adapter, decyzje SELECT/REJECT/ABSTAIN, score/confidence/reasoning/risk flags; bez dostępu do interfejsu zleceń i bez modyfikacji strategii.
- [x] Mechanizm porównania decyzji AI i deterministycznych na identycznym batchu `signal_id`; raportuje zgodność, liczbę selekcji i przypadki rozbieżne.
- [x] Ocena przed wynikiem: snapshot oczyszczany z pól post-outcome; wejście ma SHA-256, prompt i model są wersjonowane. Dołączono fixture pre-outcome.
- [x] Append-only JSONL audit log z łańcuchem SHA-256; wykrycie naruszenia blokuje dalsze dopisywanie.
- [ ] Uruchomić forward-only porównanie na rzeczywistych nowych sygnałach po uzyskaniu stabilnej kwalifikacji Stage 5. Run 41 nie spełnia warunku; nie obniżać progów i nie fabrykować kwalifikacji.
- [ ] Ocenić AI na wystarczającej próbie forward-only; dopiero później rozważyć post-hoc join z wynikami (oddzielny proces).

## Silnik i walidacja strategii
- [ ] Pozyskać nowy, późniejszy okres danych i zapieczętować go dopiero po zamrożeniu strategii, progów, kosztów i paczki kandydatów; mechanizm vault/evaluator jest gotowy, ale brak jeszcze świeżego zbioru.
- [ ] Wykonać analizę wrażliwości na poślizg (per side), spread, finansowanie, opóźnienie wejścia i gorsze wykonanie stopów.
- [ ] Sprawdzić stabilność wyników przy różnych długościach OOS, liczbie foldów i horyzontach; raportować rozrzut foldów, nie tylko agregat.
- [ ] Dodać testy intrabar SL/TP dla świec 1H, luk, częściowego wykonania i konfliktu z zamknięciem sesji.
- [ ] Zweryfikować sizing na rzeczywistych kontraktach i limity ekspozycji portfela, korelacji oraz łącznego ryzyka.
- [ ] Sprawdzić kalibrację confidence, progu i jakości prawdopodobieństw; confidence nie musi oznaczać prawdopodobieństwa sukcesu.
- [ ] Zbadać, czy limity dzienne są liczone spójnie dla wszystkich instrumentów i stref czasowych.
- [ ] Porównać wynik po kosztach z benchmarkiem buy-and-hold / prostymi strategiami referencyjnymi.

## Strategie i selekcja
- [ ] Nie włączać filtra pullback globalnie: w dotychczasowym portfolio walk-forward poprawił DAX, lecz pogorszył EUR/USD, GOLD, BTC i ETH; S&P500 był blisko break-even.
- [ ] Zweryfikować DAX pullback na większej próbie i nietkniętym holdoucie; obecny dodatni wynik bazuje na 44 transakcjach w 4 foldach.
- [ ] Ocenić ryzyko przeuczenia Strategy Selector, w tym minimalną liczbę transakcji, niepewność expectancy i karę za drawdown.
- [ ] Dodać stan NO_STRATEGY jako prawidłowy wybór oraz mechanizm abstencji przy małej próbie, słabej jakości lub zmianie reżimu.
- [ ] Ustalić reguły aktualizacji wyboru strategii bez przecieku informacji z przyszłości i bez częstego przełączania.
- [ ] Porównać wybór per instrument z jednym globalnym wyborem oraz z prostym stałym baseline.

## Shadow mode i operacje
- [ ] Uzgodnić minimalny okres Shadow Mode oraz kryteria zakończenia (czas, liczba sygnałów, pełne sesje i reżimy).
- [ ] Zweryfikować identyczność wejściowych danych dla strategii live i shadow oraz zapisywać timestamp/wersję danych.
- [ ] Zapewnić, że Shadow Mode nie może wysłać zlecenia ani zmienić rzeczywistej pozycji; testować blokadę na poziomie interfejsu wykonawczego.
- [ ] Uzgodnić wersjonowanie strategii, parametrów, selektora i danych, by wyniki shadow były odtwarzalne.
- [ ] Dodać monitoring rozbieżności: sygnał, entry/SL/TP, sizing, powód odrzucenia i symulowane koszty.
- [ ] Ustalić retencję, rotację i bezpieczny zapis ledgerów shadow oraz odzyskiwanie stanu po restarcie.
- [ ] Dodać alerty o braku danych, nieaktualnych danych, błędach symulacji i rozjeździe między aktywną a wybraną strategią.

## Uczenie i AI
- [ ] Zweryfikować realny wpływ FeatureWeights i AdaptiveThreshold na wyniki OOS; oddzielić uczenie od selekcji strategii.
- [ ] Zmierzyć Mistral primary / Groq fallback na rzeczywistych cyklach, w tym opóźnienia, 429, puste odpowiedzi i tokeny.
- [ ] Sprawdzić, czy analiza AI/news/makro jest dostępna w chwili decyzji i czy dane mają poprawne `available_at`.
- [ ] Zbadać jakość predykcji Vision AI na zamkniętych, nieprzeciekających próbkach.

## Bezpieczeństwo i niezawodność
- [ ] Rozważyć rozdzielenie kluczy szyfrowania i HMAC przez KDF zamiast używania jednego sekretu do obu celów.
- [ ] Ocenić migrację/retencję wrażliwych danych ze starej historii Git; obecna ochrona zabezpiecza przyszłe zapisy, nie przepisuje historii.
- [ ] Przetestować odzyskiwanie zaszyfrowanego runtime state po wygaśnięciu/utracie cache i rotacji sekretu.
- [ ] Przetestować zachowanie po częściowym błędzie zapisu sygnału, archiwum, learning ledger i shadow ledger.

---

## Rejestr weryfikacji

| Data | Punkt | Wynik / decyzja | Commit / raport |
|---|---|---|---|
| 2026-12-06 | Portfolio walk-forward baseline vs pullback | DAX dodatni dla pullback, pozostałe instrumenty bez potwierdzonej przewagi; brak aktywacji produkcyjnej. Koszty niekompletne (brak empirycznego poślizgu). | `walk_forward_reports/portfolio_20261206/RESULTS.md` |
| 2026-12-06 | Multi-Strategy Backtester | Wdrożono wspólny runner, punktowe snapshoty 1h/4h/1d, per-strategy exits i frozen OOS walk-forward. Uruchomiono sześć rynków: pullback dodatni na EUR/USD/DAX/GOLD, ujemny lub bliski zera na pozostałych; małe próby i niekompletne koszty nie potwierdzają przewagi. Brak wspólnej alokacji kapitału między rynkami. | `walk_forward_reports/multi_strategy_20261206/RESULTS.md`; `multi_strategy_backtest.py` |

## Etap 5 — status wdrożenia (2026-12-06)
- [x] Per-instrument selector z `NO_STRATEGY`, minimum próbki/foldów, dodatnim dolnym limitem expectancy, stabilnością foldów, limitem DD i bramką kompletnych kosztów.
- [x] Sekwencyjny walk-forward: wybór w foldzie N bazuje wyłącznie na wcześniejszych, niepokrywających się foldach OOS; `step < test_size` jest odrzucane.
- [x] Konserwatywne `NO_STRATEGY` przy niekompletnym spread/slippage; brak wymuszania wyboru strategii.
- [x] Pobrać M15 BID/ASK z Dukascopy dla 6 instrumentów (2024-01-01–2026-12-03): 480,477 barów; provider volume obecny w 100% barów, ale nie jest to wolumen transakcyjny XTB.
- [x] Wygenerować 3-strategy walk-forward na 6 instrumentach: 111 niepokrywających się foldów OOS; selector zwrócił `NO_STRATEGY` we wszystkich 111 foldach.
- [x] Zachować pełny raport i dane manifestu w `walk_forward_reports/m15_selector_20261206/`; nie obniżać wymogu wolumenu bez osobnego eksperymentu.
- [ ] Wykonać niezależny, późniejszy holdout po zamrożeniu selektora i wszystkich progów.

## Nowy kandydat M15 — status
- [x] Dodać `mean_reversion_trend_m15_v1` z logiką setup + next-bar confirmation i sesjami Europe/Warsaw.
- [x] Dodać partial TP1 50%, BE po TP1, TP2, proporcjonalne koszty i konserwatywne rozstrzygnięcie SL/TP1.
- [x] Dodać M15 snapshot builder i zachowanie rzeczywistego wolumenu z feedu, jeśli istnieje.
- [x] Potwierdzić obecność provider volume we wszystkich sześciu plikach M15 (100% coverage); pozostaje zastrzeżenie, że nie jest to wolumen XTB ani rzeczywisty wolumen giełdowy.
- [x] Pobrać 15m BID/ASK i wykonać porównanie walk-forward; wynik: mean-reversion dodatni wyłącznie na S&P500 (+0.192R, PF 1.577), ale tylko 9 transakcji; EUR/USD -0.395R (3), DAX -0.044R (3), GOLD 0 (0), BTC -1.000R (2), ETH -0.399R (2). Za mała próbka, brak aktywacji.
- [x] Sprawdzić pozostałe strategie na M15: current proxy i trend pullback miały ujemną expectancy na wszystkich sześciu rynkach. Uwaga: ich parametry były pierwotnie konfigurowane dla 1H i nie zostały przeskalowane, więc to test przenośności, nie benchmark 1H.
- [ ] Powtórzyć test po pozyskaniu rzeczywistych kosztów XTB (spread/slippage) i na późniejszym, nietkniętym holdoucie.

| 2026-12-06 | M15 selector + mean reversion candidate | 480,477 M15 BID/ASK bars / 6 markets; 111 OOS folds. Selector `NO_STRATEGY` in all folds. Mean-reversion candidate S&P500 +0.192R / PF1.577, but only 9 trades; not statistically sufficient. Current proxy and trend pullback negative on all six. Costs incomplete; no production activation. | `walk_forward_reports/m15_selector_20261206/RESULTS.md`; `mean_reversion_trend_m15_v1` |


## Etap 1 — Research Registry (2026-12-06)
- [x] Append-only Experiment Log per instrument: agregaty strategii i wszystkie foldy z runnerów 1H/M15; statusy obejmują również rejected/failed/cancelled.
- [x] Deduplikacja `experiment_id`, walidacja timezone-aware timestamp i SHA-256 fingerprintu danych.
- [x] Immutable Strategy Archive per instrument, z parametrami, config hash, wersją, source experiment i source revision.
- [x] Blokada zapisu wyników `sealed_holdout` do rejestru widocznego dla agentów.
- [x] Runtime ledgers objęte zaszyfrowanym Actions cache; katalogi ignorowane przez Git.
- [ ] Podłączyć rejestr do generowania hipotez, iteracji Reject/Revise oraz ręcznych eksperymentów; obecny etap rejestruje automatyczne runy WFO 1H/M15.
- [x] Zbudować osobny sealed holdout vault/evaluator z kontrolą dostępu i jednorazową oceną zamrożonej paczki; implementacja w etapie 2.

| 2026-12-06 | Research Registry stage 1 | Dodano Experiment Log i per-instrument Strategy Archive; oba runner'y WFO zapisują aggregate + każdy fold, wraz z SHA-256 dataset fingerprint i source revision. Holdout results rejected by agent-visible log. | `experiment_log.py`, `strategy_archive.py`, `research_tracking.py` |


## Etap 2 — Sealed hold-out (2026-12-06)
- [x] Szyfrowanie AES-256-CBC + HMAC-SHA256 z osobnymi kluczami pochodnymi PBKDF2 (600k iteracji); weryfikacja MAC przed decrypt.
- [x] Odszyfrowanie do pamięci, zaszyfrowany wynik, agent-visible receipt bez metryk.
- [x] Jednorazowe wykorzystanie dataset fingerprintu; zamrożona paczka do 50 kandydatów; blokada ponownej ewaluacji.
- [x] Niezależny `SEALED_HOLDOUT_KEY`, brak sekretu w scheduled agent workflow i brak vault w runtime cache.
- [ ] Dostarczyć świeże dane z okresu po zamrożeniu modelu/strategii. Dane Dukascopy do 2026-12-03 były już badane i nie nadają się na sealed hold-out.
- [ ] Dodać dedykowany, ręcznie zatwierdzany workflow evaluator po przygotowaniu nowego holdout i ochrony środowiska GitHub.


## Stage 5 — refreshed six-market validation (2026-12-07, run #41)
- [x] GitHub Actions workflow `Stage 5 research validation` completed successfully (run ID `47823887330`; artifact `stage5-regime-selector-reports`, ID `16079058171`). Python CI also passed: 377 tests.
- [x] Refreshed five-year Dukascopy BID/ASK history (2021-12-07–2026-12-06): H1 and M15 for EUR/USD, S&P500, DAX, GOLD, BITCOIN and ETHEREUM. UTC timestamp monotonicity, prefix-truncation look-ahead checks and Warsaw DST checks passed for all six markets/timeframes.
- [x] Confirmed `cost_mode=disabled`, `costs_applied=false`, `costs_complete=false` throughout. Results are gross midpoint research diagnostics only, not net profitability or broker-executable performance.
- H1 current-available-input proxy: EUR/USD -0.078R / PF 0.859; S&P500 +0.001R / PF 1.002; DAX +0.081R / PF 1.169 (7/9 positive folds); GOLD +0.056R / PF 1.113; BITCOIN +0.023R / PF 1.037; ETHEREUM +0.009R / PF 1.015. Trend Pullback was negative on five markets and only marginally positive on GOLD (+0.016R / PF 1.032). All candidate rows were marked REVISE; none is deployment-approved.
- H1 regime selector produced only two research-only selections, both DAX/TREND, and one BITCOIN/HIGH_VOLATILITY selection. All other folds were NO_STRATEGY. No market/strategy qualifies for production.
- M15 selector: NO_STRATEGY in 33/33 EUR/USD, 30/30 S&P500, 30/30 DAX, 31/31 GOLD, 46/50 BITCOIN and 49/50 ETHEREUM folds. BTC selected-OOS aggregate was only 37 trades across 4 folds (+0.051R, PF 1.082; 1 positive fold); ETH was 19 trades in 1 fold (-0.157R, PF 0.787). Neither is sufficient for promotion.
- [x] Audited H1 summary drawdown fields: `max_drawdown_r` equals the worst independently reset `max_fold_drawdown_r` for every candidate summary in this run.
- [ ] AI observer / AI-vs-deterministic selection experiment remains gated: there is no stable frozen Stage-5 regime selection with adequate fold coverage to generate a valid selected-strategy shadow signal set. Do not weaken the selector or synthesize eligibility. Build/test the observer against immutable pre-outcome signal fixtures first; run the live-data comparison only after eligible forward-only signals exist.
- Source: GitHub Actions run `47823887330`, artifact `16079058171`; report archive retained as Actions artifact.

## Robustness Suite follow-up
- Wire per-candidate IS/OOS trade streams from the WFO runner into `evaluate_strategy_robustness` and persist WFE/plateau/Monte Carlo diagnostics in every strategy report.
- Calibrate ATR-slippage coefficients from real fills when available; current model is a stress assumption, not observed execution quality.
- Ensure each WFO runner explicitly reports its label-horizon purge and post-validation embargo separately; do not infer one from the other.

## Post-backtest critic integration follow-up
- `post_backtest_critic.py` now provides a deterministic, results-only critic and a three-attempt Reject/Revise controller with per-instrument Experiment Log records.
- Wire the controller into the future Research Swarm/Strategy Builder orchestration once that agent workflow exists; no live builder loop currently exists in the repository to connect automatically.
- Before productionizing the thresholds, calibrate them against the fully integrated WFE/Plateau/Monte Carlo reports; current critic consumes supplied metrics and does not run Robustness Suite itself.

## Robustness Suite integration status (2026-12-06)
- Integrated WFE per fold using expanding in-sample training expectancy versus OOS expectancy; no parameter fitting occurs in the IS run.
- Integrated one-factor +/-10% parameter plateau checks on validation windows only; OOS strategy objects remain frozen.
- Integrated 1,000-iteration OOS Monte Carlo with per-trade ATR/entry-price slippage stress; assumptions are recorded and are not broker-calibrated.
- Added ATR and initial risk distance to closed-trade records for the stress-cost calculation.
- Both 1H and M15 runners now report WFE, Plateau, Monte Carlo and results-only Critic metrics; data checks include UTC monotonicity, prefix-truncation look-ahead tests and Warsaw DST windows.
- Critic PASS is blocked while spread/slippage cost inputs remain incomplete.
- Still required: rerun and publish fresh 1H/M15 six-market reports against raw historical quote files. Those raw `data/dukascopy*` directories were not present in the ProductOS checkout at integration time, so no new empirical market results are claimed.

## Fresh six-market robustness runs (2026-12-06)
- Downloaded new 1H and M15 Dukascopy BID/ASK snapshots for 2024-01-01 through 2026-12-06. Raw data stays gitignored; manifests and reports are tracked.
- 1H: 121,366 bars, 33 folds, expanding train 4,000 / validation 250 / OOS 1,000 / step 3,000 / embargo 24.
- M15: 481,350 bars, 111 folds, train 20,000 / validation 3,000 / OOS 3,000 / step 3,000 / embargo 96. Provider volume coverage 100%, but it is not XTB traded volume.
- No candidate is validated. The current proxy and trend pullback are mostly negative; the M15 mean-reversion candidate has only 0–9 trades per market. S&P500 mean reversion is +0.192R on 9 trades but median WFE -2.787 and only 40% of eligible folds have WFE >50%.
- Sequential M15 selector returned NO_STRATEGY in all 111 folds due conservative complete-cost requirement; do not force a champion while actual broker spread and slippage remain unknown.
- Corrected WFE aggregation: median WFE + eligible-fold count + fraction of eligible folds with WFE >50%. Critic uses this pass fraction, not mean ratio, to avoid tiny IS denominators inflating the result.
- Data are not an untouched sealed hold-out; all downloaded dates are part of the research history and must not be used to claim hold-out validation.

## Post-backtest orchestration follow-ups
- [x] Add pluggable bounded Builder → Backtest → results-only Critic loop, immutable candidate versions, per-attempt Experiment Log, three-attempt cap, and execution-cost completeness gate.
- [ ] Implement a real hypothesis-generation/revision agent behind `CandidateBuilder`; it must receive only development-data feedback and must never access sealed holdout.
- [ ] Add a separately approved one-shot workflow that evaluates frozen PASS candidates against a genuinely untouched sealed holdout; keep results outside the agent-visible Experiment Log/cache.
- [ ] Add explicit human review before any paper-mode promotion; PASS from the development loop is not deployment approval.


## Stage 6 — Strategy Shadow Mode
- [x] Isolated shadow runner using only a frozen, hash-verified Stage-5 selector manifest.
- [x] Forward-only activation: no shadow trades are replayed on bars at or before the Stage-5 report cutoff.
- [x] Regime-gated signals, independent hypothetical strategy books, BID/ASK simulation, open-position snapshots, and closed-trade events.
- [x] Append-only, process-locked, idempotent JSONL ledger; immutable selector/version/history-prefix checks.
- [x] Explicit execution/notification disable flags; no broker or Telegram dependency.
- [x] CLI to freeze Stage-5 selections and run a shadow cycle; ledger included in encrypted runtime archive.
- [ ] Run a cost-complete frozen candidate for the agreed observation period; current Dukascopy/XTB cost proxy cannot qualify.
- [ ] Define and verify paper-to-live promotion gates; manual approval remains mandatory.

## Stage 5 — Strategy Selector + Market Regime Selector
- [x] Deterministic per-instrument regime classification: TREND, RANGE, HIGH_VOLATILITY, LOW_VOLATILITY, TRANSITION, UNKNOWN.
- [x] Causal trailing ATR and Bollinger-width percentile features; prefix/future invariance tests.
- [x] Per-instrument regime hysteresis; TRANSITION/UNKNOWN disable selection immediately and HIGH_VOLATILITY is an immediate risk override.
- [x] Tag backtest trades with signal-time regime and report per-regime IS/OOS expectancy and WFE.
- [x] Sequential regime-aware WFO selection using strictly prior OOS folds, matching-regime metrics only, WFE majority gate and NO_STRATEGY fallback.
- [x] Run and inspect the complete refreshed six-market H1 and M15 regime-selector reports before any promotion (Stage 5 run #41; findings recorded below).
- [ ] Calibrate execution costs from broker fills; current spread/slippage assumptions prevent research selection from being deployment eligible.
- [ ] Stage 6 Shadow Mode promotion remains blocked until a stable frozen selection and reliable broker cost data are available; Stage 5 report review is complete, but these prerequisites are not met.


## Reliability follow-up — API quotas and scheduled runs (2026-12-14)

Poniższe prace są celowo odłożone; nie zmieniać strategii, selektora, progów Stage 5, routingu AI ani trybu kosztów przy ich realizacji.

- [ ] **Twelve Data retry pacing:** przenieść limitowanie do poziomu każdej próby HTTP, nie tylko przed całym wywołaniem; dobrać bezpieczny odstęp dla limitu Basic 8 credits/min, usunąć podwójny pacing i zachować kompatybilność pozostałych providerów.
- [ ] **Twelve Data telemetry:** konserwatywnie rejestrować timeouty/RequestException jako potencjalnie zużyte próby; dodać testy regresyjne dla odstępów między retry, aktualizacji last_request_at, limitu 8/min i zachowania HTTP 429.
- [ ] **GitHub Actions schedule watchdog:** zbadać niezależne monitorowanie brakujących slotów schedule (obecny cron 7,22,37,52 * * * * jest aktywny, ale runy pojawiają się sporadycznie); ewentualny zewnętrzny scheduler/workflow_dispatch rozważyć dopiero po analizie uprawnień, kosztów i ochrony przed równoległymi uruchomieniami.
- [ ] **CryptoCompare quota:** ustalić rzeczywisty plan i źródło limitu 100 wywołań/miesiąc; zweryfikować, czy klucz jest współdzielony z innym klientem, i dopiero potem zdecydować o limicie lub alternatywnym dostawcy.
- [ ] **Mistral API availability:** zweryfikować w panelu Mistral tryb subskrypcji/prepaid oraz request rate limit; logi wskazywały x-ratelimit-limit-req-minute: 0, więc sama rotacja klucza nie potwierdza dostępności API.
- [ ] **Groq fallback:** prześledzić, dlaczego po błędach Mistral nie widać requestów Groq; potwierdzić działanie fallbacku testami i benchmarkiem, bez zmiany Mistral-primary/Groq-fallback przed zebraniem wyników.
- [ ] **Functional run status:** rozdzielić techniczny status workflow (success) od kompletności funkcjonalnej cyklu; raportować stan degraded przy niedostępności krytycznych providerów lub niekompletnych danych.

