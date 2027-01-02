# EMS-GPT Core — dokumentacja produkcyjna

Wersja kodu: **0.41.5**.

Szczegółowe reguły planowania, bilansu i SOC definiuje
[`PLANNER_CONTRACT.md`](PLANNER_CONTRACT.md). Historia zmian znajduje się w
[`CHANGELOG.md`](CHANGELOG.md). Pełny wykaz używanych encji zawiera
[`ENTITY_CATALOG.md`](ENTITY_CATALOG.md). Pliki w `docs/archive/` są materiałem
historycznym i nie stanowią specyfikacji.

## 1. Źródła prawdy

W razie sprzeczności obowiązuje kolejność:

1. `PLANNER_CONTRACT.md` — zachowanie planera i bramy bezpieczeństwa;
2. `DOCS.md` — architektura, integracje i odpowiedzialność encji;
3. testy regresyjne;
4. kod;
5. `CHANGELOG.md` — wyłącznie historia zmian;
6. `docs/archive/` — wyłącznie historia projektu.

Zmiana zachowania wymaga jednoczesnej aktualizacji kodu, testów i właściwego
dokumentu źródłowego.

## 2. Architektura

### Monitor zasobów (od 0.41.1)

Tylko do odczytu: `GET /api/performance?hours=1` (dozwolone 1, 6, 24, 48).
Zwraca `backend`, `latest` (timestamp w sekundach Unix, cpu_pct, rss_mib,
system_cpu_pct, system_ram_pct), `last_plan` (czas wall-clock, status,
finished_at), `points` (maksima próbek przedziału), zakres i częstotliwość.
Próbki w tle co 5 s, niezależne od dostępu do interfejsu i MariaDB.
CPU EMS liczony jako czas CPU procesu / czas monotoniczny; 100% oznacza
jeden rdzeń. RAM EMS to bieżące RSS procesu w MiB. CPU i RAM systemu
są wartościami widocznymi w /proc kontenera, nie limitami cgroup.
Brak pomiaru to null. Historia ma maks. 48 h, maks. 240 punktów wykresu
i jest ulotna (reset przy restarcie). Interfejs oznacza nieświeże dane.
Panel ma oddzielny skrypt startowy, niezależny od inicjalizacji pozostałych
widoków WebUI; odpytywanie względnego URL działa także przez Ingress.
Przy błędzie odczytu panel jawnie oznacza zachowane dane jako historyczne.
Zmiana nie wpływa na decyzje planera/PPD ani sterowania.

### Silnik planera (od 0.41.0)

Opcja dodatku `planner_optimizer_backend` domyślnie ma wartość `auto`.
Od 0.41.3 wybiera Cython V2 → Cython V1 → Python po sprawdzeniu importu,
ABI, fingerprintu źródeł, sygnatury i zgodności małego testu startowego.
`cython_v2` używa tej samej kolejności, `cython_v1` pomija V2, a `python`
pomija obie biblioteki natywne. Zmiana opcji wymaga restartu dodatku;
ustawienia runtime jej nie nadpisują. V2 używa gęstych tablic i kompaktowych
16-bitowych poprzedników; normalizacja, odtwarzanie i kontrakt są zgodne z
referencyjnym Pythonem. Nie zmieniono siatki SOC ani reguł ekonomicznych.

Log, diagnostyka i API wydajności pokazują rzeczywisty silnik
(`cython_v2`, `cython_v1`, `python`) i przyczynę wyboru. WebUI rozróżnia
obie wersje i ostrzega o fallbacku. Fallback działa wyłącznie przy starcie,
nie ponawia obliczeń po błędzie, nie połyka limitu czasu ani krytycznych
sygnałów natywnych. Obraz ARM64 buduje oba rozszerzenia w osobnym etapie;
runtime nie zawiera kompilatora. Brak zmian kontraktu, bazy i konfiguracji HA.
Generowanie V2 wymaga jawnego przeglądu przy zmianie źródeł solvera.
[Procedura migracji i testy](../experimental/cython_v2/MIGRATION.md).


- `app.py` — kompozycja usług i cykl życia procesu;
- `scheduler_service.py` — zegar, kolejność przebiegów i publikacja bieżących
  cen do Home Assistant;
- `ingestion_service.py` — import RCE, jedyny właściciel okien BUY/SELL,
  oraz prognozy PV i pogody;
- `planner_service.py` — transakcyjny planer energii i profil pompy ciepła; prognoza zużycia bazowego zawiera HP_DHW, a tylko zaplanowane HP_HEAT_DHW jest doliczane osobno do bilansu SOC.
- `HP_HEAT_DHW` korzysta z aktywnego profilu sezonowego. Profil może wymagać kwalifikacji według rzeczywistych odczytów temperatury ogrodowej.
- `ppd_service.py` — publikacja decyzji planera oraz niezależne okna PV→CWU/EV;
- `executor_service.py` — realizacja zatwierdzonych decyzji i ręcznych
  override'ów;
- `ha_gateway_service.py` — dostęp do API Home Assistant;
- `schema_service.py` i `database_service.py` — MariaDB i migracje;
- `observer_service.py` — okresowy audyt planu, wykonania i jakości danych w trybie `SHADOW_READ_ONLY`;
- `api_service.py` oraz `webui.html` — API i panel Ingress.

Usługi otrzymują zależności przez jawne adaptery. Aplikacja korzysta z osobnej
bazy MariaDB `ems_gpt` i nie odczytuje bazy rekordera Home Assistant.

### Jednoznaczni właściciele zapisu

| Dane | Właściciel zapisu | Pozostali konsumenci |
|---|---|---|
| `buy_window`, `sale_window`, `market_window` | Import RCE (`ingestion_service.py`) | planer waliduje; PPD i wykonawca odczytują |
| Prognozy, SOC, import/eksport baterii, przepływ PV do baterii i polityki planu | Planer (`planner_service.py`) | PPD i wykonawca odczytują |
| Podział wolnego PV na CWU/EV/eksport/ograniczenie, rekomendacja i decyzje procesów | PPD (`ppd_service.py`) | API i wykonawca odczytują |
| Polecenia i stan wykonania | Wykonawca (`executor_service.py`) | PPD i diagnostyka odczytują |

Od 0.40.56 planer przekazuje prognozy domu/HP/PV do metody
`ensure_buy_window_capacity`. Metoda przygotowuje uprawnienia BUY w jednej
transakcji planera: dla rezerwy HP w nocy, przed SELL oraz dla odzyskiwania SOC
z neutralnych slotów o dowolnej porze. Zdarzenie
`buy_window_capacity_prepared` oznacza każdy raport źródłem
`NIGHT_HP_RESERVE`, `PRE_SELL_CAPACITY` albo `SOC_RESERVE_RECOVERY`; to samo
podsumowanie jest zapisywane w logu dodatku. Historyczne zdarzenia
`night_buy_capacity` nadal są odczytywane podczas sprzątania promocji SOC.
Audyt `morning_energy_coverage` oraz powód walidacji `MORNING_ENERGY_SHORTFALL`
ujawniają pozostały deficyt poranka; nie oznaczają go jako pełnego pokrycia `OK`.

PPD wylicza wolną nadwyżkę z prognozy PV, obciążenia bazowego i HP oraz
przepływu PV do baterii. Nie używa poprzednich przydziałów PPD jako wejścia.
Planer nie publikuje kolumn końcowego podziału PV ani rekomendacji; po atomowej
publikacji planu PPD wykonuje własny przebieg. Wykonawca wymaga decyzji
powiązanych z aktualnym `plan_run_id`, więc decyzje z poprzedniego planu nie
autoryzują nowego planu.

Zapisy importu RCE, prognoz PV/pogody i uczenia obciążenia używają wspólnej
blokady ciężkich zadań wraz z planerem i PPD. Replan nie może czytać
częściowo odświeżonego wejścia.

### Kontrola działania

Diagnostyka sprawdza bilans AC każdego otwartego slotu (w tym obciążenie HP),
SOC wymagany przez kontrakt oraz istotny pobór z sieci, którego plan nie
przewidział jako zakupu. `/api/status` udostępnia bilans aktywnego slotu,
łącznie z obciążeniem HP i pozostałym poborem z sieci. Endpoint `/api/plan`
honoruje jawny parametr `limit`.

Endpoint tylko-do-odczytu `/api/executor-diagnostics` służy do analizy BUY
w zakresie do 48 godzin. Wymaga parametrów `from` i `to` w lokalnym czasie HA
(`YYYY-MM-DDTHH:MM:SS` bez przesunięcia strefy). `limit` jest ograniczony do
96 slotów, a `offset` pozwala pobrać kolejną stronę. Każdy wiersz zestawia
opublikowany `soc_charge_target_pct` (oraz wartość zgodnościową
`soc_target_pct`), planowany import i ładowanie, decyzję PPD, zapis wykonania,
ostatnią komendę importu oraz jej wynik i target przekazany do TOU falownika.
Przykład: `/api/executor-diagnostics?from=2026-10-12T08:00:00&to=2026-10-14T08:00:00&limit=96&offset=0`; powtórz z `offset=96`, aby pobrać wcześniejsze sloty zakresu.

## 3. Encje Home Assistant i ich właściciele

Core nie tworzy helperów ani równoległych sensorów ceny. Aktualizuje tylko
istniejące encje wskazane poniżej.

| Dane | Jedyna encja zapisu | Zasada |
|---|---|---|
| Bieżąca cena zakupu | `input_number.ems_gpt_cena_zakupu_biezaca` | cena aktywnego slotu z `ems_gpt_slots` |
| Bieżąca cena sprzedaży | `input_number.ems_gpt_cena_sprzedazy_biezaca` | cena tego samego aktywnego slotu |

Obie ceny są wyprowadzane z tego samego slotu. Brak którejkolwiek ceny blokuje
oba zapisy. Zapisy HA są sekwencyjne; błąd jest raportowany i ponawiany przez
scheduler, ponieważ API HA nie oferuje transakcji dla dwóch helperów.

Zabronione jest tworzenie lub aktualizowanie przez Core:

- `sensor.gpt_ems_cena_zakupu` i `sensor.gpt_ems_cena_sprzedazy`;
- dawnych helperów `input_number.optymalizator_deye_*`;
- alternatywnego helpera ceny „początku slotu”.

Core odczytuje istniejącą telemetrię instalacji, między innymi SOC baterii,
temperaturę ogrodu, `weather.dom` i prognozy PV. Nazwy tych encji są częścią
konfiguracji integracji, a nie encjami tworzonymi przez Core.

SOC sześciu programów Deye oraz encja temperatury ogrodu mają jedno źródło
prawdy: opcje dodatku Supervisor. Nie są zapisywane w konfiguracji runtime
panelu aplikacji. Programy 1–5 mają bazowo 10%, a program 6 — 30%.

## 4. Pompa ciepła `HP_HEAT_DHW`

W zakładce **Konfiguracja** wybiera się aktywny profil pompy ciepła.
Każdy profil przechowuje własny tryb HP, warunek temperatury, liczbę
odczytów i godziny jej oceny, okna pracy, minimalny czas grzania na dobę,
minimalną długość cyklu oraz minimalną i maksymalną przerwę.

| Profil domyślny | Tryb | Okna ogrzewania | Dzienny cel | Temperatura |
|---|---|---|---|---|
| Wiosna / jesień | Heat+DHW | 07:00–19:00, przy niedoborze do 20:00 | 10 h | 3 odczyty poniżej 10°C w 19:00–06:00 |
| Zima | Heat+DHW | 00:00–24:00 | 24 h | Kwalifikacja wyłączona |
| Lato | DHW only | Brak | 0 h | Kwalifikacja wyłączona |

Domyślnie aktywny jest profil wiosna/jesień. Wcześniej zapisane ustawienia
progu i długości pracy/przerw stają się jego wartościami początkowymi.
Sezon przełącza się w panelu. Zapis zmienionego profilu jest wykrywany przez
monitor replanu i stosowany przy następnym dopuszczonym przebiegu.

Godziny wpisuje się z dokładnością do 15 minut, np. `07:00-09:00,12:00-19:00`.
Okno może obejmować północ. `00:00-24:00` obejmuje całą dobę. Limity cykli
obowiązują w dostępnych oknach. Gdy celu nie da się zmieścić, planer zapisuje
najlepszy wykonalny harmonogram i liczbę brakujących godzin.

Kwalifikacja korzysta z zapisów rzeczywistej temperatury ogrodu ściśle
poniżej progu. W wyłączonych slotach wykonawca uruchamia dotychczasowy
skrypt DHW-only. Tryb Heat+DHW korzysta z dotychczasowego skryptu ON.
Pozostałe tryby ogrzewania są przekazywane do encji trybu Panasonica
przez wykonawcę z tej samej ścieżki, z istniejącymi bramami LIVE i dry-run.
Latem można wybrać `Cool+DHW`, ustawić okna oraz liczbę godzin chłodzenia.
W trybie z kwalifikacją temperaturową obowiązują odczyty powyżej progu.
Poza oknami chłodzenia wykonawca ustawia `DHW only`. Oddzielna prognoza
chłodzenia jest uwzględniana w planie SOC.

Harmonogram komfortu jest zapisywany osobno. Bilans energii korzysta
z tych samych slotów ogrzewania. Tryb `SELL` nie zatrzymuje pompy i blokuje
sprzedaż z baterii w slocie ogrzewania. Tryb HP wyrażony w harmonogramie
to zgoda na grzanie i wybór trybu pracy sterownika. Sprężarkę nadzoruje
sterownik pompy. Prognoza CWU pozostaje składnikiem bazowego zużycia domu.

## 5. Granica odpowiedzialności planer–PPD–executor

- Planer jest jedynym właścicielem rekomendacji `BATTERY_IMPORT`,
  `SELL_BAT` i `HP_HEAT_DHW`, ponieważ ich energia wpływa na bilans, SOC
  oraz target. PPD nie przelicza ich ekonomiki ani kwalifikacji.
- PPD publikuje zamrożoną rekomendację planera jako decyzję `AUTO`, a executor
  nakłada aktywny `FORCE_ON` albo `FORCE_OFF` i tworzy decyzję efektywną.
- Widok Procesy prezentuje osobno rekomendację, stan planowany, tryb sterowania,
  stan efektywny i ilościową energię planu; nie wolno nazywać rekomendacji
  planera stanem rzeczywiście przekazanym do urządzenia.
- Planer nigdy nie odczytuje tabeli decyzji PPD ani override'ów. Dla minionych
  slotów dnia zakłada wykonanie własnego wcześniej opublikowanego planu.
- Rzeczywiste wykonanie i ręczne odstępstwa są domeną tabel wykonania i
  analityki; nie wracają jako ukryte wejście kolejnego planu.
- `PV_CWU` oraz `PV_EV` są wyznaczane przez PPD po zamrożeniu planu. Planer
  może otworzyć ich wspólne kandydackie okno od następnego slotu po osiągnięciu 100% SOC,
  gdy istnieje istotna planowana nadwyżka PV, nawet poniżej progów uruchomienia
  odbiorników. Prognoza służy wyłącznie do wyznaczenia okna; osobne progi
  uruchomienia sprawdza wykonawca na podstawie rzeczywistego pomiaru.
  Rzeczywista praca zależy od świeżej telemetrii nadwyżki PV i
  automatyki wykonawczej. Wspólne okno zapobiega sytuacji EV=ALLOWED przy
  CWU=BLOCKED; wykonawca stosuje kolejność CWU → EV i histerezę;
  brak danych, SOC poniżej 100% albo zanik nadwyżki wymusza
  wyłączenie w trybie AUTO. Procesy nie są częścią load ani targetu.
- PPD publikuje `SELL_BAT` i `SELL_PV` na dwóch niezależnych osiach:
  polityka `ALLOWED/BLOCKED` oraz stan planowany/efektywny `ON/OFF`.
  `SELL_BAT` korzysta z dotychczasowych bezpiecznych
  skryptów baterii. `SELL_PV` opisuje wyłącznie sprzedaż pozostałej nadwyżki
  PV i nie tworzy polecenia rozładowania baterii.

Obowiązująca kolejność wykorzystania bieżącej produkcji to: najpierw load domu
(w tym HP), następnie ładowanie PV baterii do fizycznego maksimum 100%. Po
osiągnięciu 100% SOC PPD może dopuścić CWU, następnie EV. Pozostała nadwyżka
PV jest sprzedawana tylko przy cenie sprzedaży > 0 PLN/kWh; w przeciwnym razie
produkcja jest ograniczana. Executor bazuje na świeżej telemetrii i po włączeniu
CWU/EV uwzględnia ich pobór, przez co dalsze ładowanie baterii jest naturalnie
zmniejszone. Możliwy przychód ze sprzedaży nie może pominąć CWU ani EV.

Historyczne średnie końcowego SOC 7/14/28 dni są liczone niezależnie z pełnych,
rzeczywiście zamkniętych dób. Doba z brakiem lub `MISSING_OUTAGE` nie jest
próbką. Krótszy zakres odbudowy agregatów nie może ograniczać horyzontu 14/28.
Historyczny zakres 40–45% chroni przed zaniżaniem SOC. Gdy pierwsze okno BUY
nowej lokalnej doby zaczyna się o północy, cel poprzedniej doby jest rozliczany
na końcu tego ciągłego okna, aby nie wymuszać wcześniejszego droższego zakupu.
Do czasu BUY niezależny bilans bezpieczeństwa utrzymuje zapas na prognozowane
zużycie domu/HP do najbliższego PV/BUY. Wymagania są zaokrąglane w górę do
kroku SOC.

### AI Observer — audyt w tle

- Wbudowany Observer uruchamia się po przebiegu analityki, nie częściej niż co
  50 minut i wykonuje regułowe kontrole planu, wykonania oraz jakości telemetrii.
- Wyniki i sugestie są zapisywane w historii AI Observera i TODO. Observer
  pozostaje w trybie `SHADOW_READ_ONLY`: nie zmienia planu, PPD, wykonawcy,
  ustawień ani usług Home Assistant.
- Analiza obejmuje eksport przy cenie sprzedaży <= 0, import poza BUY
  (z pominięciem szumu < 0,050 kWh), błędy prognozy PV/zużycia, sloty HP poza
  oknem, SOC zamknięcia doby oraz zgodność planowanego SOC z wymaganym.
- Pojedynczy nietypowy slot nie uruchamia wniosku o systematycznym błędzie;
  wzorce prognozy są oceniane na zagregowanych dobach.
- TODO przechowuje zakres i liczbę analizowanych slotów, metrykę, wartość
  i próg, przykłady z `slot_start`, wniosek oraz zalecaną weryfikację.
- Zewnętrzny AI Agent, jego skrzynka API i Worker zostały usunięte. Wbudowany
  Observer oraz historyczne rekordy w bazie pozostają zachowane.

## 6. RCE i bieżące ceny

Import RCE zatwierdza dopiero kompletny zestaw ciągłych slotów. Brak ceny nie
jest zastępowany zerem. Moduł importu RCE jako jedyny wyznacza i zapisuje
`buy_window`, `sale_window` oraz odpowiadające im `market_window` dla
otwartego horyzontu. Planer tylko odczytuje i waliduje te wartości; nie może
ich ponownie wyliczać ani zapisywać. Po zatwierdzeniu ceny planowanie może
zakończyć się błędem bez usuwania poprawnie zaimportowanego RCE.

Scheduler odczytuje zakup i sprzedaż z jednego aktywnego rekordu
`ems_gpt_slots`, zaokrągla wartości do trzech miejsc i zapisuje je do dwóch
helperów wymienionych w sekcji 3.

Cena sprzedaży mniejsza lub równa zero bezwzględnie blokuje sprzedaż baterii.
Kontrola występuje przy tworzeniu okien, w optymalizacji i w walidacji przed
publikacją. Ujemna cena zakupu może pozostać poprawnym sygnałem ekonomicznym,
ale zakup nadal podlega ograniczeniom BUY, pojemności i targetu.

## 7. Publikacja planu i wykonanie

- plan jest publikowany atomowo dopiero po pełnej walidacji;
- aktualny rozpoczęty slot i sloty zamknięte nie są nadpisywane;
- timeout lub błąd pozostawia ostatni kompletny plan;
- ręczny i automatyczny replan korzystają z tej samej serializowanej ścieżki;
- executor pozostaje domyślnie wyłączony i wymaga osobnej decyzji operatora.

### Harmonogram replanu od 0.40.56

Pełny replan nie uruchamia się automatycznie w każdym kwadransie.

| Wyzwalacz | Działanie |
|---|---|
| Kompletny import RCE | Pełny plan dostępnego horyzontu |
| Slot przed początkiem ciągłego BUY/SELL | Replan w minutach 2–6 tego slotu, przed wejściem w okno |
| Koniec ciągłego BUY | Kontrola wykonanej energii baterii i SOC; replan przy niedoborze |
| Istotne odchylenie lub odzyskanie wejść | Replan zdarzeniowy |
| Neutralny slot lub wnętrze prawidłowo realizowanego BUY/SELL | Monitor i wykonawca, bez pełnej optymalizacji |

Monitor odczytuje dane co cykl, około minuty. SOC porównuje w czasie pomiaru
z interpolowanym SOC planu, z progiem 5 p.p. Zagrożenie rezerwy obejmuje SOC
poniżej minimum lub spadek poniżej minimum przy utrzymaniu aktualnej mocy
przez kolejny slot. Zmiana prognozy domu/PV w najbliższych 6 godzinach wymaga
jednocześnie co najmniej 1 kWh różnicy i 20% względem opublikowanej prognozy;
różnice liczone per slot wykrywają także przesunięcie energii w czasie.
Nowa kwalifikacja HP po trzecim odczycie poniżej progu, restart/powrót
telemetrii, brak przyszłego planu oraz błąd planera/PPD również wyzwalają replan.
Nie zmienia to ręcznego przeliczenia ani ścieżki po imporcie RCE.

Kontrola końca BUY porównuje energię ładowania baterii (bez poboru domu),
końcowy SOC i wymagany zapas energii. Niedobór co najmniej 0,25 kWh lub
2 p.p. końcowego SOC względem planu wymaga przeliczenia. Brak danych oznacza
`WAITING_TELEMETRY`; poprawne wykonanie oznacza `ON_PLAN`, nie potwierdzenie
niezmienności przyszłych prognoz. Monitor zachowuje oddzielny status prognoz.

Automatyczny replan publikuje najwyżej raz na slot. Dla zdarzeń poza granicami
okien odstęp od ostatniej publikacji wynosi co najmniej 15 minut; retry po
błędzie dodatkowo respektuje dotychczasowy backoff. Granice BUY/SELL mają
pierwszeństwo przed tym odstępem. Warunkiem jest telemetria i gotowe RCE;
nie obowiązuje dawna całogodzinna blokada replanu 00:00–00:59.
Minutowy executor nadal realizuje polecenia, limity SOC i zabezpieczenia.

`/api/status` udostępnia `replan_monitor` z przyczynami i odchyleniami.
Zdarzenie `event_replan_started` zapisuje powód przeliczenia,
`buy_window_completion_check` wynik kontroli końca BUY, a istniejące
`slot_replan_completed` zachowuje nazwę dla kompatybilności i zawiera
`trigger_reasons`. Bazowe prognozy są odczytywane z opublikowanych rekordów
etapowych, więc restart nie zeruje punktu porównania.

### Kolejność komend wykonawcy

Komendy OFF kończą się przed uruchomieniem ON. Dispatch wywołuje nazwaną usługę
`script.<nazwa>`, aby czekać na zakończenie sekwencji. `SELL_BAT OFF` nie ustawia
źródła TOU na `Disabled`, gdy globalne ładowanie baterii z sieci jest włączone.
Błąd bateryjnej komendy OFF blokuje nowe bateryjne ON w tym przebiegu.

### Kontrola podtrzymania BUY (0.40.45)

Po dispatch wykonawca w każdym cyklu kontrolnym porównuje rzeczywiste ustawienia
Deye z nadal ważnym poleceniem `BATTERY_IMPORT ON`. Kontrola wymaga bieżącego,
opublikowanego planu i zgodnej wersji polecenia, aktywnego BUY bez SELL,
`BUY_ALLOWED`, dodatniej zaplanowanej energii zakupu, świeżej telemetrii
oraz SOC poniżej dynamicznego `soc_charge_target_pct` (alias `soc_target_pct`).
Obowiązuje aktualna decyzja PPD; aktywne ręczne OFF blokuje wznowienie.
Awaria planera/PPD, wygaśnięcie polecenia i koniec slotu również je blokują.

Jeżeli ustawienia odbiegają od polecenia, wykonawca ponownie ustawia target
wszystkich sześciu programów, ich źródło `Grid` i skrypt importu ON w zakresie
wymaganym przez rozbieżność. Po zapisie odczytuje ustawienia ponownie.
Zdarzenie `battery_import_reconciled` zawiera stan przed/po i `confirmed`;
potwierdzenie dotyczy rejestrów, nie energii faktycznie pobranej z sieci.
Brak potwierdzenia lub błąd zapisu jest rejestrowany i podlega ponownej kontroli
w następnym cyklu, jeśli zakup pozostaje dozwolony.

Ochrona SOC zatrzymuje import synchronicznym skryptem OFF i wyłącza `Grid`
we wszystkich programach. `battery_soc_guard_applied` zapisuje odczyt SOC,
target importu, planowany SOC końca slotu oraz przyczynę zatrzymania.
Brak odczytu SOC nie jest traktowany jako osiągnięcie targetu. W tym samym
przebiegu po zadziałaniu ochrony nie następuje automatyczne wznowienie.

## 8. Panel

Panel Ingress pokazuje stan modułów, plan, wykonanie, agregaty godzinowe i
dobowe, analitykę, sugestie oraz diagnostykę. Wybór widocznych kolumn jest
lokalnym ustawieniem przeglądarki i nie zmienia danych ani algorytmu.

## 9. Procedura wydania

Przed scaleniem i publikacją wymagane są:

1. zgodność dokumentacji, kodu i testów;
2. pełny zestaw testów automatycznych;
3. kontrola `git diff --check`;
4. wyszukanie starych i zduplikowanych nazw encji poza archiwum;
5. potwierdzenie wersji w `app.py`, `config.yaml`, README i changelogu;
6. jawna zgoda operatora na publikację.

Zmiana wersji w plikach nie oznacza publikacji. Dopiero scalone wydanie w
repozytorium jest dostępne dla Home Assistant.



## Zakupy i prognoza zużycia w 0.40.31

Wymagane SOC (`soc_required_pct`) wynika z bilansu i rezerw. Opcjonalne sufity
optymalizacji pozwalają przenieść droższy późniejszy zakup do tańszego BUY.
Nie są one targetami wykonawcy. `soc_charge_target_pct` i `soc_target_pct`
zawierają wspólny najwyższy target wybranego ciągłego zakupu, od jego pierwszego
slotu. Ograniczenia BUY/SELL, pojemności, mocy, rezerw i celów dobowych obowiązują
we wszystkich porównywanych wariantach. Zdarzenie `economic_buy_targets`
rozdziela opcjonalne sufity, targety wykonawcze oraz wymagane cele terminowe.

W widoku prognozy zużycia rekordy są wyświetlane od najnowszego. Wykres i
metryki korzystają z chronologicznego zbioru danych; odwrócenie listy jest
wykonywane na kopii i nie zmienia osi wykresu.


Kontrola `VOLUNTARY_GRID_LOAD_WITHOUT_SALE` w 0.40.31 odróżnia pobór domu
podczas rzeczywistego ładowania BUY od dobrowolnego importu bez ładowania.
Ładowanie wymaga przekroczenia `planned_flow_threshold_kwh`; optymalizator
oraz końcowe kontrole stosują ten sam próg. Limit importu obejmuje dom i baterię.

### Prognoza dom/CWU/CO — 0.40.46

Szczegółowy kontrakt: `PLANNER_CONTRACT.md`, sekcja prognozy składników.
Diagnostyka odczytu: `GET /api/consumption-forecast?limit=96` (maks. 500).
Każdy rekord pokazuje partię, wersję modelu, czas uczenia, składniki kWh,
profil CO, liczbę próbek, status i dowody/fallback. Zdarzenia
`component_consumption_forecast` i `planner_consumption_batch` wiążą model
z przebiegiem planera. Aktualizacja wejść i partii odbywa się w jednej transakcji.

Przy aktualizacji ceny RCE w tym samym kwadransie nowy horyzont wymusza nową
partię. Zwykłe kolejne cykle schedulera w tym samym slocie nie przeliczają jej.

### CO 24/7 — 0.41.15

`COMPONENT_LOAD_V12` wykrywa skonfigurowany całodobowy profil grzewczy
(24 h, 00:00–24:00), nie zakłada całodobowej pracy sprężarki. W tej gałęzi
`CONTINUOUS_CO_6H_24H_V1` bierze rzeczywistą energię CO, także poprawne zera
podczas modulacji/CWU, z zamkniętych i dostępnych przed wystawieniem slotów. Akceptuje kanoniczne flagi 1 oraz tekstowe `"1"` z MariaDB, odrzucając 0, NULL i nieznane wartości.
Wymaga pokrycia 22/24 (6 h) i 87/96 (24 h) oraz świeżości do 30 min.
Średnia 6 h przechodzi liniowo w średnią 24 h przez pierwsze 12 h horyzontu.
Nie jest to prognoza pogody ani kalibracja termiczna budynku. Dowody partii
zawierają `heat_forecast_source`, `continuous_heat` (liczniki, średnie,
czas i stan), a zdarzenie `planner_consumption_batch` wskazuje użyty model.
Planer energii zaczyna od następnego kwadransa, ale sprawdza aktualność partii względem bieżącego kwadransa wystawienia. Czas wyprzedzenia liczony jest od wystawienia. Wszystkie wybrane sloty muszą mieć ten sam batch_id, wersję i generated_at. Przy braku spójnego kontekstu lub partii bieżącego kwadransa stosuje się stary fallback.
Po zmianie profilu w tym samym kwadransie partia zostaje przeliczona.
Model cykli w pracy przerywanej, CWU, chłodzenie i decyzje wykonawcze są bez zmian.

Porównanie historyczne: `benchmarks/continuous_co_backtest.sql` (tylko SELECT,
na własnej bazie, bez publikacji surowych pomiarów). Wystawienia co 6 h;
porównanie na wspólnych zaobserwowanych celach 0–6, 6–24 i 24–48 h,
z zamkniętymi 48 h horyzontami i odcięciem dostępności danych wejściowych.
Stary model jest rekonstrukcją referencyjną, nie archiwum rzeczywiście
wystawionych prognoz. Nakładające się horyzonty nie są niezależnymi pomiarami;
WAPE i MAE nie dowodzą oszczędności, wpływu na SOC ani przyczynowej poprawy
po wdrożeniu. Walidację produkcyjną prowadzić na nowych zapisanych prognozach.

Opcjonalny, wycofany klucz `agent_api_token` jest akceptowany wyłącznie przez
schemat Supervisora dla starych instalacji, a `load_options` nadal go usuwa.
Nie przywraca to agenta AI ani uwierzytelniania tokenem.

Weryfikacja produkcji 16.10.2026 przed zmianą: działa 0.40.45; baza, HA i
wykonawca LIVE są połączone. Program 5 SOC=10%, program 6 SOC=30%, oba
charging=Disabled, globalne grid charging=off. Są to potwierdzone stany
odczytu; same w sobie nie dowodzą pełnej historii wykonania przywracania.

Walidacja wydania: 420 testów Core (w tym 13 nowych testów modelu),
32 testy economic-shadow, test interfejsu prognozy zużycia, compileall i
`git diff --check`. Test integracyjny potwierdza wpływ pełnego cyklu CWU
na wymagany SOC przed uzupełnieniem oraz brak wpływu PV_CWU/PV_EV na prognozę.
Nie jest to jeszcze walidacja działania nowego modelu na produkcyjnej bazie.

### 0.40.47 — naprawa śladowych zakupów BUY

16.10 po aktualizacji do 0.40.46 potwierdzono w planie na 17.10: sloty
02:30–03:00 kupowały po 0,030612 kWh, mimo SOC 18–19% przy targecie 40%.
Przyczyną było zachowanie częściowych dodatnich przejść optymalizatora,
aby zasilać load z sieci i zachować zapas ładowania na później. Poprawka
ogranicza każdy wybrany zakup do pełnego dostępnego przejścia, zachowując
alternatywy OFF/rozładowanie dla wykonalności. Szczegóły i reprodukcja:
`PLANNER_CONTRACT.md`. Nie zmieniono produkcyjnego planu ani falownika.

### 0.40.48 — regresja po aktualizacji 0.40.47

Potwierdzono działającą aplikację, bazę i HA; błąd dotyczy planera:
`BUY_TARGET_UNREACHABLE_PRESERVED_PLAN`, 16.10.2026 21:45, 33,3% / 33,0%.
Źródło problemu: po wykluczeniu częściowych zakupów nie każda wartość
żądana na koniec okna jest osiągalna w siatce stanów SOC. Zachowany plan
0.40.46 nie zawiera naprawy śladowych zakupów, mimo uruchomionego 0.40.47.

Kandydat zachowuje target i pełny zakup, raportuje jawny niedobór celu oraz
wyłącza sprzedaż, a minima energetyczne i koniec doby pozostają obowiązkowe.
Test reprodukuje dane horyzontu od 17:15, SOC 67% i wynik 33,0% przy
niezmienionym celu 33,3%. Dodatkowe testy odrzucają obejście wymaganego SOC
oraz próbę zastosowania ścieżki ze sprzedażą baterii. Po instalacji konieczna
jest weryfikacja pełnego przeliczenia na produkcyjnej bazie; przygotowanie
lokalne nie usuwa aktualnego błędu produkcji.


## Ładowanie przed drogimi oknami SELL

Planer rozszerza sąsiednie okna BUY według prognozy zużycia i PV, aby osiągnąć wymagany SOC przed SELL. Jeśli fizyczna moc ładowania lub dostępne okna nie wystarczą, kandydat planu jest odrzucany, a poprzedni opublikowany plan pozostaje aktywny.


## Ochrona zakończonych slotów BUY

Przy rozszerzaniu BUY planer pomija sloty wcześniejsze niż bieżący slot oraz wszystkie sloty zarejestrowane jako wykonane. Nie zmienia uprawnień rynku w historii i może rozszerzać wyłącznie niezakończone sloty.


## Lokalny cutoff slotów

Cutoff z Home Assistant jest normalizowany do lokalnego `datetime` używanego przez sloty MariaDB przed porównaniem.


## Pomijanie istniejącego BUY

Rozszerzanie okna BUY dodaje wyłącznie sloty bez istniejącego uprawnienia BUY. Sąsiednie BUY pozostają częścią dostępnego okna i nie są ponownie zapisywane jako nowe.


## Odbudowa SOC w neutralnych slotach w 0.40.70

Gdy istniejące okna BUY nie zapewniają osiągalnej ścieżki nad skonfigurowanym
minimum SOC, przygotowanie planu rozszerza BUY o najtańsze dostępne sloty
NEUTRAL przed prognozowanym niedoborem, o dowolnej porze dnia. Gdy bieżący SOC
jest już poniżej minimum, odzyskiwanie zaczyna się od najbliższego
kwalifikującego się slotu. Horyzont prognozy pozostaje ciągły, wymagane minimum
SOC nie jest obniżane, a sloty SELL nie są nadpisywane. Przy kolejnym przebiegu planer cofa niepotrzebne sloty BUY dodane przez poprzednie odzyskiwanie, o ile od tego czasu nie odświeżono cen RCE.


## Ograniczenie rozszerzenia BUY w 0.40.72

Rozszerzanie neutralnych okien BUY kończy się, gdy symulowana ścieżka SOC
pozostaje nad skonfigurowanym minimum. Nie wolno promować kolejnych slotów
wyłącznie z powodu różnicy między początkowym SOC a zapotrzebowaniem całego
horyzontu, jeśli planowane wcześniejsze doładowanie usuwa prognozowany niedobór.


## Diagnostyka przebiegów planera (0.40.76)

Zakładka **Przebieg planera** pokazuje ostatnie 10 prób, zarówno opublikowanych,
jak i odrzuconych. Każdy krok ma numer, czas, status i rozwijane dowody.
`GET /api/planner-diagnostics?attempt_id=<UUID>` zwraca wybraną próbę,
pełne dane optymalizacji oraz niezależny harmonogram HP. Bez filtra zwraca
10 ostatnich prób. `missing_stages` wymienia nieukończone etapy; `complete`
nie jest dowodem ekonomicznej optymalności. Zmiana kosztu jest porównywalna
wyłącznie przy tych samych wejściach i wymaganiach. Dowody przechowywane są
7 dni w `ems_gpt_planner_traces`, niezależnie od rollbacku planu.
Parametry obejmują fizykę baterii, ceny, PV, load z HP, targety, minima,
terminy, ograniczenia zakupu i sprzedaży. Nie zapisuje się haseł ani tokenów.

Przed planowaniem energii osobna transakcja zapisuje `ems_gpt_hp_schedule`
dla bieżącego i przyszłych slotów. Ten harmonogram obejmuje decyzję CO+CWU
oraz dostępność bazowego CWU. HP_DHW nie ma osobnego polecenia wykonawczego:
OFF procesu HP_HEAT_DHW uruchamia dotychczasowy skrypt trybu DHW-only,
nie wyłącza zasilania pompy. Ogrzewanie ma pierwszeństwo nad sprzedażą.
Po błędzie planera/PPD wykonawca pobiera harmonogram komfortu, uwzględnia
ręczny override i nadal wymaga jawnie włączonego wykonawcy oraz jego mapy
skryptów. Brak harmonogramu wywołuje alarm i zachowuje stan pompy.
Błąd odświeżenia HP jest raportowany oddzielnie, a poprzedni zapis dla slotu
pozostaje dostępny. Zapis nie dowodzi fizycznego wykonania — sprawdza je
istniejąca telemetria wykonawcy. Niekompletne dane slotów/baza lub błąd
samego modułu HP nadal wymagają interwencji; nie są ukrywane jako sukces.


## Logika planera 0.40.77

Produkcja używa jednego modelu `planner_policy_service`: PRIMARY_BUY →
(wyłącznie po deficycie) NEUTRAL_CANDIDATES → NEUTRAL_SELECTED → weryfikacja
wykonania targetów. Cele SOC pozostają niezmienne między zwykłymi próbami.
Od 0.41.17 udowodniony nieosiągalny ekonomiczny cel dobowy może otrzymać
wykonalną wartość zastępczą, z zachowaniem pierwotnego celu i niedoboru w
audytach; minimum techniczne i pozostałe cele pozostają bez zmian. Targety importu wyznacza ekonomiczne rozwiązanie całego
horyzontu. Siatka SOC wynosi 0,1 p.p.; końcówki poniżej kwantu są techniczne.
Opcjonalna sprzedaż musi poprawiać wynik względem zachowania energii.

`ems_gpt_rce_windows` jest źródłem pierwotnych uprawnień, a `ems_gpt_slots`
pokazuje opublikowane uprawnienia wykonawcze. Migracja odtwarza brakujące
pierwotne flagi z cen, bez przejmowania starych rozszerzeń BUY. Każdy replan
zaczyna od tych pierwotnych flag. Widok Przebieg planera pokazuje odrzucony
PRIMARY_BUY i jego deficyt, listę kandydatów/wybranych NEUTRAL, przepływy
oraz wynik replay. Brak wykonalności zachowuje poprzedni plan energii;
niezależny harmonogram HP pozostaje aktywny.


Walidacja przygotowania 0.40.77: 474 testy Core, 32 testy economic-shadow,
kontrola JS interfejsu prognoz, compileall i git diff --check. Nowe regresje
obejmują pierwszeństwo pierwotnych BUY, tańsze wcześniejsze ładowanie,
czasową dostępność NEUTRAL, nienaruszanie SELL i celów SOC, odtworzenie
wykonania targetów, początkowy SOC poniżej minimum, brak dziedziczenia
promocji oraz zachowanie planu bez sprzedaży po błędzie etapu opcjonalnego.
Test z atrapatą kursora weryfikuje także parametry wszystkich zapytań
pełnego przebiegu i atomową publikację uprawnień BUY.

Dwa obliczeniowe scenariusze 48 h / 192 sloty przy siatce SOC 0,1 p.p.
zakończyły się w około 4,6 s (sam pierwotny BUY) i 42,5 s (deficyt,
rozszerzenie NEUTRAL i ocena sprzedaży) w środowisku przygotowania.
Nie jest to pomiar Raspberry Pi ani walidacja na produkcyjnej bazie HA.
Opcjonalna sprzedaż jest przerywana przed wyczerpaniem budżetu planowania,
aby pozostawić czas na publikację wcześniej zaakceptowanego wariantu
bez sprzedaży. Niepowodzenie obowiązkowego etapu zachowuje poprzedni plan.


## Naprawa publikacji 0.40.78

Potwierdzony w HA błąd MariaDB 1406 zatrzymywał 0.40.77 podczas zapisu
`soc_target_source`. Kolumna ma VARCHAR(16); kod pochodzenia wynosi teraz
`ECONOMIC` (8 znaków), a pełne pochodzenie zapisuje ślad diagnostyczny.
Test całego przebiegu sprawdza długość według deklaracji schematu z app.py.
Błąd został odtworzony przez ten test przed poprawką. Nie zmieniono schematu,
parametrów ekonomicznych, wymaganych SOC ani harmonogramów HP.


## 0.40.79 — kontrola pełnego zakupu niezależna od targetu przepływu

`horizon_charge_caps` wylicza kontrakt pełnego wolumenu z pozostałego load
z HP, PV i obowiązkowych SOC. `full_volume_soc_caps` jest jawnie przekazywany
we wszystkich obowiązkowych próbach i replay. Optymalizator nie może go
obniżyć, wyprowadzając target z własnego końcowego SOC. Etap diagnostyczny
BUY_VOLUME_CONTRACT zapisuje wektor oraz jego źródło. Wariant opcjonalnej
sprzedaży korzysta z pełnego fizycznego limitu importu/SOC i tego samego
limitu w swoim replay, aby zachować rzeczywiste, opłacalne cykle BUY/SELL.
Wymagania SOC i harmonogramy HP pozostają bez zmian.

Odtworzenie zapisanej próby 0.40.78 potwierdza usunięcie symbolicznych
zakupów przy zachowaniu wymagań SOC. Szczegółowe dane produkcyjne i wyniki
liczbowe pozostają w prywatnej diagnostyce instalacji. Zaostrzenie reguł
może zwiększyć koszt względem wcześniejszego wariantu naruszającego BUY-only;
nie oznacza to zmiany cen ani obniżenia wymaganych celów.


## 0.40.80 — klasyfikacja SELL i migracja źródłowych okien

Przyczyną odtworzonego braku wykonalności był zbyt szeroki chroniony SELL:
klasyfikator traktował każdy moment opłacalnej sprzedaży jako szczyt.
Uniemożliwiało to rozszerzenie o NEUTRAL przed niedoborem. Klasyfikacja
PEAKS_V2 wybiera faktyczne prominentne szczyty w czterogodzinnym sąsiedztwie
oraz ich przyległe otoczenie w tolerancji ceny. Pozostałe sloty nie otrzymują
blokady SELL wyłącznie z powodu opłacalności sprzedaży.

`ems_gpt_rce_windows.algorithm_version` jest dodawane przez migrację
idempotentnie. Importer zapisuje aktualną wersję. Przed planowaniem wpisy
bez aktualnej wersji są odtwarzane z lokalnych cen. Ten proces nie używa
wcześniejszych promocji BUY jako źródła i nie czeka na sieciowy import RCE.
Minimalny SOC, cele dobowe, pełny wolumen oraz niezależność HP są zachowane.
Regresje weryfikują wykonalność po zmianie klasyfikacji i migrację starych
wpisów; szczegółowe wejścia i pomiary instalacji nie są publikowane.

## Uzupełnienie od 0.40.81: wykonanie po błędzie przeliczenia

Awaria planera lub PPD nie unieważnia automatycznie wcześniej zatwierdzonego
planu. BATTERY_IMPORT może korzystać wyłącznie z opublikowanego i przyjętego
planu bieżącego slotu, z dodatnim planowanym zakupem, BUY_ALLOWED, BUY bez
SELL, poprawnym targetem SOC i świeżą telemetrią. FORCE_OFF ma pierwszeństwo.
FORCE_ON nie tworzy nowego uprawnienia do zakupu w tym trybie.

Polecenia PLAN_FALLBACK wygasają na końcu slotu. Autoryzacja jest powtarzana
przed wysłaniem ON i przy naprawie rejestrów; odczyt SOC z HA nadal chroni
przed przekroczeniem celu. Brak uprawnienia daje OFF zamiast arbitralnego
zakupu. Powtórne cykle nie duplikują aktywnego zamiaru, lecz dopuszczają
ponowienie po awarii lub zmianie blokady. Sprzedaż baterii i odbiory PV są
wyłączane, a niezależne harmonogramy HP_HEAT_DHW i HP_DHW pozostają zachowane.
Zdarzenia published_buy_fallback i published_buy_fallback_blocked pokazują
plan, decyzję i powód autoryzacji. Stan błędu planera pozostaje widoczny.


## Wspólna temperatura Core / HP (0.41.9 / 0.5.14)

Core jest jedynym producentem `ems_gpt_core_temperature_15`: klucz
`(entity_id, slot_start_utc)`, temperatura w °C, jawne źródło
`HA_RECORDER_TIME_WEIGHTED_V1`, czas rzeczywistej publikacji UTC.
Każdy zamknięty kwadrans to średnia ważona czasem stanu HA. Potrzebny
jest potwierdzony stan na lewym brzegu i poprawne stany w całym
`[start,end)`. Nie ma limitu wieku niezmiennej wartości. Nieznana,
niedostępna lub błędna jednostka pozostawia lukę; brak nie jest zerem.
Niezależny worker uruchamia się po restarcie i co 15 min, z 2-minutowym
buforem Recorder; maks. sześć godzin na cykl, rotacyjnie do siedmiu dni.
Nie pozoruje próbek minutowych ani nie modyfikuje zapisanych wartości.
Wyłączenie lub niedostępność workera nie blokuje kolektora/planera.
Core uzupełnia tylko NULL w istniejącym `actual_temperature_c` według
UTC; czas uzupełnienia jest osobny, aby nie zaliczać później odzyskanej
temperatury jako dostępnej podczas wcześniejszej publikacji planu.

**Bezpieczne przełączenie:** wgrać oba wydania z pustym
`shared_temperature_from_utc` (tryb dotychczasowy), potwierdzić tabelę
utworzoną przez Core i nadać istniejącemu kontu HP wyłącznie SELECT
na tę tabelę (przykład SQL w HP). W Core ustawić
`room_temperature_entity` na ten sam czujnik co `entities.room` HP,
a `garden_temperature_entity` na `entities.outdoor` HP (pomimo nazwy
opcji chodzi o źródło głównej temperatury zewnętrznej). Ustawić tę samą
**przyszłą pełną godzinę UTC** w obu `shared_temperature_from_utc`,
np. `2027-01-01T00:00:00Z`. Uruchomić oba dodatki przed tym momentem.
Nie zmieniać mapowania ani daty po aktywacji bez oddzielnej migracji.
Wcześniejsza historia pozostaje w starym formacie. Retencja Recorder
ogranicza odzysk utraconych danych po dłuższej awarii; nie ma to związku
z wiekiem niezmiennego stanu. Brak uprawnienia lub danych wspólnych
oznacza widoczną lukę w HP, nie przełączenie na niezależny czujnik.
Dane energetyczne, sterowanie, parametry i algorytm optymalizatora bez zmian.


### Wspólny panel temperatur
GET `/api/temperatures` (`CORE_TEMPERATURE_VIEW_V1`) odczytuje wyłącznie
kanoniczne kwadranse z ostatnich maksymalnie 24 godzin od aktywacji,
z 2-minutowym buforem Recorder. Wszystkie granice i czas publikacji
są UTC; w WebUI czas lokalny (Europe/Warsaw lub strefa aplikacji).
Status GAPS oznacza brak oczekiwanego rekordu, nie starą wartość
niezmiennego czujnika. UNAVAILABLE oznacza nieudany odczyt — wartości
i liczniki dostępności są nieznane, nie zero. Wiersze opóźnione
opublikowano ponad 15 minut po zamknięciu kwadransa; to ślad
opóźnionego zapisu, nie dowód przyczyny przerwy. Dane przed aktywacją
nie są zaliczane do wspólnego pokrycia. Panel pokazuje ostatnie
osiem kwadransów, API do 96. Brak ingerencji w odzyskiwanie i sterowanie.

## Odzysk celu dobowego i aktywne BUY (0.41.17)

Po odrzuceniu pełnego kontraktu planer oblicza optymistyczną górną granicę
SOC na każdym terminie (bez rozładowania, z dozwolonym PV, BUY oraz
wycenionymi NEUTRAL, ale nigdy zakupem w SELL). Jeżeli jest niższa od
ekonomicznego celu na tym terminie, ponownie rozwiązuje pełny horyzont z
najwyższą zweryfikowaną wartością w ograniczonym wyszukiwaniu na siatce 0,1 p.p. Jeżeli granica jest zbyt
optymistyczna, sprawdza górne wartości z bezpiecznego, zweryfikowanego planu,
najpierw dla wcześniejszego terminu. Nadal obowiązuje wspólny deadline
planera. Nie jest to dowód optimum ciągłego. Inne rodzaje błędów i nieudana
walidacja bezpieczeństwa pozostają błędami. Pierwotne cele nie są przepisywane
do historii ani konfiguracji. `DAILY_CLOSE_SOC_SHORTFALL` w śladzie i
validation_reason oraz `daily_close_soc_shortfall` po publikacji ujawniają
wartość żądaną, techniczne minimum, granicę, zatwierdzony SOC i różnicę.
Stan ostatniego opublikowanego przebiegu jest widoczny w WebUI i /api/status;
trwałe dowody są w śladzie i zdarzeniach.

Monitor `replan_monitor.active_buy_progress` sprawdza bieżący opublikowany BUY
z zaplanowanym ładowaniem co najmniej 0,25 kWh: od 5. minuty, przy świeżym
pomiarze DC, odchyleniu SOC >=1 p.p., mocy <50% średniej planowanej i
prognozowanym niedoborze >=0,25 kWh. Brak próbki i dojście do targetu nie
zgłaszają błędu. Zdarzenie jest emitowane raz na slot; replan zachowuje
dotychczasowe bramy i nie wydaje nowych poleceń bezpośrednio do falownika.


### Telemetria minutowa 0.41.19
Kolektor próbuje pobrać stany w każdej minucie UTC od 3. sekundy; nie nadrabia opuszczonych minut ani nie nadaje pomiarom wcześniejszego czasu. Zapis SQL odbywa się z trwałej kolejki FIFO w /data/telemetry-outbox.sqlite3, maksymalnie 1440 próbek. Przy pełnej kolejce lub błędzie odczytu widoczna jest awaria, bez domyślnych zer. Zamknięcie kwadransa czeka na zatwierdzenie związanych z nim oryginalnych próbek. Status gotowości używa wieku rzeczywistego zatwierdzonego pomiaru, nie czasu ponowionego zapisu. Brak świeżości blokuje normalne wykonanie; istniejąca ścieżka fail-safe pozostaje.
API /api/status: minute_collector (kolejka, stan, ostatnia próba i zatwierdzenie, ostatnie 60 minut), minute_recorder_recovery (24 h, szacunki i luki). Oddzielna tabela MariaDB ems_gpt_core_recorder_minute_shadow przechowuje maksymalnie 10080 szacunków z udokumentowanych stanów Recorder; nie są one zapisem live, nie są używane przez wykonawcę, planer ani rygorystyczne rozliczenie HP. Zapis INSERT-only, czasy UTC, jawne źródło i dowód JSON. Tabela tworzona przez niezależny worker, awaria DDL/SQL nie blokuje planera. Nie wymagamy nowych uprawnień HP. SQLite służy wyłącznie do awaryjnego przechowania oczekujących oryginalnych minut; ewentualne archiwum 0.41.18 jest przenoszone po 120 rekordów, lokalna kopia usuwana dopiero po potwierdzonym zapisie identycznych dowodów. Przy konflikcie pozostaje nietknięta i status sygnalizuje problem.

### Odzysk minutowy 0.41.20
Okno Recorder: 7 dni UTC (10080 minut, kończy się 5 minut przed bieżącą minutą). Odczyty telemetrii w siedmiu ograniczonych przedziałach dobowych; najwyżej jedna godzina historii HA co 5 minut, naprzemiennie nowe i starsze luki, z pominięciem oczekujących oryginalnych próbek. Status zawiera osobne `coverage_24h`, `lookback_days` i granice okna. Zachowany limit 10080 rekordów archiwum (po zapełnieniu FULL, bez automatycznego kasowania). Nie zmienia rozliczeń live ani nie usuwa duplikatów.

### Historia źródeł temperatury (0.41.21)
Tabela `ems_gpt_core_temperature_source_history` jest własnością Core. Rejestruje
obserwację konfiguracji z czasem rzeczywistym i identyfikatorem obu encji;
restart bez zmiany nie dopisuje rekordu. HP otrzymuje wyłącznie SELECT.
Nie utożsamia się daty pierwszego pomiaru ani globalnego cutover z datą zmiany
konfiguracji. Historyczne przedziały można dodać wyłącznie na podstawie
udokumentowanej konfiguracji (źródło `AUDITED_CONFIG_V1`, niepusty dowód,
jawny koniec przedziału, rzeczywisty czas zapisu). Nie wolno zmieniać
znaczników dostępności pomiarów. Brak lub konflikt historii jest jawny i
wyklucza historyczny kontekst HP, nie blokuje kolektora ani planera Core.

### Dodatkowe temperatury pomieszczeń (0.41.22)
Opcja `additional_temperature_entities`: lista identyfikatorów encji sensor rozdzielonych przecinkiem (maks. 12), odrębna od salonu i ogrodu. Core zapisuje do istniejącej tabeli `ems_gpt_core_temperature_15` pełne zamknięte kwadranse; odzysk do 7 dni, bez zmiany mapowania salon/ogród ani planera. Nie rozszerzać uprawnień HP; HP tylko SELECT. Estymacje są oznaczone i nie kwalifikują się do ścisłej kalibracji stref.

### Priorytet odzysku temperatur (0.41.23)
Najnowsza godzina z lukami zawsze pierwsza; pozostały limit to cztery godziny
z ostatnich 96 h (rotacja od najnowszych) i jedna starsza (rotacja od najstarszych).
Wolna pula przechodzi do drugiej kolejki. Nadal maksymalnie sześć odczytów
godzinowych w cyklu 15 min i okno odzysku do 7 dni. Nie zmienia metod obliczeń,
proweniencji, znaczników dostępności, kwalifikacji ani sterowania.
