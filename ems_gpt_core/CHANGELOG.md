## 0.41.23

- Odzysk temperatur: najnowsza godzina, cztery godziny z ostatnich 96 h oraz jedna starsza z rotacją i wykorzystaniem wolnego limitu. Nadal maksymalnie sześć zapytań co 15 min i okno 7 dni; bez zmian kwalifikacji, źródeł, SQL, planera ani sterowania.

## 0.41.22

- Wspólny kolektor opcjonalnych temperatur pomieszczeń: jawna lista encji, pełne zamknięte kwadranse UTC, 7 dni odzysku bez nadpisywania. Planer i mapowanie salon/ogród pozostają bez zmian.

## 0.41.21

- Append-only historia przypisania czujników temperatury Core, bez antydatowania i bez wpływu na planer.

## 0.41.20

- Odzysk Recorder w MariaDB obejmuje 7 dni UTC, z buforem 5 minut; jedna godzina historii na przebieg, naprzemiennie ostatnia doba i starsze luki. Zachowany limit archiwum, INSERT-only oraz oddzielne pokrycie 24 h i 7 dni.
- Bez zmian kolektora live, danych historycznych, solvera, sterowania lub progów rozliczeń. Duplikaty pozostają dowodami, nie są automatycznie usuwane.

## 0.41.19

- Archiwum szacunków Recorder wyłącznie w dedykowanej tabeli MariaDB `ems_gpt_core_recorder_minute_shadow`, INSERT-only. SQLite pozostaje lokalną awaryjną kolejką rzeczywistych pomiarów.
- Migracja ewentualnego lokalnego archiwum 0.41.18 partiami, z potwierdzeniem identycznych dowodów w SQL przed usunięciem lokalnej kopii. Brak archiwum/awaria SQL nie blokuje startu planera ani kolektora.
- Odrębne dowody shadow, bez zasilania planera, sterowania lub ścisłego rozliczenia HP (15/15). Bez nowych uprawnień HP; Core tworzy tabelę w ramach dotychczasowych uprawnień.

## 0.41.18

- Niezależny od planera kolektor: próba na każdej minucie UTC, od 3 s, bez dryfu i bez wstecznego datowania. Trwała kolejka SQLite (/data, 1440 prób) i osobny zapis SQL z ponowieniem oraz deduplikacją; zamknięcie kwadransa czeka na jego rzeczywiste próbki.
- Kontrola świeżości przed planowaniem i wykonaniem (maksymalnie 90 s lub dotychczasowy niższy próg). Monitor ciągłości w API statusu.
- Odzysk z Recorder w oddzielnym lokalnym archiwum shadow (24 h, maks. 10080 rekordów), bez publikowania szacunków jako live. Bez zmian schematu MariaDB, progów HP i solvera.

## 0.41.17

- Najpierw plan z pełnymi celami SOC. Wyłącznie po fizycznej niewykonalności i dowodzie, że optymistyczne maksimum jest niższe od konkretnego ekonomicznego celu dobowego, weryfikowana jest najwyższa zweryfikowana wartość w ograniczonym wyszukiwaniu na siatce SOC 0,1 p.p. Nie obniża to rezerwy technicznej, nie otwiera SELL do zakupu i nie osłabia pozostałych osiągalnych celów.
- Opublikowany plan zachowuje jawny niedobór względem pierwotnego celu (`DAILY_CLOSE_SOC_SHORTFALL`, dowody śladu i zdarzenie SQL); WebUI wyświetla ostrzeżenie.
- Monitor aktywnego BUY od 5. minuty: świeża rzeczywista moc DC, odchylenie SOC i prognozowany niedobór, zdarzenie `active_buy_charge_shortfall` i istniejące ograniczenie częstotliwości replanu. Bez dodatkowych poleceń wykonawcy.
- Bez zmian natywnego solvera, fingerprintu, SQL, uprawnień, ustawień HASS i logiki HP/PPD.

## 0.41.16

- Przy zamykaniu kwadransa (także po przerwie HA) zachowujemy wejścia prognozy z dokładnie tej zaakceptowanej partii planu, do której odwołuje się slot. Odświeżenia PV i zużycia pozostają roboczymi danymi otwartych slotów, a nie dowodem historycznym.
- Bez wybierania nowszego planu, imputacji pomiarów, zmian zamkniętej historii, schematu SQL, PPD, sterowania lub fingerprintu planera. Niekompletne i nieprawidłowo opublikowane plany nadal podlegają kontroli HP.

## 0.41.15

- Rozdzielono chwilę wystawienia partii CO 24/7 (bieżący kwadrans) od początku horyzontu planera energii (następny kwadrans). Planer używa poprawnej partii V12 bez zmiany definicji horyzontu ani cofania odcięcia dostępności pomiarów.
- Kontrola spójności partii wszystkich wybranych slotów (batch_id, wersja, generated_at) przed użyciem; przy starej, przyszłej lub mieszanej partii zachowany fallback. Testy odwzorowują obie ścieżki planowania i pierwszy przyszły slot. Bez zmiany wzoru, progów, SQL, PPD i natywnego fingerprintu.

## 0.41.14

- `COMPONENT_LOAD_V12`: poprawka zgodności flagi `heat_pump_window` z rzeczywistym typem MariaDB (tekst `"1"` lub liczba `1`). Nieznane, puste i wyłączone flagi nadal nie kwalifikują pomiaru. Nowa wersja partii unieważnia fallback V11 w bieżącym kwadransie.
- Regresja na reprezentacji produkcyjnej, z kontrolą rzeczywistych zer i opóźnionego zapisu. Bez zmiany wzoru, progów, logiki planera/PPD, schematu SQL i natywnego fingerprintu.

## 0.41.13

- `COMPONENT_LOAD_V11`: niezależny model CO 24/7 `CONTINUOUS_CO_6H_24H_V1`. Średnie energii z 6 i 24 h, rzeczywiste zera, kontrola dostępności i pokrycia; bez wymogu zakończonych cykli. Łagodne przejście do średniej 24 h do horyzontu 12 h, także po północy.
- Przy braku wiarygodnego kontekstu zachowany dotychczasowy fallback mocy; jawna przyczyna w dowodach partii i `planner_consumption_batch`. Bez zmian profilu CO przerywanego, CWU, chłodzenia, PPD, harmonogramu HP, schematu SQL i natywnego fingerprintu.
- Regresje jakości, przyczynowości i integracji; powtarzalny SELECT do porównania historycznego w `benchmarks/continuous_co_backtest.sql`.

## 0.41.12

- Odzysk pojedynczego brakującego kwadransa temperatury ze średniej dwóch bezpośrednio sąsiadujących pomiarów Recorder; jawne oznaczenie szacunku. Bez zmian planera, silnika i sterowania.

## 0.41.11

- Remove shared temperature panel from Core WebUI only; canonical storage, recovery and read-only API remain unchanged.

## 0.41.10
- Jednolity panel wspólnych temperatur Core/HP: źródło, czas kwadransa i jego publikacji, pokrycie 24 h, osobne luki i opóźnione zapisy dla obu czujników.
- Nowy GET /api/temperatures, tylko SELECT z istniejącej tabeli. Brak uprawnień odróżniony od rzeczywistych luk; bez starych wartości udających aktualne.
- Bez zmian kolektora, odzysku, historii, prognoz, sterowania, schematu SQL i uprawnień.

## 0.41.9
- Wspólny, opcjonalny kontrakt temperatur salonu i zewnętrznej: jedna tabela UTC 15 min zarządzana przez Core, HP tylko SELECT.
- Średnia ważona czasem z potwierdzonego stanu początkowego i zmian Recorder; bez limitu wieku stałej wartości, bez mostkowania unknown/unavailable.
- Niezależny odzysk do 7 dni w ograniczonych partiach. Zachowanie minutowej telemetrii technicznej, historycznych pomiarów i prognoz.
- Jawna data aktywacji na pełnej godzinie UTC; stary tryb pozostaje domyślny do uzgodnionego przełączenia obu aplikacji.

## 0.41.8
- Read seven committed slot fields after publication, record bounded digest and row projection for independent HP audit.
- Display latest published selection, runtime provenance and captured rows in planner diagnostics WebUI.
- Diagnostic only: no change to dispatch, PPD, schema or control; SELECT failure does not invalidate a committed plan.

## 0.41.7 — identyfikacja opublikowanej próby optymalizacji

- Ślad JSON v1 zawiera opcjonalny znacznik wybranego wyniku po zatwierdzeniu transakcji publikacji (sekwencja, etap, SHA-256 wejść i wyniku, liczba opublikowanych slotów).
- Identyfikacja według tożsamości obiektu solvera, bez zgadywania ostatniej lub najtańszej próby. Niejednoznaczność i częściowa publikacja oznaczają brak dowodu.
- Identyfikacja uruchomionego kodu Python i pliku wybranego solvera, wersji aplikacji i architektury. Bez poświadczeń i całej konfiguracji.
- Bez zmian algorytmu, kontraktów, PPD, sterowania, schematu SQL i fingerprintu Cythona; nie jest pełnym replayem ani dowodem oszczędności.

## 0.41.6 — kontrakt interwału prognozy HP

- Jawne stałe dla kwadransa 15 min i progu aktywności 0,02 kWh; bez zmiany
  semantyki 7/14/28 dni ani logiki planowania.
- Testy kontraktowe progów dokładnych, wag, braków, zera i scenariusza 24/7
  z baterią 15 kWh / 5 kW.
- Prognoza HP w aplikacji badawczej dostarcza 192 sloty kwartalne, zgodne
  z interwałem planera Core.

## 0.41.5 — kompletność telemetrii HP

- Brakujące i zbyt rzadkie próbki HP pozostają nieznane, a zmierzony odczyt
  zerowy pozostaje zerem.
- Przed oceną okien HP 60/120 min replan odczytuje ponownie surowe próbki z
  ostatnich 120 minut, również po wcześniejszym zamknięciu slotu.
- Dodano testy braków, opóźnień, częściowego pokrycia, rzeczywistego zera i
  współdziałania z odzyskiwaniem BUY #267.
- Replay HP 24/7, bateria 15 kWh / 5 kW: wykryto trigger 120-minutowy po
  odzyskaniu opóźnionych próbek; koszt i SOC w badanym przebiegu pozostały
  bez zmian.
- Bez zmian schematu bazy, fingerprintu planera i konfiguracji Home Assistant.

## 0.41.4 — kumulacja odchyleń ogrzewania HP

- Replan może uwzględnić skumulowany niedobór energii HP w kompletnych,
  kolejnych oknach 60 i 120 minut po publikacji planu. Braki i niepełne
  pomiary nie są liczone jako zero.
- Zachowano pełną kontrolę wykonania BUY z poprawki #267: opóźniona
  telemetria, ponowny odczyt danych i ochrona przed ponownym zakupem po replanie.
- Dodano regresje progów 60/120 min, ciągłości danych, SOC, zmian rynku
  oraz równoczesnych shortfall HP i BUY.
- Dwudniowy replay 24/7 HP, bateria 15 kWh / 5 kW, krok SOC 0,1 p.p.:
  koszt i końcowy SOC nie zmieniły się w badanej serii; dodatkowe replany
  wykryły utrzymujące się odchylenia HP. To wynik replayu, nie gwarancja
  oszczędności w innych warunkach.
- Bez zmian schematu bazy, fingerprintu planera i konfiguracji Home Assistant.

## 0.41.3 — Cython V2

- Gęsty, natywny kernel Cython V2 ogranicza alokacje i rozmiar poprzedników.
  Zachowuje algorytm, reguły SOC, PPD, ekonomię i kontrakt executora.
- Domyślna kolejność: V2 → V1 → Python, z weryfikacją startową; można
  wymusić V1 lub Python bez zmiany bazy danych.
- Kompilacja obu silników w obrazie ARM64; osobny etap kompilacji,
  kontrolowany fingerprint źródeł i zgodność wrappera z kernelem.
- WebUI i diagnostyka pokazują wersję silnika i przyczynę fallbacku.
- Walidacja ARM64: 108/108 identycznych wyników i checkpointów; 45,27 →
  6,76 s łącznego CPU (6,70×); maksymalny RSS 111,28 → 24,48 MiB (−78%).
  554 testy regresji referencyjnej i 554 z V2, po 400 porównań z Pythonem,
  zgodność anulowania, fallback i 1000 powtórzeń. [CI](https://github.com/olo257/ems-gpt-core/actions/runs/50571045082).
  Pomiary CPU i RSS dotyczą solvera/polityki w obrazie ARM64 w CI, nie całego
  cyklu oraz RAM kontenera na Raspberry Pi; nie dowodzą usunięcia wycieku.
- Brak zmian schematu bazy, danych HA i konfiguracji użytkownika.

## 0.41.2 — naprawa uruchamiania monitoringu WebUI

- Usunięto błąd automatycznego wstawiania średnika w JavaScript; monitor
  uruchamia się w niezależnym skrypcie i odpytuje API przez Ingress.
- Oznaczanie błędów HTTP i danych historycznych; czas planera z dokładnością
  do milisekundy. Zachowano historię CPU/RAM oraz wskazanie aktywnego silnika.
- Test regresji inicjalizacji i test HTTP dla czterech zakresów historii.
- Bez zmian algorytmu planera, PPD, executora, schematu bazy i konfiguracji HA.

## 0.41.1 — monitoring wydajności i status PPD

- WebUI pokazuje rzeczywiście wybrany silnik planera i przyczynę wyboru.
- Monitor mierzy CPU procesu (100% = jeden rdzeń), RAM RSS, widoczne w
  kontenerze CPU i RAM systemu oraz czas zakończonego przebiegu planera.
- Próbka co 5 s; historia w pamięci do 48 h (reset przy restarcie dodatku),
  wykresy 1/6/24/48 h, maksima w przedziałach. Bez zapisu w MariaDB.
- Naprawiono nadpisywanie statusu modułu PPD przez starszy status schedulera
  po wykonaniu ręcznego planera oraz raportowanie wyniku cyklu RCE.
  Reguły PPD, planowania, executor i wymagania SOC pozostają bez zmian.

## 0.41.0 — nowy silnik obliczeniowy planera (Cython ARM64)

- Zoptymalizowano referencyjny solver Python: dokładne ograniczanie siatki SOC,
  kompaktowy zapis poprzedników i grupowe operacje SQL planera (PR #268).
- Silnik Cython kompilowany natywnie w obrazie Alpine/CPython 3.13 dla ARM64,
  bez fast-math i FMA; bez zmiany ekonomiki, rozdzielczości SOC i reguł wykonania.
- Domyślne `planner_optimizer_backend: auto` włącza Cython po weryfikacji
  importu, ABI, fingerprintu źródeł, sygnatury i testu zgodności. W razie
  niezgodności używa Pythona; ustawienie `python` wymusza go po restarcie.
- Ślad diagnostyczny zapisuje wybrany silnik i przyczynę wyboru. Nie zmieniono
  schematu MariaDB ani obsługi błędów i limitu czasu faktycznych obliczeń.
- Benchmark natywny ARM64 (108 scenariuszy, magazyn 15 kWh / 5 kW):
  366,09 s → 39,00 s CPU (9,39×), identyczne plany i ekonomika. Regresja:
  540 testów z Cythonem i 539 z Pythonem (1 pominięty), 400 zgodnych
  porównań brzegowych. W wymagającym przypadku RAM 52,1 → 78,6 MiB.
  [Wyniki CI](https://github.com/olo257/ems-gpt-core/actions/runs/50501525404).
  Nie jest to pomiar na Raspberry Pi 5 ani pełnego przebiegu z MariaDB.

## 0.40.93 — ograniczona analiza podzbiorów GRID_FEED

- Po odrzuceniu grupy GRID_FEED planer może sprawdzić maksymalnie cztery
  podzbiory, z ponowną optymalizacją i weryfikacją kontraktu wykonawcy.
- Akceptacja wymaga ponownego potwierdzenia ceny, oszczędności w całym
  horyzoncie i zachowania co najmniej końcowego SOC planu bazowego.
- Zachowano budżet opcjonalnych obliczeń oraz plan bazowy w razie braku
  poprawnego wariantu. Dodano regresję i benchmark 15 kWh / 5 kW.

## 0.40.92 — koszt zakupów i zasilania z sieci

- Planer może przesunąć ładowanie do tańszego kwadransa NEUTRAL, jeśli
  po weryfikacji wykonania obniża to koszt i zachowuje końcowy SOC.
- Przy wykonalnym planie bazowym GRID_FEED wymaga oszczędności w całym
  horyzoncie bez obniżenia końcowego SOC.
- Ślad planera zapisuje porównanie kosztów dla decyzji ekonomicznych.

## 0.40.91 — prognoza ogrzewania i podsumowania zużycia

- Całodobowe ogrzewanie używa ostatnich pomiarów mocy lub historii, gdy
  bieżących pomiarów jest za mało. Prognoza nie powiela końca krótkiego cyklu.
- Duże odchylenie zużycia ogrzewania w zamkniętym kwadransie wyzwala replan.
- Sumy godzinowe i dobowe uwzględniają prognozę ogrzewania i chłodzenia.

## 0.40.90 — koszt energii z baterii w Planerze

- Nowa kolumna pokazuje koszt dostarczenia 1 kWh z baterii na początku
  kwadransa. Wycena uwzględnia energię z PV, zakupy i straty baterii.
- Wartości dla przyszłych slotów pojawiają się po pierwszym replanie.

[Historia wydań do 0.40.89](https://github.com/olo257/ems-gpt-core/blob/9de2cfb531c47e9bda1dc7d38225c663ca58507a/ems_gpt_core/CHANGELOG.md)
