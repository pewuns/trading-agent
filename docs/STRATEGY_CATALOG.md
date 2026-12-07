# Katalog strategii

Numery są trwałymi identyfikatorami porządkowymi według pierwszego pojawienia się strategii w projekcie. Nie zmieniamy numeru po refaktorze, zmianie nazwy klasy ani dodaniu kolejnego interwału. Warianty interwałowe tej samej logiki zachowują numer strategii i otrzymują osobny `strategy_id`.

| Numer | Strategia | Pierwsza wersja / pochodzenie | Obecny status badawczy |
|---:|---|---|---|
| **1** | Oryginalna strategia wielointerwałowa (MTF) | Pierwotna logika agenta w `agent.py`, rozwijana od września 2026 | Aktywna logika sygnałowa agenta; w Stage 5 testowany jest tylko `current_available_inputs_proxy_v1`, nie pełna historyczna rekonstrukcja MTF. |
| **2** | Trend Pullback | Niezależna strategia EMA/ADX/pullback dodana 6 grudnia 2026 | Kandydat H1 i M15; ID: `trend_pullback_v1`, `trend_pullback_m15_v1`. |
| **3** | Mean Reversion Trend (Pine M15) | Port strategii Pine do wspólnego interfejsu, dodany 6 grudnia 2026 | Kandydat M15; ID: `mean_reversion_trend_m15_v1`. |

## Ważne rozróżnienia

- `strategies/current.py` zawiera wyodrębniony scoring oryginalnej strategii nr 1. Nie jest czwartą strategią.
- `strategies/legacy_current.py` jest adapterem badawczym strategii nr 1, a nie odrębną strategią. W Stage 5 ma ID `current_available_inputs_proxy_v1` (H1) i `current_available_inputs_proxy_m15_v1` (M15).
- Proxy nr 1 nie odtwarza pełnej oryginalnej logiki MTF: historycznych newsów, makro, Vision AI, FeatureWeights ani wszystkich historycznych danych order-flow/POC/S/R. Nie należy utożsamiać jego wyników z pełnym backtestem oryginału.
- Wariant M15 strategii nr 2 jest testem przenośności logiki H1 na niższy interwał, a nie osobną strategią.
- Model-cień Kalman/Supertrend z `signal_engine.py` pozostaje osobnym modelem porównawczym, nie jest obecnie kandydatem w Stage 5 i nie otrzymuje numeru strategii w tym katalogu.
- Numery są etykietami katalogowymi. Techniczne `strategy_id` pozostają niezmienione, aby nie łamać ledgerów, raportów, historii badań i zgodności wstecznej.

## Zasada dodawania strategii

Nowa, niezależna logika otrzymuje kolejny numer po potwierdzeniu jej pochodzenia i odrębności. Zmiana parametrów, port na inny interwał lub adapter nie tworzą nowego numeru. Każdy raport porównawczy powinien pokazywać jednocześnie numer katalogowy, nazwę i techniczne `strategy_id`.
