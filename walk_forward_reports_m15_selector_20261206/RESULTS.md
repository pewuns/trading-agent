# M15 Multi-Strategy + Sequential Selector

Wybór dla foldu używa wyłącznie wcześniejszych foldów OOS; bieżący fold nie wpływa na własny wybór.

| Instrument | Strategia | Sygnały | Transakcje | Expectancy R | PF | Dodatnie foldy | Max DD R | Koszty kompletne |
|---|---|---:|---:|---:|---:|---:|---:|---|
| EUR/USD | current_available_inputs_proxy_v1 | 21139 | 993 | -0.145 | 0.782 | 4/16 | 164.58 | False |
| EUR/USD | trend_pullback_v1 | 1030 | 524 | -0.070 | 0.885 | 6/16 | 49.93 | False |
| EUR/USD | mean_reversion_trend_m15_v1 | 3 | 3 | -0.395 | 0.408 | 0/2 | 1.18 | False |
| EUR/USD | SELECTOR_OOS | 0 | 0 | 0.000 | 0.000 | 0/0 | 0.00 | False |
| S&P500 | current_available_inputs_proxy_v1 | 18608 | 927 | -0.052 | 0.917 | 2/14 | 70.99 | False |
| S&P500 | trend_pullback_v1 | 903 | 455 | -0.027 | 0.956 | 6/14 | 30.74 | False |
| S&P500 | mean_reversion_trend_m15_v1 | 9 | 9 | 0.192 | 1.577 | 4/7 | 2.00 | False |
| S&P500 | SELECTOR_OOS | 0 | 0 | 0.000 | 0.000 | 0/0 | 0.00 | False |
| DAX | current_available_inputs_proxy_v1 | 18613 | 936 | -0.170 | 0.746 | 3/14 | 166.24 | False |
| DAX | trend_pullback_v1 | 878 | 475 | -0.060 | 0.902 | 4/14 | 38.76 | False |
| DAX | mean_reversion_trend_m15_v1 | 3 | 3 | -0.044 | 0.868 | 2/3 | 1.00 | False |
| DAX | SELECTOR_OOS | 0 | 0 | 0.000 | 0.000 | 0/0 | 0.00 | False |
| GOLD | current_available_inputs_proxy_v1 | 19869 | 968 | -0.102 | 0.840 | 2/15 | 108.82 | False |
| GOLD | trend_pullback_v1 | 1143 | 549 | -0.102 | 0.837 | 3/15 | 63.10 | False |
| GOLD | mean_reversion_trend_m15_v1 | 0 | 0 | 0.000 | 0.000 | 0/0 | 0.00 | False |
| GOLD | SELECTOR_OOS | 0 | 0 | 0.000 | 0.000 | 0/0 | 0.00 | False |
| BITCOIN | current_available_inputs_proxy_v1 | 34399 | 1610 | -0.186 | 0.721 | 3/26 | 305.63 | False |
| BITCOIN | trend_pullback_v1 | 2027 | 929 | -0.110 | 0.836 | 9/26 | 123.84 | False |
| BITCOIN | mean_reversion_trend_m15_v1 | 2 | 2 | -1.000 | 0.000 | 0/1 | 2.00 | False |
| BITCOIN | SELECTOR_OOS | 0 | 0 | 0.000 | 0.000 | 0/0 | 0.00 | False |
| ETHEREUM | current_available_inputs_proxy_v1 | 34278 | 1608 | -0.315 | 0.549 | 0/26 | 509.78 | False |
| ETHEREUM | trend_pullback_v1 | 2234 | 1002 | -0.299 | 0.584 | 3/26 | 301.21 | False |
| ETHEREUM | mean_reversion_trend_m15_v1 | 2 | 2 | -0.399 | 0.203 | 1/2 | 1.00 | False |
| ETHEREUM | SELECTOR_OOS | 0 | 0 | 0.000 | 0.000 | 0/0 | 0.00 | False |

## Decyzje selektora

- EUR/USD: NO_STRATEGY w 16/16 foldach; wybrana strategia w 0 foldach.
- S&P500: NO_STRATEGY w 14/14 foldach; wybrana strategia w 0 foldach.
- DAX: NO_STRATEGY w 14/14 foldach; wybrana strategia w 0 foldach.
- GOLD: NO_STRATEGY w 15/15 foldach; wybrana strategia w 0 foldach.
- BITCOIN: NO_STRATEGY w 26/26 foldach; wybrana strategia w 0 foldach.
- ETHEREUM: NO_STRATEGY w 26/26 foldach; wybrana strategia w 0 foldach.

## Ograniczenia

- Wymagany jest rzeczywisty wolumen z feedu. Jeśli go brak, domyślna strategia M15 nie generuje sygnałów; nie tworzymy syntetycznego wolumenu.
- XTB prowizja i finansowanie pochodzą z przyjętej tabeli; spread to proxy BID/ASK Dukascopy, a poślizg ma placeholder 0. Koszty pozostają niekompletne.
- Selector domyślnie wymaga kompletnych kosztów, co przy obecnym źródle powinno skutkować NO_STRATEGY. Nie obniżamy progu tylko po to, aby wybrać strategię.
- Wolumen pochodzi z pola Dukascopy (provider volume/tick-volume proxy), nie z rachunku ani wykresu XTB; skala dostawcy nie jest porównywalna z rzeczywistym wolumenem giełdowym.
- Wskaźniki są liczone na BID OHLC, zgodnie z bazą wykresu xStation; egzekucja pozostaje po ASK/BID zależnie od strony pozycji.
- Wspólny silnik stosuje 1% equity risk na transakcję, a nie Pine 10% notional exposure. Prowizja i finansowanie pochodzą z przyjętej tabeli XTB; nie odtwarzamy Pine 0.005% prowizji/1 tick slippage, ponieważ nie są to przyjęte koszty XTB.
- Current proxy i trend_pullback były wcześniej konfigurowane/testowane głównie na 1H; tutaj uruchomiono je na M15 bez skalowania okresów. Ich wyniki M15 są testem przenośności, nie zastępują wcześniejszego 1H benchmarku.
- Current proxy nadal nie ma historycznego news/macro/Vision AI, FeatureWeights i pełnych wejść S/R; confidence jest normalizowane do dostępnych cech.
- Wyniki kandydatów to niezależne symulacje per instrument; brak wspólnego kapitału/limitu korelacji.
- Strategia Pine miała warunek EOD `not inSession`, który zamykałby pozycję również w przerwie między sesjami. Port używa zamknięcia po ostatnim oknie, nie powiela tego błędu.
- Oryginalny Pine wysyła dwa `strategy.exit` dla tej samej pozycji bez jawnego qty na TP2; port jawnie modeluje zamierzony podział 50% TP1/50% TP2, nie niejednoznaczny mechanizm rezerwacji zleceń TradingView.
- TP1 realizuje 50%; dopiero od kolejnej świecy oceniany jest TP2, aby nie zakładać nieznanej kolejności ruchu wewnątrz świecy. SL ma pierwszeństwo, jeśli SL i TP1 wystąpią w tym samym barze.
