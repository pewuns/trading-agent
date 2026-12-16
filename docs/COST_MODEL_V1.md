# Model kosztów transakcyjnych V1 — inwentaryzacja i wymagania

**Status:** `inventory_only_not_approved`  
**Data audytu:** 2026-12-16  
**Zakres:** 21 instrumentów z katalogu `MARKETS`; strategia nr 4 `mtf_confluence_v2`.

## 1. Wniosek z audytu obecnego repozytorium

Agent jest obecnie systemem analizy rynku i publikowania sygnałów. README jawnie stwierdza, że projekt nie składa zleceń u brokera. Dane OHLCV pochodzą z Yahoo Finance, Twelve Data (forex) i CryptoCompare (krypto). Żadne z tych źródeł nie jest skonfigurowanym źródłem wykonywalnych kwotowań BID/ASK ani potwierdzonym harmonogramem opłat rachunku użytkownika.

W aktualnym `MARKETS` nie ma:
- brokera/venue ani symbolu instrumentu wykonywanego;
- typu produktu (spot, CFD, futures, akcja cash, perpetual);
- waluty rachunku i waluty kwotowania instrumentu;
- mnożnika kontraktu, tick size/value, minimalnej wielkości i zasad zaokrąglania;
- rzeczywistych BID/ASK z miejsca wykonania;
- tabeli prowizji i opłat finansowania/pożyczki;
- wiarygodnego modelu poślizgu opartego o egzekucję.

W konsekwencji nie da się obecnie wyliczyć prawdziwego kosztu dla żadnego z 21 instrumentów. Nie wolno zastępować braków spreadem z ATR, spreadem proxy, zerową prowizją, zerowym slippage ani domyślną konwersją FX. Takie liczby dawałyby fałszywą precyzję.

## 2. Inwentarz per instrument

Plik `risk/cost_model_v1.json` zawiera dokładnie wszystkie 21 instrumentów z `MARKETS`, symbol źródła danych i pola wymagane do przyszłego modelu. Każdy rekord ma status `blocked`, a nieznane wartości są jawnie `null`.

Symbol w `market_data_symbol` jest wyłącznie symbolem feedu analitycznego. **Nie jest** deklaracją symbolu u brokera ani kontraktu możliwego do wykonania. Nie zakładamy, że np. indeks DAX oznacza konkretny CFD lub futures, ani że GOLD/OIL WTI są tym samym produktem co kontrakty futures z feedu.

## 3. Kontrakt kosztów

Wszystkie wartości cenowe mają być wyrażone jako koszt round-trip w jednostkach ceny dla jednej jednostki instrumentu wykonywanego, przed konwersją do waluty rachunku:

- `spread_round_trip_price_units`: rzeczywisty koszt wejścia i wyjścia wynikający z BID/ASK dla odpowiedniej strony i wielkości; źródło musi odpowiadać venue.
- `commission_round_trip_price_units`: prowizje wejścia i wyjścia oraz minimalne opłaty, przeliczone przez wielkość pozycji, mnożnik kontraktu i cenę na jednostki ceny.
- `slippage_round_trip_price_units`: konserwatywny szacunek wejścia i wyjścia z danych wykonawczych/paper fills dla tego samego venue, instrumentu, pory i wielkości. OHLCV nie wystarcza do jego walidacji.
- `financing_horizon_price_units`: koszt dla maksymalnego horyzontu 48 zamkniętych świec M15 (12 godzin), uwzględniający rzeczywiste rollover, weekend, funding perpetual albo stock borrow — zależnie od typu produktu. Jeśli produkt nie ma takiej opłaty, musi to wynikać z dokumentacji konkretnego produktu, a nie z założenia.
- `fx_to_account_currency`: punktowa konwersja waluty kwotowania do waluty rachunku, z nazwanym źródłem i timestampem. Nie wolno domyślnie przyjmować 1.0.

Wymagane są również: venue, execution symbol, account/quote currency, contract multiplier, źródło opłaty/spreadu, czas obserwacji i termin ważności danych. Dla kosztu zmiennego należy zapisać metodę agregacji (np. konserwatywny percentyl z obserwacji w określonym oknie), próbę i jej liczebność, nie tylko pojedynczą wartość.

## 4. Walidacja i zatwierdzenie

Rekord może zmienić status na `verified` dopiero po:
1. potwierdzeniu instrumentu i specyfikacji kontraktu w dokumentacji brokera/venue;
2. zebraniu rzeczywistych BID/ASK w godzinach handlu, w tym w warunkach typowych i gorszej płynności;
3. przeliczeniu pełnej prowizji round-trip z uwzględnieniem minimum, mnożnika i wielkości;
4. oszacowaniu poślizgu na niezależnych obserwacjach paper/demo execution;
5. sprawdzeniu finansowania dla horyzontu i możliwych rollover/weekend;
6. zweryfikowaniu FX conversion do waluty rachunku;
7. określeniu `observed_at`, `valid_until`, pochodzenia i wersji taryfy;
8. zatwierdzeniu ręcznym oraz testach granicznych net RR.

Wartości wygasłe, niekompletne, niezgodne walutowo lub pozbawione proweniencji muszą blokować strategię nr 4. Nie wolno automatycznie promować danych z `estimated` do `verified`.

## 5. Rynki wymagają różnych modeli

- **Indeksy:** trzeba wybrać konkretny produkt (CFD, futures lub inny); indeks cash z Yahoo nie określa mnożnika ani opłat.
- **Forex:** prowizja może być per lot/strona, spread zależy od pary i sesji, finansowanie zależy od kierunku i rollover; quote currency różni się między parami.
- **Złoto i ropa:** należy rozstrzygnąć CFD vs futures, kontrakt, tick value, mnożnik, expiry/roll oraz ewentualne koszty overnight.
- **Krypto:** trzeba rozstrzygnąć spot vs perpetual, venue, maker/taker, funding i walutę rozliczenia.
- **Akcje:** trzeba określić cash vs CFD, prowizję/minimum, opłaty giełdowe, short borrow oraz walutę rachunku.

Jedna globalna wartość spreadu/prowizji dla całej klasy aktywów jest niewystarczająca.

## 6. Bezpieczeństwo wdrożenia

Ten manifest jest na razie inwentarzem i nie jest podłączony do decyzji runtime. Nie zmienia strategii nr 1, przypisań instrumentów, workflow ani harmonogramu. Strategia nr 4 pozostaje nieprzypisana produkcyjnie i jej obecny gate kosztowy nadal działa fail-closed.

Nie uruchamiać shadow-forward strategii nr 4 z kosztami oznaczonymi jako zero, proxy lub niezweryfikowane. Po uzupełnieniu specyfikacji konkretnego brokera należy dodać osobny adapter kosztów, testy jednostkowe i testy świeżości/FX, a dopiero później uruchomić shadow-forward.
