# Katalog strategii

Numery są trwałymi identyfikatorami porządkowymi według pierwszego pojawienia się niezależnej logiki w projekcie. Nie zmieniamy numeru po refaktorze, zmianie nazwy klasy ani dodaniu kolejnego interwału. Numer jest zapisany równocześnie w nazwie modułu implementacji (strategy_NN_*.py) i jako atrybut klas strategii strategy_number.

| Numer | Strategia | Kanoniczny plik implementacji | Pierwsza wersja / pochodzenie | Obecny status |
|---:|---|---|---|---|
| **1** | Oryginalna strategia wielointerwałowa (MTF) | strategies/strategy_01_current.py | Pierwotna logika agenta w agent.py, rozwijana od września 2026 | Aktywna; techniczne ID: current_mtf_v1. |
| **2** | Trend Pullback | strategies/strategy_02_trend_pullback.py | Niezależna strategia EMA/ADX/pullback dodana 6 grudnia 2026 | Kandydat H1/M15; ID: trend_pullback_v1, trend_pullback_m15_v1. |
| **3** | Mean Reversion Trend (Pine M15) | strategies/strategy_03_mean_reversion_trend.py | Port strategii Pine do wspólnego interfejsu, dodany 6 grudnia 2026 | Kandydat M15; ID: mean_reversion_trend_m15_v1. |

## Adaptery i zgodność wsteczna

- strategies/strategy_01_legacy_current.py jest adapterem badawczym strategii nr 1, a nie odrębną strategią. Jego strategy_number = 1; ID pozostają current_available_inputs_proxy_v1 (H1) i current_available_inputs_proxy_m15_v1 (M15).
- Pliki current.py, legacy_current.py, trend_pullback.py i mean_reversion_trend.py są wyłącznie cienkimi shimami importowymi dla zgodności ze starszymi importami. Nie zawierają drugiej kopii logiki. Nowy kod powinien importować moduły numerowane.
- Proxy nr 1 nie odtwarza pełnej oryginalnej logiki MTF: historycznych newsów, makro, Vision AI, FeatureWeights ani wszystkich historycznych danych order-flow/POC/S/R. Nie należy utożsamiać jego wyników z pełnym backtestem oryginału.
- Wariant M15 strategii nr 2 jest testem przenośności logiki H1 na niższy interwał, a nie osobną strategią.
- Model-cień Kalman/Supertrend z signal_engine.py pozostaje osobnym modelem porównawczym, nie jest kandydatem w tym katalogu i nie otrzymuje numeru strategii.

## Niezmienniki identyfikacji

- strategy_number jest stałym numerem katalogowym i ma być obecny w każdej implementacji strategii oraz adapterze reprezentującym daną strategię.
- Techniczne strategy_id pozostają bez zmian, aby nie łamać ledgerów, raportów, historii badań i zgodności wstecznej.
- Numeracja dotyczy niezależnych strategii, nie wersji, parametrów, interwałów ani adapterów.
- Nowa niezależna logika otrzymuje kolejny numer po potwierdzeniu pochodzenia i odrębności.
- Raporty porównawcze powinny pokazywać numer katalogowy, nazwę i techniczne strategy_id.
