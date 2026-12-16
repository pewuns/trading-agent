# Trading Agent

Automatyczny agent do **analizy rynków i wysyłania sygnałów na Telegram**. Łączy wskaźniki techniczne, analizę kilku interwałów, dane o nastrojach z newsów i makro oraz opcjonalną analizę AI. Projekt jest narzędziem badawczym — nie składa zleceń u brokera i nie gwarantuje wyników.

> **Uwaga:** To nie jest porada inwestycyjna. Sygnały i backtesty mogą być niedokładne, a handel wiąże się z ryzykiem utraty kapitału. Zawsze samodzielnie weryfikuj dane i decyzje.

## Funkcje

- Analiza indeksów, par walutowych, surowców, kryptowalut i akcji.
- Wskaźniki techniczne, m.in. SMA, RSI, VWAP, ATR, ADX, poziomy wsparcia i oporu, formacje świecowe, order flow oraz volume profile.
- Analiza trendu na interwałach 5m, 15m, 1h, 4h i 1d, filtrowanie sygnałów m.in. według spreadu, zmienności, płynności i sesji rynku.
- Sygnały LONG/SHORT z poziomami wejścia, SL i TP oraz szacowanym ryzykiem pozycji.
- Analiza tekstu i wykresów przez Mistral Small 3.2; Groq pozostaje dostawcą rezerwowym dla tekstu i Vision.
- Zapisywanie historii sygnałów i wyników, adaptacja progu i wag w trybie `live`, circuit breaker oraz ograniczanie skorelowanych sygnałów.
- Osobny model sygnałów (Kalman/Supertrend) działający jako model-cień do porównania — jego wynik nie steruje sygnałami produkcyjnymi.
- Skrypty do backtestów jedno- i wielointerwałowych.

## Katalog strategii

- Strategie mają stałe numery chronologiczne: **#1** oryginalna wielointerwałowa, **#2** Trend Pullback, **#3** Mean Reversion Trend (Pine M15). Szczegóły, zakres testów i rozróżnienie adaptera od pełnej strategii: [docs/STRATEGY_CATALOG.md](docs/STRATEGY_CATALOG.md).
- Implementacje mają numer w kanonicznej nazwie pliku i atrybucie `strategy_number`; stare nazwy modułów są tylko shimami importowymi. Wspólny lifecycle pozycji obsługuje `SignalManager`, a wersjonowana telemetry i replay strategii nr 1 są opisane w [docs/STRATEGY_REPLAY_TELEMETRY_V1.md](docs/STRATEGY_REPLAY_TELEMETRY_V1.md).

## Badania strategii i Shadow Mode

- Stage 5 walk-forward selector działa w trybie `cost_mode=disabled`: egzekucja midpoint BID/ASK, bez spreadu, prowizji, poślizgu i finansowania. Raporty są wynikami brutto; `costs_complete=false` pozostaje jawne i nie wolno ich traktować jako prognozy netto.
- `scripts/freeze_shadow_selection.py` zamraża wyłącznie raport Stage 5 jawnie oznaczony `cost_mode=disabled`, wraz z końcowym timestampem danych. Shadow nie odtwarza sygnałów sprzed tego timestampu.
- Stage 6 `scripts/run_strategy_shadow.py` nie łączy się z brokerem. Używa midpoint execution i niezależnego symulacyjnego Risk Layer: ryzyko 1% equity na transakcję, dzienny kill switch przy -3%, maksymalnie 2 równoczesne pozycje, 2% łącznego otwartego ryzyka i 3 wejścia dziennie globalnie (z zachowaniem niższych limitów dziennych danej strategii, np. 2 dla M15).
- Każdy sygnał Shadow jest symulowany niezależnie, a następnie kandydaci są sortowani chronologicznie i filtrowani przez wspólny Risk Layer dla danego instrumentu; odrzucony sygnał nie blokuje kolejnych sygnałów w książce strategii. Dzienny kill switch -3% blokuje nowe wejścia na podstawie zrealizowanego PnL; nie uwzględnia floating PnL i nie wymusza zamknięcia już otwartych pozycji. Risk Layer jest agregowany w obrębie jednego instrumentu i wszystkich jego strategii; nie ma jeszcze wspólnego limitu ekspozycji między różnymi instrumentami. Wyniki są nominalne w R/na rachunku symulacyjnym 1000 jednostek, bez FX conversion. Dziennik i wyniki są badawcze, nie są trybem paper/live.
- AI Observer: niezależny moduł `ai_observer.py` ocenia wyłącznie snapshoty pre-outcome; Mistral JSON adapter, wersjonowany prompt, SHA-256 wejścia i hash-chained append-only audit log. Nie ma interfejsu brokera, egzekucji ani modyfikacji strategii.
- Porównanie selekcji AI i deterministycznej: `scripts/compare_ai_selections.py` liczy zgodność i rozbieżności dla identycznych `signal_id`; wynik pozostaje badawczy, `deployment_eligible=false`.
- Uruchomienie: `python scripts/run_ai_observer.py --signals fixtures/ai_observer/pre_outcome_signals.jsonl --audit-log observer_audit/assessments.jsonl --output observer_audit/export.jsonl`; następnie `python scripts/compare_ai_selections.py --observer-records observer_audit/export.jsonl --output observer_audit/comparison.json`. Wymaga `MISTRAL_API_KEY`.
- Forward comparison pozostaje zablokowane do czasu uzyskania stabilnego, kwalifikującego się wyboru Stage 5 i nowych sygnałów forward-only. Szczegóły: [docs/AI_OBSERVER.md](docs/AI_OBSERVER.md).

## Tryby pracy

Tryb wybiera zmienna `AGENT_MODE`; domyślnie jest to `shadow`.

| Tryb | Działanie |
|---|---|
| `shadow` | Pobiera dane, analizuje rynek i może wysyłać na Telegram powiadomienia z oznaczeniem SHADOW. Zbiera wyniki i uczy osobne kopie wag oraz progu; nie zmienia stanu używanego przez `live`. |
| `live` | Wysyła normalne powiadomienia i włącza aktualizację wag, statystyk oraz progu na podstawie zapisanych wyników. **Nie składa zleceń u brokera** — funkcja wykonania transakcji nie jest zaimplementowana. |
| `backtest` | Tryb zarezerwowany dla logiki testowej; `python agent.py` w tym trybie celowo kończy działanie. Do backtestów używaj osobnych modułów. |

Przed użyciem `live` przetestuj konfigurację w `shadow`. Tryb `shadow` nadal może wysłać wiadomości na Telegram, jeśli skonfigurujesz dane Telegrama.

## Obsługiwane rynki

**Indeksy:** DAX, S&P 500, NASDAQ

**Forex:** EUR/USD, USD/JPY, GBP/USD, USD/CHF, AUD/USD, USD/CAD

**Surowce:** GOLD, OIL WTI

**Kryptowaluty:** BITCOIN, ETHEREUM, SOLANA

**Akcje:** APPLE, MICROSOFT, NVIDIA, TESLA, AMAZON, META, GOOGLE

## Źródła danych i integracje

- **Ceny OHLCV:** Yahoo Finance jest źródłem dla indeksów, surowców i akcji; dla forexu głównym źródłem jest Twelve Data z fallbackiem do Yahoo Finance; dla kryptowalut głównym źródłem jest CryptoCompare z fallbackiem do Yahoo Finance.
- **Spread:** bot nie łączy się z API brokera i nie pobiera brokerowych kwotowań BID/ASK. Wskaźnik zmienności jest wyłącznie proxy, nie rzeczywistym spreadem.
- **Newsy i makro:** zapytania newsowe oraz kanały RSS Investing.com i Trading Economics.
- **AI:** Mistral Small 3.2 (`mistral-small-2506`) jako główny dostawca tekstu i Vision; Groq jako fallback przy braku klucza, błędzie API, limicie, timeout lub pustej odpowiedzi.
- **Powiadomienia:** Telegram Bot API.

Brak opcjonalnego klucza API może ograniczyć daną funkcję lub uruchomić fallback. Samo pobieranie podstawowych cen z Yahoo Finance nie wymaga klucza API.

## Model kosztów transakcyjnych

Model kosztów dla strategii nr 4 jest na etapie inwentaryzacji. Agent nie składa zleceń i nie pobiera brokerowych BID/ASK, dlatego wartości spreadu, prowizji, poślizgu, finansowania i FX nie są jeszcze zweryfikowane. Wszystkie 21 instrumentów pozostaje jawnie zablokowanych w `risk/cost_model_v1.json`; szczegóły metodologii i wymagane źródła opisuje [docs/COST_MODEL_V1.md](docs/COST_MODEL_V1.md). Nie należy traktować kosztów proxy ani wyników brutto jako wyników netto.

## Wymagania

- Python 3.11 (wersja używana w GitHub Actions).
- Dostęp do Internetu.
- Opcjonalnie: klucze API i dane dostępowe wymienione niżej.

## Instalacja i uruchomienie lokalne

```bash
git clone https://github.com/pewuns/trading-agent.git
cd trading-agent

python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements.txt
```

W PowerShell aktywuj środowisko poleceniem:

```powershell
.\.venv\Scripts\Activate.ps1
```

Ustaw potrzebne zmienne środowiskowe, a następnie uruchom pojedynczy cykl:

```bash
export AGENT_MODE=shadow
export TELEGRAM_TOKEN="..."
export TELEGRAM_CHAT_ID="..."
export MISTRAL_API_KEY="..."
export GROQ_API_KEY="..."  # rezerwowy dostawca
python agent.py
```

Agent wykonuje **jeden cykl i kończy działanie**. Nie uruchamia własnej pętli ani harmonogramu; kolejne cykle wyzwala GitHub Actions albo zewnętrzny scheduler. Bez danych Telegrama analiza może działać, ale powiadomienia nie zostaną dostarczone.

## Konfiguracja

Sekrety i ustawienia przekazuj przez zmienne środowiskowe. Nie wpisuj kluczy ani haseł do kodu, README ani plików śledzonych przez Git.

| Zmienna | Wymagana | Domyślna | Zastosowanie |
|---|---:|---:|---|
| `AGENT_MODE` | Nie | `shadow` | `shadow`, `live` albo `backtest`. |
| `TELEGRAM_TOKEN` | Nie | — | Token bota Telegram. |
| `TELEGRAM_CHAT_ID` | Nie | — | Odbiorca powiadomień Telegram. |
| `GROQ_API_KEY` | Nie | — | Analiza newsów, makro i wykresów przez Groq. |
| `TWELVEDATA_API_KEY` | Nie | — | Główne źródło danych dla forexu; bez niego używany jest fallback. |
| `CRYPTOCOMPARE_API_KEY` | Nie | — | Dostęp do danych CryptoCompare; bez klucza używany jest fallback Yahoo Finance. |
| `ACCOUNT_SIZE` | Nie | `10000` | Kapitał używany do obliczeń wielkości pozycji. |
| `RISK_PER_TRADE_PERCENT` | Nie | `1.0` | Bazowy procent ryzyka pozycji. |
| `MAX_RISK_PERCENT_CAP` | Nie | `2.0` | Górny limit ryzyka dla obliczeń Kelly'ego. |
| `MAX_PER_CLUSTER` | Nie | `2` | Maksymalna liczba sygnałów z jednego klastra korelacji. |
| `SIGNAL_TIMEOUT_HOURS` | Nie | `48` | Limit czasu dla monitorowanych sygnałów. |
| `MIN_SAMPLES_FOR_ADAPTIVE_THRESHOLD` | Nie | `15` | Minimalna liczba zamkniętych wyników R przed adaptacją progu na podstawie expectancy. |
| `SIGNAL_COOLDOWN_HOURS` | Nie | `2` | Czas po zamknięciu sygnału, przez który agent nie emituje kolejnego sygnału na tym samym rynku. |
| `CONFIDENCE_THRESHOLD` | Nie | `0.60` | Bazowy próg pewności. |

Wartości progów MTF i uczenia są konfigurowane w `config.py`; wśród ustawień środowiskowych znajdują się m.in. `MTF_BULLISH_THRESHOLD`, `MTF_BEARISH_THRESHOLD`, `NEAR_MISS_SAMPLE_WEIGHT`, `NEAR_MISS_MIN_AGE_HOURS` i `NEAR_MISS_MAX_AGE_HOURS`. Dodatkowe limity ryzyka, circuit breakera i minimalne liczby próbek są ustawiane w `agent.py`.

## GitHub Actions

Workflow uruchamia agenta co 15 minut przez całą dobę. Nowe rynki są analizowane w dni robocze, w oknie 06:00–22:00 Europe/Warsaw; otwarte pozycje są monitorowane również poza tym oknem. Dostępny jest ręczny `workflow_dispatch` z trybem `shadow` lub `live`. Wymagane sekrety: `TELEGRAM_TOKEN`, `TELEGRAM_CHAT_ID`, `GROQ_API_KEY`, `TWELVEDATA_API_KEY`; `CRYPTOCOMPARE_API_KEY` jest opcjonalny. Pobieranie świec jest ograniczone niezależnie dla każdego instrumentu i interwału: **15m raz na kwadrans, 60m raz na godzinę, 1d raz na dobę (sloty UTC)**. Nieudana próba również zużywa slot, więc kolejne funkcje w tym samym cyklu nie ponawiają zapytania do limitowanego dostawcy. W razie błędu wykorzystywany jest wyłącznie poprzedni snapshot, jeśli nadal mieści się w limicie świeżości; jego pierwotny czas pobrania nie jest odświeżany.

Workflow odtwarza i zapisuje stan agenta jako zaszyfrowany cache GitHub Actions (AES-256-CBC + HMAC-SHA256). Liczniki API (`api_usage.json`) i harmonogram/cache świec (`price_request_cache.json`) są częścią tego stanu. Każdy job loguje dzienne liczniki requestów, HTTP 429, błędy limitów oraz ostatnie dostępne nagłówki limitów Groq, CryptoCompare i Twelve Data. Odpowiedź 429 kończy próby danego dostawcy w bieżącym cyklu, aby nie mnożyć zapytań.

## Backtesty i testowanie

- `backtest_mtf.py` udostępnia `run_backtest_mtf_yahoo(market_name, range_period='2y')`, który pobiera dane z Yahoo Finance i wykonuje backtest MTF. Funkcja wymaga połączenia z Internetem; wyniki zapisuje do `reports/backtest_results.json`.
- `signal_engine.py` zawiera niezależny model-cień oraz funkcje generowania sygnałów i symulacji.

**Znane ograniczenie:** `backtest.py` korzysta z adaptera `agent.py` (`import agent as tb`); nie wymaga nieistniejącego modułu `trading_bot`. Backtest MTF jest osobnym modułem i importuje `agent.py`.

Backtesty są symulacją historyczną, a nie dowodem przyszłej skuteczności. Zwróć uwagę na ograniczenia źródła danych, synchronizacji interwałów, kosztów transakcyjnych i założeń symulacji. Dane syntetyczne służą wyłącznie do sprawdzenia mechaniki kodu.

## Struktura projektu

| Plik | Rola |
|---|---|
| `agent.py` | Główna logika: źródła danych, wskaźniki, scoring, filtry, raporty i cykl agenta. |
| `config.py` | Tryby pracy, progi i harmonogramy. |
| `modes.py` | Feature flags trybów oraz logowanie sygnałów i wyników. |
| `data_sources.py` | Kanały RSS Trading Economics i Investing.com. |
| `investing_pair_id.py` | Pomocnicze wyszukiwanie identyfikatorów instrumentów na Investing.com. |
| `signal_engine.py` | Niezależny model-cień Kalman/Supertrend i jego backtest. |
| `backtest.py` | Uproszczony backtest pojedynczego interwału; obecnie ma opisany wyżej nieaktualny import. |
| `backtest_mtf.py` | Backtest wielointerwałowy na danych Yahoo Finance. |
| `requirements.txt` | Zależności Pythona. |
| `.github/workflows/agent.yml` | Harmonogram i ręczne uruchamianie agenta w GitHub Actions. |

Pliki JSON i JSONL w katalogu głównym przechowują m.in. aktywną historię sygnałów (`signals_history.json`), archiwum zdarzeń sygnałów (`signal_archive.jsonl`), cache danych, pamięć agenta, wagi modelu, wyniki i logi. W `shadow` rejestr pozycji, archiwum, pamięć AI, magazyn cech, wyniki, wagi, próg, circuit breaker oraz logi i kolejka near-miss są odseparowane (m.in. `shadow_signals_history.json`, `shadow_signal_archive.jsonl`, `shadow_performance_stats.json` oraz pliki `shadow_*`); kopie wag są inicjalizowane z istniejącego stanu produkcyjnego, a próg uczy się według expectancy netto w R, nie samego win-rate. Kierunek sygnału wynika z interwałów 1h/4h/1d, a 1h ATR wyznacza SL/TP. Kandydat jest odrzucany, jeśli TP jest krótsze niż 3× szacowanego spreadu albo SL krótsze niż 4× spreadu. Przy zamknięciu od wyniku brutto odejmowany jest jeden pełny szacowany koszt spreadu; agent nie pobiera kwotowań od brokera, a proxy zmienności nie jest rzeczywistym kosztem transakcyjnym. Near-miss jest czyszczony po 48 godzinach, ograniczony do 5000 wpisów i zapisywany wsadowo raz na cykl w zwartym JSON. Szczegółowe logi błędów, near-miss i shadow scoring są archiwizowane jako artefakt każdego uruchomienia GitHub Actions z retencją 30 dni, a nie commitowane do repozytorium. Przy pracy na trwałym checkoutcie szczegóły starsze niż 30 dni są agregowane dziennie (błędy według źródła i rodzaju, scoring według kierunku/modelu) do plików `*_summary.jsonl`; podsumowania starsze niż 365 dni są usuwane. Rotacja działa raz dziennie na starcie agenta, również w weekendy i poza godzinami rynku.

## Licencja

W repozytorium nie ma obecnie pliku licencji. Nie zakładaj, że kod może być używany, rozpowszechniany lub modyfikowany na dowolnych warunkach.

## Harmonogram analizy i selekcja wykresów

- Codziennie o **07:00 czasu Europe/Warsaw** agent zbiera nagłówki newsów i RSS makro, Mistral przygotowuje raport na Telegram (Groq jest dostawcą rezerwowym). Fakty ze źródeł są oddzielone od interpretacji AI; raport jest oznaczany jako wysłany dopiero po potwierdzeniu Telegram API.
- Monitoring otwartych sygnałów pozostaje w cyklu GitHub Actions co 15 minut.
- Nowa analiza liczbowa instrumentów działa **raz na godzinę** i tylko podczas sesji danego rynku: akcje/indeksy USA według czasu Nowego Jorku, Europa według czasu Warszawy, forex od niedzielnego otwarcia do piątkowego zamknięcia w Nowym Jorku, kontrakty na złoto/ropę z przerwą dzienną, a krypto 24/7.
- Dla każdego otwartego instrumentu zapisywane są `reversal_score` i `continuation_score` (0–100). Są to heurystyczne wyniki priorytetu, nie skalibrowane prawdopodobieństwa.
- Groq Vision analizuje tylko kandydatów z wynikiem co najmniej 40/100 (lub istotnym wzrostem wyniku), z limitem 8 rynków na cykl. Nieudane i odroczone analizy są ponawiane.
- Historia ocen trafia do `market_analysis_history.jsonl`, a prognozy Vision do `vision_forecasts.jsonl`; prognozy są rozliczane po co najmniej 30 minutach (przy najbliższym dostępnym cyklu danych). Powiadomienia mają osobny cooldown dla odwrócenia i kontynuacji trendu.

Godziny sesji są regularnymi godzinami giełdowymi, uwzględniają strefy czasowe i weekendy. Nie jest to pełny kalendarz świąt giełdowych; w dni świąteczne agent powinien dodatkowo polegać na dostępności i świeżości danych dostawcy.
## Backtest i walidacja uczenia

- `backtest.py` korzysta z produkcyjnego adaptera `agent.get_price_data()` (Yahoo/Twelve Data/CryptoCompare) zamiast nieistniejącego `trading_bot.py`.
- `backtest_engine.py` udostępnia wyrównanie świec po `available_at` (wyłącznie zamknięte świece) oraz konserwatywny model wejścia na następnym `open`, gap-fill, SL-first i koszty `spread_abs`, `commission_abs`, `slippage_abs`, `financing_abs`.
- `backtest_mtf.py` zachowuje timestampy, nie mapuje interwałów przez proste ilorazy indeksów i pomija niekompletne świece. 4h jest agregowane wyłącznie z kolejnych świec godzinowych bez przekraczania przerw w danych/sesji.
- Przykład kalibracji progu i testu out-of-sample:

```python
from backtest import fetch_and_backtest_yahoo, walk_forward_backtest

# Najpierw pobierz dane (np. zakres dostępny dla danego interwału).
_, bars = fetch_and_backtest_yahoo('APPLE', interval='60m', range_period='2y')
folds = walk_forward_backtest(
    bars, thresholds=(0.5, 0.6, 0.7, 0.8),
    train_size=500, validation_size=150, test_size=100,
    step=100, embargo_bars=2,
    spread_abs=0.02, commission_abs=0.0, slippage_abs=0.01,
)
```

`walk_forward_backtest` dobiera próg wyłącznie na validation, a wynik raportuje na osobnym teście. To walidacja aktualnego heurystycznego scorera, nie trening modelu FeatureWeights. Dla eksperymentów z trenowanym modelem dostępny jest generyczny `walk_forward.run_walk_forward(train_model=..., evaluate=...)`. Wyniki syntetyczne służą wyłącznie do testów mechaniki. Koszty muszą zostać ustawione zgodnie z instrumentem i brokerem; wartości domyślne są zerowe i nie stanowią realistycznego kosztorysu.

Uczenie zapisuje append-only zdarzenia `signal_created`, `outcome_resolved`, `model_update` do `learning_events.jsonl` lub `shadow_learning_events.jsonl`. Aktualizacje wag cech, wag interwałów, progów i statystyk są deduplikowane stabilnym `signal_id`. Near-miss jest oceniany na pełnej sekwencji świec OHLC; w jednej świecy obowiązuje konserwatywne SL-first. `FeatureWeights` uczy się z kierunku ruchu wynikającego ze zrealizowanego `net R`, a nie wyłącznie z etykiety TP/SL: uwzględnia również timeouty, odrzuca neutralne wyniki poniżej 0.10R i skaluje siłę aktualizacji wagą próbki `min(abs(net R), 1)`. `net R` w obecnym cyklu shadow uwzględnia szacowany spread, ale nie jest jeszcze pełnym kosztem brokera (np. prowizji, poślizgu i finansowania), dlatego uczenie pozostaje eksperymentalne i odseparowane od wag live.



## Kontrolowany zbiór danych uczących

`dataset_builder.py` tworzy wersjonowany, audytowalny snapshot danych z
`signals_history.json`, `shadow_trades.jsonl` i `shadow_learning_events.jsonl`.
Eksport nie aktualizuje wag modeli ani stanu live/shadow.

```bash
python dataset_builder.py
```

Wyniki:
- `datasets/controlled_learning_dataset.jsonl` — jeden rekord na zamknięty
  sygnał z wiarygodnym wektorem cech dostępnym w chwili utworzenia sygnału;
- `datasets/controlled_learning_dataset_audit.json` — liczby źródłowe,
  wykluczenia, pokrycie kosztów i ograniczenia danych.

Każdy rekord ma `sample_id`, `observed_at`, `outcome_at`, kierunek, wynik
zgłoszony przez historię, cechy punktowe oraz snapshot wsparcia/oporu. Pola
rozszerzonej analizy S/R (odległość w ATR, siła i liczba testów strefy,
zgodność interwałów, reakcja/wybicie/retest) są obecnie jawnie `null` — zostaną
wypełnione dopiero przez przyszły kalkulator, który będzie liczył je wyłącznie
z danych dostępnych w chwili sygnału.

Zasady jakości:
- nie łączymy historycznych `shadow_trades` z `feature_store` po samym
  `signal_key`, ponieważ klucz instrument+kierunek nie identyfikuje pojedynczej
  transakcji;
- wymagamy zamkniętego wyniku, poprawnej kolejności timestampów, poprawnego
  kierunku, skończonych wartości cech i zgodności znaku wyniku R z etykietą win/loss;
- `reported_r_multiple` nie jest automatycznie uznawany za zweryfikowane `net_r`;
  kwalifikacja do treningu wymaga jawnego `net_r` i kompletnych, potwierdzonych
  kosztów spreadu, prowizji, poślizgu i finansowania (`spread_verified=true`
  oraz `costs_verified=true`);
- rekordy bez kompletnych kosztów pozostają w zbiorze audytowym, ale
  `training_eligible=false`. Wyniki o bezwzględnej wartości powyżej 5R są
  dodatkowo oznaczane do ręcznego sprawdzenia, a nie automatycznie usuwane.

Można zmienić ścieżki wejściowe/wyjściowe przez argumenty CLI, np.:

```bash
python dataset_builder.py --signals-history signals_history.json \
  --shadow-trades shadow_trades.jsonl \
  --learning-events shadow_learning_events.jsonl \
  --output datasets/controlled_learning_dataset.jsonl \
  --audit datasets/controlled_learning_dataset_audit.json
```

## Porównawczy walk-forward na rzeczywistych danych

Skrypt `walk_forward_experiment.py` porównuje stały scoring bazowy z osobnym,
trenowanym od zera modelem logistycznym. Nie modyfikuje plików wag `live` ani
`shadow`. Wersja eksperymentu używa wspólnego interwału 60m dla wszystkich
rynków, ponieważ retencja danych intraday różni się między dostawcami. Cechy
4h i 1d są agregowane z tych świec i dołączane wyłącznie po zamknięciu świecy
wyższego interwału (`available_at`); nie jest to niezależny feed 4h/1d.

Uruchomienie lokalne (po instalacji zależności z `requirements.txt`):

```bash
python walk_forward_experiment.py
```

Domyślnie testowane są EUR/USD, S&P 500, DAX, GOLD, BITCOIN i ETHEREUM.
Raporty `walk_forward_reports/summary.csv` i `summary.json` zawierają wyniki
bazowe, adaptacyjne bez S/R oraz adaptacyjne z cechami S/R. Wariant rozszerzony
obejmuje odległość wsparcia/oporu w ATR, siłę i liczbę testów strefy, zachowanie
ceny oraz konfluencję MTF 1h/4h/1d. Dodatkowa sekcja `sr_ablation` porównuje
osobne modele z pojedynczymi grupami cech S/R (`sr_proximity`, `sr_zone_quality`,
`sr_behavior`, `mtf_alignment`), trenowane i oceniane na tych samych foldach.
Agregaty 4h/1d są dopuszczane tylko przy kompletnych, kolejnych godzinach i
po ich zamknięciu; brakujące godziny oznaczają odrzucenie agregatu. Raport
oznacza próbkę jako wystarczającą dopiero przy co najmniej 30 transakcjach OOS
i 3 foldach; mniejsza próbka nie uzasadnia wniosku o przewadze. To nadal
badanie eksploracyjne — cechy S/R nie są włączane do produkcyjnego scoringu.
Przykład wybranych rynków:

```bash
python walk_forward_experiment.py --markets EUR/USD 'S&P500' GOLD BITCOIN --period 2y --interval 60m --cost-bps 4
```

`--cost-bps` oznacza awaryjny łączny koszt wejścia i wyjścia w punktach bazowych.
Można podać osobny profil dla każdego instrumentu przez `--cost-profiles costs.json`.
Pola profilu: `spread_bps` (pełny spread), `commission_bps` i `slippage_bps`
(wartość na jedną stronę) oraz `financing_bps` (łączny koszt finansowania dla
przyjętego horyzontu). Skrypt sumuje te składniki i zapisuje je w CSV/JSON.
Przykładowy format:

```json
{
  "EUR/USD": {"spread_bps": 0.8, "commission_bps": 0.1, "slippage_bps": 0.2, "financing_bps": 0.0},
  "BITCOIN": {"spread_bps": 2.0, "commission_bps": 1.0, "slippage_bps": 0.5, "financing_bps": 0.0}
}
```

Wartości powyżej są wyłącznie przykładowe — nie są danymi brokera ani
potwierdzonymi kosztami instrumentów. Uzupełnij je na podstawie rzeczywistych
warunków rachunku; brakujący profil używa `--cost-bps` i jest oznaczony jako
fallback w raporcie.

Domyślne okna są liczone w świecach 60m: train 1500, validation 250, test 250,
przesunięcie 1000 (ogranicza koszt obliczeń; można zmienić `--step`). Ostatnie
obserwacje treningowe są odcinane o horyzont
prognozy (purge/embargo). Progi są wybierane wyłącznie na validation, a wyniki
testowe nie uczestniczą w uczeniu ani selekcji progu. Brak danych lub zbyt mało
transakcji walidacyjnych jest raportowane jako brak oceny, a nie jako zerowy
wynik strategii. Metryki zbiorcze (profit factor, expectancy, win rate,
Sharpe i drawdown) są ponownie liczone z połączonych zwrotów transakcji OOS,
a nie uśredniane z metryk foldów; krzywe kapitału foldów nie są sztucznie
łączone w jedną sekwencję.

Ostatni eksperyment po dodaniu cech MTF jest zapisany w `walk_forward_reports/mtf/`.
Wykorzystuje Yahoo Finance fallback i testowy koszt 4 bps dla wszystkich rynków,
więc nie jest kalibracją kosztów brokera. Wyniki pozostają eksploracyjne; adaptacyjny
model nie uzyskał przewagi na większości badanych rynków i nie jest aktywowany w bocie.
Nowy eksperyment S/R jest oddzielnym raportem generowanym w `walk_forward_reports/`;
nie należy utożsamiać go ze starszym snapshotem `walk_forward_reports/mtf/`.

### Analiza stref wsparcia i oporu (shadow / research)

`support_resistance.py` wyznacza strefy z potwierdzonych pivotów OHLC. Pivot
staje się dostępny dopiero po zamknięciu wymaganych świec po prawej stronie;
poziomy są grupowane w tolerancji `0.35 × ATR`, a siła strefy uwzględnia
liczbę dotknięć i świeżość. Wynik zawiera odległości od najbliższych stref w
ATR oraz etykietę zachowania ceny (m.in. rejection, breakout, retest).

Analiza jest dołączona do wskaźników i może być zapisywana w danych shadow /
kontrolowanym zbiorze. Nie dodaje punktów do live confidence score i nie
zmienia decyzji transakcyjnych.

Konfluencja MTF jest liczona osobno dla 15m, 1h, 4h i 1D. Każda świeca musi
mieć jawny czas dostępności: dla 15m/1h po długości interwału, dla 4h po
zamknięciu ostatniej świecy godzinowej w agregacie, a dla 1D granicą jest
następna świeca dzienna (ostatnia świeca używa konserwatywnego bufora 24h).
Do analizy trafiają wyłącznie świece z `available_at <= decision_at`; brak
znacznika czasu oznacza odrzucenie świecy. Wynik zawiera score [-1, 1], etykietę
kierunku, odległości od stref w ATR oraz listę interwałów, które faktycznie
wniosły wkład. Score jest zapisywany w sygnale i kontrolowanym zbiorze, ale
nie trafia do produkcyjnego wektora cech ani do bieżącego scoringu.

### Tabela przyjętych założeń kosztowych

`cost_assumptions.json` jest jedynym zachowanym elementem dotyczącym wcześniejszych warunków brokera: statyczną tabelą historycznych założeń prowizyjnych i finansowania dla sześciu instrumentów. Nie ma klienta, API, logowania, pobierania spreadów ani integracji wykonawczej. Spread i poślizg pozostają `null`, ponieważ nie wynikają z tego zestawienia; muszą pochodzić z rzeczywistych kwotowań BID/ASK i danych wykonań. Prowizja i finansowanie są osobnymi składnikami; finansowanie należy naliczać tylko dla pozycji utrzymywanych przez rollover. Tabela zawiera także historyczne założenie marży przewalutowania 0,5%, stosowane wyłącznie wtedy, gdy waluta rachunku różni się od waluty rozliczenia instrumentu.

Eksperyment może wczytać tabelę przez `--cost-snapshot cost_assumptions.json`. Brakujące spread i poślizg oznaczają, że wynik nie jest kompletnym backtestem kosztów wykonania.

### Import historycznych kwotowań BID/ASK do walk-forward

Eksperyment obsługuje jawny import CSV z zewnętrznego źródła danych BID/ASK.

Dla każdego rynku należy umieścić plik w katalogu pod nazwą wynikającą z symbolu, np. `EUR_USD.csv`, `S_P500.csv`, `DAX.csv`, `GOLD.csv`, `BITCOIN.csv`, `ETHEREUM.csv`. Wymagane kolumny: `timestamp`, `bid_open`, `bid_high`, `bid_low`, `bid_close`, `ask_open`, `ask_high`, `ask_low`, `ask_close`; `volume` jest opcjonalny. Znacznik czasu musi być epoką w sekundach/milisekundach albo datą ISO-8601 z jawną strefą czasu. Rekordy muszą być rosnące, bez duplikatów, a ASK nie może być niższy od BID.

Przykład: `python walk_forward_experiment.py --markets 'EUR/USD' --bid-ask-dir ./market_quotes --bid-ask-source 'NAZWA_DOSTAWCY' --cost-snapshot cost_assumptions.json --slippage-bps-per-side 0.5`. Świece wskaźnikowe powstają ze środka BID/ASK, natomiast symulacja wykonania korzysta z właściwej strony kwotowania. Nazwa zewnętrznego dostawcy trafia do raportu.

**Istotne:** zewnętrzne BID/ASK są proxy rynkowym dostawcy danych, a nie kwotowaniami brokera. Wynik należy opisywać jako backtest z zewnętrznym proxy BID/ASK i zachowaną tabelą historycznych założeń finansowania. Koszty przewalutowania pozostają wyłączone.

## Dukascopy historical BID/ASK data

The optional Dukascopy downloader creates the same timestamped BID/ASK OHLC CSV schema consumed by `walk_forward_experiment.py`. It downloads the hourly BID and ASK candle streams separately and joins them only on identical UTC timestamps; it never infers one side from the other.

Requirements: Python 3.9+ and Node.js 20+. The downloader invokes the pinned `dukascopy-node@1.52.0` CLI through `npx` (no API key required).

Example — one-day smoke download for all six configured markets:

```bash
python3 scripts/dukascopy_data.py --from 2026-12-01 --to 2026-12-02 --output-dir data/dukascopy
```

Download a selected subset or a longer period:

```bash
python3 scripts/dukascopy_data.py --markets 'EUR/USD' GOLD BITCOIN --from 2024-01-01 --to 2025-01-01 --output-dir data/dukascopy
```

Then use the files in the existing walk-forward experiment:

```bash
python3 walk_forward_experiment.py --markets 'EUR/USD' 'S&P500' DAX GOLD BITCOIN ETHEREUM --bid-ask-dir data/dukascopy --bid-ask-source dukascopy --output-dir walk_forward_reports/dukascopy
```

Configured Dukascopy IDs: EUR/USD `eurusd`, S&P500 `usa500idxusd`, DAX `deuidxeur`, GOLD `xauusd`, BITCOIN `btcusd`, ETHEREUM `ethusd`. Instrument IDs and earliest-data dates are listed in the [dukascopy-node instrument catalogue](https://www.dukascopy-node.app/instruments).

**Data provenance limitation:** these are Dukascopy's own hourly CFD/market quote candles, not broker historical quotes. They are useful as a consistent external BID/ASK proxy, but they must not be represented as broker execution prices or used to claim exact historical spreads. The downloader does not modify the retained cost profile, infer broker slippage, or include FX conversion. Hourly BID/ASK candle highs/lows are independently aggregated per side; they do not prove that the BID and ASK extrema occurred at the same instant.


### Dukascopy BID/ASK execution in walk-forward experiments

For longer histories, download the desired UTC date range. BID and ASK candle streams can occasionally differ by a few timestamps; the downloader warns with the unmatched counts and retains only exact timestamp intersections. It never fills or interpolates missing quote sides. Any remaining time gaps are preserved and higher-timeframe resampling excludes incomplete buckets.

Example three-year download:

```bash
python3 scripts/dukascopy_data.py --from 2024-01-01 --to 2026-12-04 --output-dir data/dukascopy
```

To use Dukascopy executable quote sides together with the retained cost assumptions table's financing and commission values:

```bash
python3 walk_forward_experiment.py --markets 'EUR/USD' 'S&P500' DAX GOLD BITCOIN ETHEREUM --bid-ask-dir data/dukascopy --bid-ask-source dukascopy --cost-snapshot cost_assumptions.json --output-dir walk_forward_reports/dukascopy
```

In this hybrid research mode, long trades enter at ASK and exit at BID; short trades enter at BID and exit at ASK. financing assumptions from the retained cost table and commission are applied separately. **Slippage and currency conversion are excluded**, so reports explicitly mark transaction costs as incomplete. This is a Dukascopy execution-price proxy with financing assumptions from the retained cost table, not a broker-specific historical execution backtest. The raw `/data/dukascopy/` download directory is ignored by Git and should be retained as a local data artifact rather than committed to source control.

### Executable-quote portfolio backtest engine

The portfolio simulator is available as `backtest.run_portfolio_backtest()` and `backtest_engine.simulate_portfolio()`. **Default is `cost_mode='disabled'`**: BID/ASK is converted to midpoint OHLC and spread, commission, slippage and financing are all excluded from gross research calculations and strategy selection. Reports keep `costs_complete=false`; this is not a net-performance estimate. The legacy broker-cost mode is opt-in via `cost_mode='included'` and must not be used for selection until a reliable provider supplies all current costs. In that mode, longs enter ASK/exit BID and shorts enter BID/exit ASK. SL/TP use executable-side OHLC, stop wins ambiguous candles, and gaps through stops fill at the worse open.

The simulator retains one-position-per-instrument handling, configurable 1% equity risk per trade (default nominal account equity 1,000 units; PLN conversion is not modeled), compounding equity curve, daily realized-loss guard, max three entries per Warsaw-local day, forced weekday EOD close, Friday/weekend close, and maximum holding period. Crypto callers should set `weekend_close=False`; EOD remains configurable. **No spread, commission, slippage or financing is applied by default.**

`cost_assumptions.json` and the XTB Standard table are retained as historical reference/provenance only; they are not used in current strategy calculations or selection. The table does not provide a complete, current executable-cost feed (notably numeric variable spread and slippage), so the current policy is midpoint gross research with `costs_complete=false`. The legacy `cost_mode='included'` path is available only for explicitly requested historical sensitivity experiments and is blocked in the strategy selector and Shadow Mode. Do not interpret gross results as net profitability. Cross-currency conversion and instrument-specific triple-swap calendars also remain unresolved.

Example:

```python
from pathlib import Path
from walk_forward_experiment import load_bid_ask_csv
from backtest import run_portfolio_backtest

bars = load_bid_ask_csv(Path('data/dukascopy/EUR_USD.csv'))
result = run_portfolio_backtest(
    bars, 'EUR/USD', threshold=0.60, initial_equity=1000,
    risk_per_trade_pct=1.0, daily_loss_limit_r=2.0,
    max_trades_per_day=3, eod_close=True, weekend_close=True,
    cost_mode='disabled',
)
```

This produces account-currency equity only as a compounded R-based estimate; instrument PnL conversion into PLN and broker-specific contract/lot sizing still require the instrument's contract specification and FX conversion. The signal scorer remains a single-timeframe research approximation, not the complete live AI/MTF strategy. Intrabar order is unknown on 1H bars, so ambiguous SL/TP bars resolve conservatively to SL.

### Old vs new entry-gate walk-forward (2026-12-06)

The paired entry-gate experiment uses the same Dukascopy BID/ASK bars and four expanding OOS folds for both variants. It freezes confidence at 0.60 and compares the deterministic baseline scorer against the same scorer with the production `validate_pullback_entry` gate. Reproduce it with:

```bash
python walk_forward_experiment.py --markets 'EUR/USD' 'S&P500' DAX GOLD BITCOIN ETHEREUM --bid-ask-dir data/dukascopy --bid-ask-source dukascopy --cost-snapshot cost_assumptions.json --train-size 6000 --validation-size 250 --test-size 1000 --step 6000 --horizon 24 --no-sr --fixed-threshold 0.60 --output-dir walk_forward_reports/old_vs_new_entry_20261206
```

The report is in `walk_forward_reports/old_vs_new_entry_20261206/RESULTS.md`. This is an entry-gate ablation, not exact parity with the full live strategy: news/macro/Vision, online feature weights, S/R scoring, EOD/weekend exits and daily risk limits are not fully reconstructed. Dukascopy BID/ASK is an external execution proxy; slippage and FX conversion are excluded.

Latest 3-year Dukascopy BID/ASK experiment (2024-01-01 to 2026-12-03): see [`walk_forward_reports/dukascopy_extended_test_20261204/RESULTS.md`](walk_forward_reports/dukascopy_extended_test_20261204/RESULTS.md), using 1,000-bar OOS test windows. The earlier 250-bar test-window sensitivity run is retained in [`walk_forward_reports/dukascopy_20261204/RESULTS.md`](walk_forward_reports/dukascopy_20261204/RESULTS.md). Both include `summary.csv`, full `summary.json`, and a data-quality manifest. Raw quote CSVs remain local and Git-ignored.

### Empirical execution slippage calibration

Actual execution slippage must be measured from broker fills, not inferred from ATR, volatility, Dukascopy candles, or the spread. The calibration utility is intentionally offline and does not change the live or backtest cost model:

```bash
python slippage_calibration.py --input execution_fills.csv --output slippage_calibration.json --min-samples 30
```

CSV columns: `timestamp` (timezone-aware ISO-8601), `instrument`, `side` (`buy`/`sell`), `reference_price`, `fill_price`, `order_id`. `reference_price` must be the executable quote observed when the order was submitted: ASK for a buy and BID for a sell. Positive slippage means adverse execution; negative means price improvement. The report provides median and P95 per instrument. It only marks an instrument qualified at 30+ fills and proposes the non-negative P95 as a conservative per-side estimate; it never writes `cost_assumptions.json` or changes production costs automatically. Do not use candle closes or midpoint as the reference quote.


### Runtime state persistence and repository security

The GitHub Actions workflow no longer commits or uploads plaintext runtime files. Mutable state (open-signal history, learning weights, performance statistics, caches and runtime logs) is restored from and saved to a GitHub Actions cache as an AES-256-CBC encrypted archive. Configure the repository secret `STATE_ENCRYPTION_KEY` with a long, randomly generated passphrase before the workflow runs; the workflow deliberately fails closed if this secret is missing, rather than silently resetting learning state or persisting plaintext. The cache stores ciphertext only, so forked pull-request workflows cannot read the decrypted state without the secret. The first run after enabling this mechanism bootstraps from the currently checked-in state files; subsequent runs restore the encrypted snapshot. Existing runtime files already present in Git history are not erased by this change; removing historical copies would require a separately coordinated history rewrite and could affect open-signal continuity.

## Zasady wejścia i kontrola sesji (strategia 1H)

- Kierunek nadal wynika ze scoringu MTF, wskaźników i kontekstu rynkowego, ale sam próg confidence nie otwiera już sygnału.
- Trigger wymaga dwóch zamkniętych świec 15m: świecy korekcyjnej przeciwnej do kierunku i świecy potwierdzającej zwrot; cena musi pozostać maksymalnie 1.5 ATR od SMA20 z 1H. LONG jest blokowany przy RSI >= 70, SHORT przy RSI <= 30.
- Wsparcie/opór punktuje tylko po potwierdzonym odrzuceniu/reteście i w odległości do 1 ATR. Sam fakt, że cena jest bliżej dowolnego poziomu, nie daje punktów.
- Zakres świecy (high-low) jest wyłącznie proxy zmienności, nigdy spreadem. Bez obserwowanych kwotowań BID/ASK spread ma status `unavailable`; sygnał jest oznaczany `costs_verified=false`. Uczenie wag interwałów/cech, adaptacja progu i Kelly oraz statystyki wyników są wstrzymane dla takich wyników; stare modele z niezgodnym schematem są resetowane/ignorowane.
- Godziny nowych wejść kończą się 10 minut przed zamknięciem sesji EU/US oraz przed dziennym rolloverem FX/futures. Monitorowane sygnały papierowe są zamykane po ostatniej dostępnej zamkniętej świecy; to nie jest zlecenie u brokera. Krypto (24/7) nie jest automatycznie zamykane z powodu weekendu/sesji.
- Dzienny/tygodniowy circuit breaker liczy granice dnia i tygodnia według `Europe/Warsaw` (domyślnie -3R / -6R). Do czasu pełnych kosztów używa gross paper R jako zabezpieczenia, nie jako wyniku netto.
- Zmiana logiki wejścia resetuje stare `TimeframeWeights`, `FeatureWeights` i historię `AdaptiveThreshold`; historyczne `PerformanceStats` bez `costs_verified=true` są ignorowane.

`ACCOUNT_SIZE` nadal konfiguruje budżet do szacowania ryzyka. Dla przykładowego rachunku 1 000 PLN ustaw `ACCOUNT_SIZE=1000`; wyliczona liczba jednostek pozostaje szacunkiem, nie wolumenem lotów brokera ani zleceniem.

### Strategy engine refactor

- `BACKLOG_LATER.md` tracks deferred validation, execution-cost, risk, selector and shadow-mode checks.
- `strategies/current.py` contains the extracted, deterministic scoring core of the existing live strategy. `agent.analyze_market()` remains the orchestrator and retains data/AI integrations, entry gates, sizing and signal lifecycle.
- `strategies/interface.py` defines the common `Strategy` protocol and typed market snapshot, signal, position plan/state and exit-decision contracts. Strategies must be side-effect-free; execution and persistence stay outside strategy implementations.
- `docs/STRATEGY_ENGINE_AUDIT.md` records current responsibility boundaries, parity constraints and the six-stage migration plan. The new interface is not yet wired into live order/signal lifecycle; this is intentional until adapter parity tests are complete.
- `strategies/trend_pullback.py` implements the independent `trend_pullback_v1` candidate (EMA alignment, ADX, RSI, confirmed pullback, ATR exits). It is research-only and is not enabled for live trading.
- `multi_strategy_backtest.py` runs every strategy independently on the same BID/ASK bars, cost profile and execution simulator. It supports strategy-specific max holding periods and `manage_position()` exit decisions.
- `strategies/historical_snapshots.py` creates causal 1h snapshots and only exposes complete 4h/1d buckets. The Dukascopy export has no volume; volume-derived inputs are omitted rather than synthesized.
- `strategies/legacy_current.py` adapts the extracted scoring core to historical snapshots. It is an available-input-normalized research proxy (the 0.60 threshold is not the live confidence scale): historical news/macro/Vision/FeatureWeights, full S/R context and volume-derived POC/order flow are not available in the Dukascopy feed.
- `scripts/run_multi_strategy_walk_forward.py` runs the frozen comparison across the six configured markets and writes `summary.csv`, `summary.json`, `data_manifest.json` and `RESULTS.md`. Example: `python scripts/run_multi_strategy_walk_forward.py --markets 'EUR/USD' DAX`. It expects `data/dukascopy/<MARKET>.csv`; it does not download data automatically.
- Latest six-market comparison: `walk_forward_reports/multi_strategy_20261206/RESULTS.md`. The results are exploratory only: no robust edge is established, and every strategy/instrument still has `costs_complete=false`.
- The walk-forward comparison does not tune or select a strategy. Every strategy sees identical OOS bars, folds and XTB cost assumptions. External Dukascopy BID/ASK remains a proxy for XTB quotes; unknown slippage stays `None` and `costs_complete=false`.

### Strategy Selector and M15 mean-reversion candidate (stage 5)

`strategy_selector.py` implements a conservative per-instrument decision with an explicit `NO_STRATEGY` outcome. It requires a minimum trade count and fold coverage, a positive one-sided 95% Student-t lower confidence bound based on fold-level expectancy dispersion, a stable positive-fold ratio, a drawdown ceiling and (by default) complete execution costs. `run_strategy_selector_walk_forward()` selects using only strictly earlier, non-overlapping OOS folds; a fold never selects itself. The first fold is necessarily `NO_STRATEGY`. With the current XTB/Dukascopy proxy (`spread_is_broker_actual=false`, unknown slippage), the default selector rejects every candidate rather than pretending costs are complete.

A third candidate, `strategies/mean_reversion_trend.py` (`mean_reversion_trend_m15_v1`), ports the supplied Pine v5 M15 logic: Bollinger(20,2), EMA200 slope, RSI7, Stochastic(5,3,3), ATR14, liquidity windows in Europe/Warsaw, two entries per day, 1.5 ATR stop (1.9 ATR for GOLD), TP1 1.1 ATR on 50%, TP2 2 ATR and break-even after TP1. It requires the next-bar confirmation after the raw setup. To preserve the Pine behavior, it has no arbitrary bar-count exit; the configured session/EOD close governs the position. Shared sizing remains the bot's 1% equity risk model rather than Pine's 10% notional exposure, and costs come from the adopted XTB profile rather than Pine's fixed 0.005% commission/one-tick slippage. The shared portfolio engine now supports partial exits and proportional financing/commission allocation; SL takes priority when SL and TP1 occur in one candle, and TP2 is first evaluated on a later candle to avoid inventing intrabar order.

The snapshot builder now supports M15 and only uses completed 4h/1d buckets. M15 strategy indicators are calculated on BID OHLC (matching the XTB xStation chart basis), while entries/exits still use executable BID/ASK sides. Dukascopy-reported volume is preserved when the feed provides it (the CLI's default unit is millions; treat it as provider volume/tick-volume proxy, not actual XTB traded volume). The strategy's default `require_volume=True` blocks trades when volume is absent or the last 20 bars do not all contain volume; it never fabricates volume. `--disable-volume-filter` is available only as an explicitly relaxed research variant, not exact Pine parity.

Download M15 history and run the three-way comparison plus sequential selector:

```bash
python scripts/dukascopy_data.py --timeframe m15 --markets 'EUR/USD' 'S&P500' DAX GOLD BITCOIN ETHEREUM --from 2024-01-01 --to 2026-12-04 --output-dir data/dukascopy_m15
python scripts/run_m15_strategy_selector.py --markets 'EUR/USD' 'S&P500' DAX GOLD BITCOIN ETHEREUM --data-dir data/dukascopy_m15 --output-dir walk_forward_reports/m15_selector
```

The downloader requests the provider volume series and reports/drops unmatched or crossed BID/ASK candles rather than feeding invalid quotes into the simulator. Raw M15 files remain local/Git-ignored. No M15 experiment is claimed until these data are downloaded and the report is generated. This strategy and selector are research-only; neither is wired into the live agent.


### M15 experiment results (2026-12-06)

The six-market M15 walk-forward is saved in `walk_forward_reports/m15_selector_20261206/RESULTS.md`. It covers 480,477 BID/ASK bars and 111 non-overlapping OOS folds. The selector returned `NO_STRATEGY` in all 111 folds. The new mean-reversion candidate was positive only on S&P500 (+0.192R, PF 1.577), but had just 9 trades; it is not enough evidence. It produced 3 EUR/USD trades (-0.395R), 3 DAX trades (-0.044R), no GOLD trades, 2 BTC trades (-1.000R), and 2 ETH trades (-0.399R). The current-strategy proxy and trend-pullback candidate had negative expectancy on all six markets, but they were originally configured mainly for 1H and were applied unchanged on M15 here; treat those as timeframe-portability tests, not replacements for their 1H benchmark. The current proxy also lacks historical news/macro/Vision AI, FeatureWeights and full S/R inputs. Costs remain incomplete because Dukascopy BID/ASK is not XTB's actual spread and slippage is unknown. No strategy was enabled in production.

## Research Registry — Experiment Log and Strategy Archive

Każdy uruchomiony walk-forward runner (1H i M15) zapisuje per instrument: agregat każdej strategii oraz wynik każdego foldu OOS. Rejestr jest append-only, deduplikuje `experiment_id`, przechowuje SHA-256 zbioru danych, wersję strategii, parametry, rewizję kodu, zakres foldu i metryki. Próby zakończone odrzuceniem lub błędem można zapisać przez `ExperimentLog.record_trial` — nie wolno pomijać nieudanych wariantów.

- `research_experiments/<INSTRUMENT>/experiment_log.jsonl` — historia prób, wyników, odrzuceń i foldów.
- `strategy_archive/<INSTRUMENT>/versions.jsonl` — niezmienne konfiguracje strategii, skrót konfiguracji, źródłowy eksperyment i commit. Instrument jest częścią klucza; ten sam `strategy_id` może mieć niezależne parametry dla różnych rynków.
- Zmiana parametrów pod istniejącą wersją jest odrzucana; należy podnieść wersję strategii (`_v2` itd.).
- `sealed_holdout` jest celowo niedozwolony w agent-visible Experiment Log. Wyniki z niezależnego vault są szyfrowane i dostępne wyłącznie w ręcznie uruchamianym evaluatorze z osobnym kluczem.
- Oba katalogi runtime są uwzględnione w zaszyfrowanym archiwum GitHub Actions i ignorowane przez Git. Nie commitujemy mutable ledgers do repozytorium.

## Sealed hold-out — etap 2

Dodano odseparowany mechanizm jednorazowej oceny zamrożonej paczki strategii. `sealed_holdout.py` szyfruje dane AES-256-CBC z uwierzytelnieniem HMAC-SHA256; klucze szyfrowania i uwierzytelniania są wyprowadzane osobno przez PBKDF2-HMAC-SHA256 (600 000 iteracji). Odszyfrowanie następuje w pamięci, a szczegółowe wyniki są ponownie szyfrowane. Publiczny receipt i ledger zawierają wyłącznie identyfikatory, fingerprint i status — bez expectancy, Sharpe ani trade-level danych. Jeden fingerprint zbioru może być oceniony tylko raz, w jednej zamrożonej paczce 1–50 kandydatów.

- Użyj `scripts/seal_holdout_dataset.py` wyłącznie dla danych z okresu, którego nie widziały strategie, agenci ani wcześniejsze eksperymenty. Źródłowy plik trzymaj poza repozytorium.
- `SEALED_HOLDOUT_KEY` musi być niezależny od `STATE_ENCRYPTION_KEY`. Nie dodawaj go do `.github/workflows/agent.yml`, zwykłego workflow ani runtime cache.
- Vault i zaszyfrowane wyniki są ignorowane przez Git oraz celowo pominięte w szyfrowanym cache agenta. Ocena ma działać w osobnym, ręcznie autoryzowanym procesie.
- Evaluator przyjmuje wyłącznie kandydatów z `frozen=true`, wersją, config hash i source revision. Każda zmiana kandydata po zamrożeniu wymaga nowego, przyszłego hold-outu — nie wolno ponownie testować wariantów na tym samym zbiorze.
- Obecne historyczne dane Dukascopy kończą się 2026-12-03 i były już wykorzystywane w badaniach. **Nie zostały i nie mogą zostać oznaczone jako sealed hold-out.** Mechanizm jest gotowy, ale nie ma jeszcze świeżego, nietkniętego zbioru danych do zapieczętowania.

## Robustness Suite (research only)

`robustness_suite.py` exposes deterministic diagnostics for frozen strategy candidates:

- **WFE**: `OOS expectancy / IS expectancy`; eligible only when IS expectancy is positive, and passes only above 50%. This ratio is reported as a diagnostic, not treated as proof of edge.
- **Plateau test**: evaluates neighbouring one-parameter variants and requires at least two stable neighbours within 75% of the best observed expectancy by default. Parameter variants must be generated on research/validation data, never on sealed hold-out.
- **Monte Carlo**: 1,000 bootstrap/order permutations by default, reporting expectancy and drawdown percentiles. Trade dictionaries can include ATR, price and risk distance; per-side slippage stress rises with ATR/price and is charged on both sides.
- **Data integrity**: strict timezone-aware, increasing UTC timestamps; a truncation-based look-ahead check; and local session-window conversion using the IANA timezone database so DST changes are applied per calendar date.

Example APIs: `calculate_wfe`, `plateau_test`, `monte_carlo_stress`, `atr_dynamic_slippage_bps`, `validate_timestamp_integrity`, `validate_no_lookahead`, and `session_window_utc`. These are research diagnostics only. Dynamic ATR slippage is a configurable stress assumption, not empirical broker calibration. Existing WFO reports still use the explicitly recorded purge/embargo configuration; the robustness functions do not silently rewrite historical results.

## Post-backtest Critic and bounded Reject/Revise loop

`post_backtest_critic.py` adds a results-only critic. Its input contract is limited to six numeric backtest fields: net expectancy (R), Profit Factor, maximum drawdown (R), median WFE, WFE pass ratio (share of eligible folds with WFE >50%) and positive-fold ratio. Builder rationale, prompts and narrative explanations are ignored and never copied into the critic decision. Missing metrics cannot pass. Hard risk failures are rejected; softer failures request a revision; passing candidates are terminal.

Default research thresholds: expectancy > 0R, Profit Factor > 1, max drawdown <= 20R, WFE pass ratio > 50% of eligible folds, and at least 50% positive folds. Hard rejection defaults: drawdown > 30R, Profit Factor < 0.50, or expectancy < -0.25R. These are configurable research gates, not live-trading permissions.

`RejectReviseController` records each attempt in the per-instrument append-only `ExperimentLog`, including hypothesis ID, sequential iteration, immutable strategy version, parameter snapshot, dataset fingerprint, source revision, critic verdict and rejection reasons. The default cap is three total attempts: at most two REVISE decisions; the third unresolved attempt is archived. PASS, REJECT and ARCHIVE are terminal. Every revision must use a new immutable strategy version and pass the normal research/validation pipeline again. This module does not invoke an LLM or modify strategy parameters automatically.

## Integrated Robustness Suite in walk-forward reports

Both the 1H multi-strategy runner and the M15 sequential-selector runner now attach robustness diagnostics per instrument and strategy:

- **WFE** compares expanding in-sample training expectancy with that fold's OOS expectancy. Reports show median WFE, eligible-fold count and the fraction of eligible folds with WFE >50%; the Critic requires that fraction to exceed 50%. IS runs are diagnostic only and never fit or select parameters.
- **Plateau** evaluates the baseline and deterministic +/-10% one-parameter-at-a-time variants on the fold's validation window only. It reports stable neighbouring variants (>=75% of the best validation expectancy); these variants do not alter the frozen OOS candidate.
- **Monte Carlo** performs 1,000 deterministic-seed bootstrap/order iterations over OOS trades. It applies an additional two-sided stress slippage model based on each signal's ATR/entry price, with 0.2 bps base, ATR factor 10 and 25 bps per-side cap; random stress multiplier 1.0–2.0. These are assumptions, not measured XTB fills.
- The execution ledger now carries signal ATR and initial price risk into each closed trade so the stress model can calculate a per-trade slippage penalty.
- **Data integrity** validates strictly increasing UTC timestamps and compares full-series snapshots with prefix-truncated snapshots. The runners check Warsaw session conversion around DST transition dates.
- **Post-backtest Critic** receives only aggregated numeric OOS metrics plus WFE. Incomplete execution costs prevent a PASS verdict, even if the numeric strategy thresholds otherwise pass.

The 1H and M15 CSV/Markdown reports expose WFE, Plateau, Monte Carlo percentiles and Critic verdict. Detailed fold-level diagnostics, parameter grids, stress assumptions and integrity results remain in `summary.json`/`data_manifest.json`. Purge and embargo are not interchangeable: these frozen-strategy runners apply the configured pre-OOS embargo; a separate label-horizon purge must be added if future versions fit models or create overlapping forward labels inside a fold.

## Fresh Dukascopy robustness reports — 2026-12-06

New BID/ASK quote snapshots were downloaded for 2024-01-01 through 2026-12-06 (CFD sessions generally end 2026-12-04; crypto quotes extend to 2026-12-06):

- **1H:** 121,366 bars across six markets; 33 expanding walk-forward folds (train 4,000, validation 250, OOS 1,000, step 3,000, embargo 24 bars). Report: `walk_forward_reports/multi_strategy_robustness_20261206/RESULTS.md`.
- **M15:** 481,350 bars across six markets; 111 folds (train 20,000, validation 3,000, OOS 3,000, step 3,000, embargo 96 bars). Provider volume was present on all bars, but is Dukascopy volume/tick-volume proxy, not XTB traded volume. Report: `walk_forward_reports/m15_selector_robustness_20261206/RESULTS.md`.

No strategy has a robust, validated edge in these new runs. On 1H, the only positive aggregate expectancy was the current-strategy historical proxy on S&P500 (+0.042R, PF 1.085), but it had only one eligible WFE fold, a negative WFE ratio, negative Monte Carlo P05 expectancy and incomplete costs. The other market/strategy pairs were negative or near zero.

On M15, both the current-input proxy and trend-pullback were negative on all six markets. The separate mean-reversion candidate produced only 0–9 trades per market; its S&P500 result was +0.192R on nine trades (PF 1.577), but the WFE median was -2.787, only 40% of eligible folds cleared WFE >50%, and costs remain incomplete. This is not sufficient evidence of an edge.

The sequential selector returned `NO_STRATEGY` in all 111 M15 folds. This is expected under the current conservative rule requiring complete costs; do not lower that rule just to force a selection. The M15 current/trend results are portability tests only because those two parameter sets were designed mainly for 1H.

### WFE aggregation correction

WFE is OOS expectancy / IS expectancy per eligible fold. Reports now show the **median WFE**, eligible-fold count, and the share of eligible folds with WFE >50%. The Critic gates on that share being >50%, not on arithmetic mean WFE. This avoids a tiny positive IS denominator creating an apparently exceptional average ratio (as happened in the nine-trade S&P500 M15 mean-reversion sample).

These are research reports, not a live deployment decision. Dukascopy spreads are external executable-quote proxies, not actual XTB spreads; base slippage remains uncalibrated; Monte Carlo ATR slippage is only a stress assumption. No untouched sealed hold-out was used: these historical dates are already part of the research dataset.

### Bounded research orchestration (Post-backtest Critic / Reject-Revise)

`research_orchestrator.py` provides a pluggable `CandidateBuilder` + backtest
`BacktestEvaluator` loop. The initial candidate and every revision are archived
as immutable strategy versions and every evaluated attempt is written to the
per-instrument Experiment Log. The default cap is three total attempts (initial
candidate plus at most two revisions); a third unresolved candidate is archived.
Hard critic failures terminate as `REJECT`, a qualifying candidate terminates
as `PASS`, and only soft failures are sent back as a compact feedback envelope
(reason codes, numeric aggregate metrics and thresholds).

The critic receives only allowlisted aggregate metrics, never builder rationale,
prompts, per-trade rows or raw market data. Execution-cost completeness is an
independent gate: an otherwise strong candidate with incomplete spread/slippage/
financing assumptions cannot PASS. Each revision must change both immutable
version and configuration. This loop is restricted to `research` or `validation`
data; it cannot consume sealed holdout, walk-forward OOS or paper results for
revision. A `PASS` is a research gate only (`deployment_eligible=false`); a
separate untouched sealed-holdout evaluation and explicit approval are still
required. No LLM is currently wired as a builder and no live execution is
triggered by this module; future builders must implement the protocol.


### Strategy Selector + Market Regime Selector (Stage 5, research-only)

The regime-aware selector is implemented in `market_regime_selector.py` and
integrated into `run_strategy_selector_walk_forward` in
`multi_strategy_backtest.py`. It classifies each instrument independently into
`TREND`, `RANGE`, `HIGH_VOLATILITY`, `LOW_VOLATILITY`, `TRANSITION` or
`UNKNOWN`. Classification is deterministic and uses closed-bar ADX, EMA200
slope, multi-timeframe trend score, trailing ATR percentile and trailing
Bollinger-width percentile. Percentile ranks use at most the prior 200 bars plus
the current closed bar, with 50 valid observations required; they do not use
future data. A high-volatility spike is an immediate risk override. Other
selectable regime changes require two consecutive confirmations. TRANSITION and
UNKNOWN immediately produce `NO_STRATEGY`.

Each backtest trade is tagged with the regime at its signal timestamp. Fold
reports contain per-strategy, per-regime IS/OOS trade counts, expectancy and WFE.
At each WFO fold, the selector uses only earlier OOS folds and only trade/WFE
statistics for the regime active at the first OOS decision bar. It requires at
least 30 trades, 3 regime-active folds, at least 60% positive folds, positive
one-sided Student-t expectancy lower bound, max drawdown no greater than 20R,
complete costs, and WFE >50% in strictly more than 50% of at least 3 eligible
regime folds. If no candidate satisfies every gate, the decision is
`NO_STRATEGY`. It never falls back to a strategy tested in another regime.

The standalone `MarketRegimeSelector` maintains hysteresis state separately per
instrument and routes only to candidate metrics for the matching regime. Any
selected result is research-only; `deployment_eligible` remains false. Current
Dukascopy spread is a proxy, slippage is not empirically calibrated and XTB
financing is a static assumption, so incomplete execution costs continue to
block selection. The M15 report runner records each fold's regime and decision.
This stage does not activate a live strategy and is not Shadow Mode.


### Stage 6 — Strategy Shadow Mode (isolated research ledger)

Stage 6 introduces a separate strategy-level shadow system in `shadow_mode.py`.
It is intentionally distinct from the existing `AGENT_MODE=shadow`, which
isolates the legacy signal learner. The new runner consumes only a frozen
Stage-5 selector manifest and closed BID/ASK history. It runs each selected
strategy in an independent hypothetical book, gates new entries by the
point-in-time market regime, continues managing an already-open shadow
position, and appends `SHADOW_SIGNAL`, `SHADOW_TRADE_CLOSED`,
`SHADOW_POSITION_SNAPSHOT`, `MARKET_REGIME` and `SHADOW_CYCLE` events to
an idempotent JSONL ledger.

The selection manifest is produced from the Stage-5 sequential selector
report, for example:

```bash
python scripts/freeze_shadow_selection.py \
  --report walk_forward_reports/multi_strategy/summary.json \
  --instrument DAX --output shadow_selection_DAX.json
```

A shadow cycle can then be replayed with:

```bash
python scripts/run_strategy_shadow.py --market DAX --timeframe 1h \
  --data-file data/dukascopy/DAX.csv \
  --selection-manifest shadow_selection_DAX.json
```

For M15 use `--timeframe 15m` and the M15 Dukascopy data/report. The frozen
manifest requires at least three observed folds and the same strategy selected
in at least 75% of observed folds, with explicit `RESEARCH_SELECTED` status and
`costs_complete=true`. `NO_STRATEGY` and provisional/incomplete-cost folds
remain in the denominator and cannot qualify. The manifest also freezes the
last Stage-5 source bar timestamp; shadow entries are suppressed through that
bar and can begin only on later bars. This prevents replaying the research /
selection history as if it were prospective shadow performance. The manifest
hash, strategy implementation/configuration versions, and historical BID/ASK
prefix are immutable within a ledger; changes require a new ledger. Repeated cycles are
idempotent. When the runner executes inside the GitHub Actions agent environment, the ledger directory is included in the encrypted runtime archive. A local CLI run writes a local plaintext JSONL file (git-ignored); protect that file and do not share or commit it.

This module never imports broker execution clients, sends notifications,
changes the legacy agent's strategy, or places orders. Its output always has
`execution_enabled=false` and `deployment_eligible=false`. Current XTB
spread/slippage gaps mean the current Stage-5 reports may produce an all-
`NO_STRATEGY` manifest; in that case shadow mode records regimes and no
hypothetical trades rather than bypassing selector gates. The actual
observation period starts only after a cost-complete candidate is frozen and
the separate shadow runner is deliberately scheduled.


## Pine-compatible backtest engine

A separate research-only execution kernel is being added to reproduce the
execution rules of the supplied Pine v5 strategies without requiring TradingView.
It is intentionally isolated from Stage 5 WFO and Stage 6 Shadow Mode.

Current status and parity limitations: [docs/PINE_BACKTEST_ENGINE.md](docs/PINE_BACKTEST_ENGINE.md).
The standalone compatibility layer now includes conservative OHLC
stop/target ordering, 50% TP1, break-even handling, TP2, Pine-style indicator
primitives (SMA/EMA/RMA/ATR/RSI/DMI-ADX/Bollinger/Stochastic), causal completed
HTF alignment and a partial-fill gross-R ledger. These are audit primitives,
not a replacement for existing strategy or snapshot code. No strategy source,
parameters or signal rules are modified. It is not yet a claim of full Core
v1/v2 parity: the uploaded report contains only partial Pine source excerpts.
Missing historical AI/news/macro inputs remain unavailable rather than being
fabricated.


## Strategy lifecycle and challenger promotion

The project also supports immutable strategy challengers and a sustained out-of-sample promotion gate. See [docs/STRATEGY_LIFECYCLE.md](docs/STRATEGY_LIFECYCLE.md) and `strategy_promotion.py`. A candidate must outperform the incumbent over repeated paired OOS folds before it can become the research champion. This never rewrites strategy code or enables live execution; current cost-neutral results remain research-only.
