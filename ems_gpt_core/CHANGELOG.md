## 0.40.89 — profile sezonowe HP i zasilanie domu tańszą energią z sieci

- Konfiguracja pozwala wybrać Wiosnę / jesień, Zimę lub Lato i ustawić tryb
  pompy, kwalifikację temperaturową, okna pracy, czas i przerwy. Zima ma
  domyślnie okno całodobowe, a Lato oferuje Cool+DHW oraz DHW only.
- Prognoza COMPONENT_LOAD_V9 oddziela chłodzenie od zużycia bazowego.
  Planer dolicza je w kwadransach wyznaczonych przez harmonogram pompy.
- GRID_FEED zachowuje energię w baterii, gdy sieć jest tańsza od oddania
  1 kWh z baterii. Wycena uwzględnia energię kupioną i PV oraz sprawność
  w obu kierunkach. Executor utrzymuje blokadę rozładowania w aktywnym
  kwadransie i przywraca bazowy SOC programu TOU po jego zakończeniu.

## 0.40.88 — HP_DHW z trwałych pomiarów slotów

- Prognoza używa zapisanej energii HP_DHW i jakości zamkniętego slotu, nawet
  gdy surowe rekordy telemetrii nie są już dostępne.
- Surowe próbki pozostają potrzebne do potwierdzania pełnych cykli; fallback
  z historii używa wyłącznie dodatnich, wiarygodnych pomiarów HP_DHW.
- Model COMPONENT_LOAD_V8 przelicza istniejące prognozy ponownie.

## 0.40.87 — niezależność prognoz od odbiorników PV

- PV_CWU i PV_EV nie są składnikami prognozy zużycia domu ani HP_DHW. Brak ich telemetrii nie blokuje próbek; ich energia nie jest dopisywana do prognozy bazowej.
- Wersja modelu COMPONENT_LOAD_V7 wymusza ponowne przeliczenie zapisanych prognoz.

## 0.40.86 — prognoza bazowego zużycia

- PV_CWU i PV_EV pozostają poza prognozą HP_DHW i bazowym celem zużycia. Brak telemetrii EV lub chłodzenia nie blokuje kwalifikacji pomiarów domu; gdy energii elastycznej nie można przypisać, nie tworzy ona osobnej prognozy.

## 0.40.85 — dostępność prognozy CWU

- Prognoza HP_DHW korzysta z pomiarów dostępnych w obwiedni slotów, także gdy dane nie tworzą pełnego cyklu.

## 0.40.84 — prognoza HP_DHW z zapisanych pomiarów

- Gdy historyczne pomiary HP_DHW są wiarygodne, lecz nie tworzą pełnego cyklu,
  prognoza korzysta z konserwatywnej obwiedni maksymalnego poboru w kwadransie.
- Fallback pozostaje niezależny od PV_CWU, zapisuje źródło i jest wersjonowany
  jako COMPONENT_LOAD_V6, aby po aktualizacji odtworzyć prognozy z historii.

## 0.40.83 — niezależna prognoza CWU pompy ciepła

- HP_DHW uczy się na podstawie własnych próbek mocy. Brak telemetrii PV_EV
  lub stan grzałki PV_CWU wpływają wyłącznie na kwalifikację próbek zużycia domu.
- EMS zapisuje prognozę CWU również bez oszacowania domu. Gdy brakuje
  składnika do obliczenia sumy, nadal może użyć wcześniejszej prognozy łącznej.
- Przy braku kompletnych odczytów domu w granicy 30 minut model może uzupełnić
  lukę z najbliższego kwadransa w granicy 120 minut. Diagnostyka zapisuje
  odległość i liczbę próbek.

## 0.40.82 — uzupełnianie brakujących prognoz zużycia

- Gdy dostępny jest jeden kompletny cykl CWU, jego zmierzony profil może
  uzupełnić brakującą prognozę przy wiarygodnych próbkach zużycia domu.
- Przy małej liczbie próbek można wykorzystać kompletne pomiary domu z dni
  8–30 z kwadransa oddalonego najwyżej o 30 minut. Zachowana prognoza
  tego samego slotu ma pierwszeństwo przed takim oszacowaniem.
- Diagnostyka zapisuje źródło profilu CWU i wszystkie sloty z brakującą
  prognozą zużycia. Harmonogram pompy ciepła jest zapisywany niezależnie.

## 0.40.81 — wykonanie zatwierdzonego BUY mimo błędu przeliczenia

- Błąd planera lub PPD nie pomija już ładowania z zatwierdzonego,
  opublikowanego planu bieżącego slotu. Polecenie PLAN_FALLBACK nie wymaga
  działającego PPD, ale wymaga BUY, braku SELL, planowanego zakupu,
  poprawnego targetu SOC, świeżej telemetrii i braku FORCE_OFF.
- Warunki są sprawdzane przy utworzeniu, przed wysłaniem i przy naprawie
  rejestrów falownika. Koniec slotu, osiągnięcie celu lub utrata uprawnienia
  powodują OFF. Ponowienie jest możliwe po ustąpieniu blokady lub błędzie komendy.
- Niezależne harmonogramy HP_HEAT_DHW i HP_DHW pozostają aktywne.
  Elastyczne odbiory PV i sprzedaż baterii są wyłączane w trybie awarii.
- Diagnostyka zapisuje identyfikator planu, decyzję oraz konkretny powód
  kontynuacji lub blokady. Regresje obejmują wysyłkę, kontrolę SOC,
  świeżość danych, ręczne blokady, zmianę planu i ponowienia.

## 0.40.80 — szczyty SELL zamiast blokady całego drogiego odcinka

- Rozdziela opłacalność sprzedaży od chronionego okna SELL. Samo istnienie
  późniejszego tańszego zakupu nie zamienia całego droższego odcinka w SELL.
  Chronione są prominentne szczyty cenowe z sąsiedztwa czterech godzin oraz
  ich bezpośrednie otoczenie w tolerancji ceny. Pozostałe sloty mogą pozostać
  NEUTRAL dla drugiego przebiegu planera.
- Nie rozszerza BUY na nadal wybrane SELL i nie obniża minimum SOC ani celów
  dobowych. Zachowuje pełny wolumen ładowania i niezależne harmonogramy HP.
- Wersjonuje źródłowe okna RCE jako PEAKS_V2. Migracja przelicza stare flagi
  z zapisanych cen przed planowaniem, bez oczekiwania na import RCE z sieci.
- Regresje obejmują blokadę bezpieczeństwa przez zbyt szerokie SELL oraz
  odświeżenie starych flag. Odtworzenie zapisanego błędu kończy się wykonalnym
  wariantem; dane i pomiary produkcyjne pozostają poza repozytorium.

## 0.40.79 — pełny wolumen zamiast symbolicznego ładowania

- Usuwa obejście BUY-only przez target wyprowadzony z symbolicznego wzrostu
  SOC. Pełny wolumen zakupu jest kontrolowany względem niezależnego limitu
  z pozostałego zużycia, PV i wymaganych SOC, nie względem końca wybranej
  trajektorii. Ten sam kontrakt obowiązuje w wyborze BUY, NEUTRAL i replay.
- Przyszłe zakupy nie obniżają limitu wcześniejszego ładowania. Zachowano
  limity mocy, przyłącza, pojemności i importu. Mały zakup pozostaje legalny,
  jeśli rzeczywiście kończy ładowanie przy fizycznej granicy lub wyliczonym
  zapotrzebowaniu. Opcjonalna sprzedaż może budować dodatkowy zapas jedynie
  pełnymi fizycznymi przejściami i nadal podlega porównaniu całego planu.
- Odtworzenie błędnego przebiegu potwierdziło usunięcie symbolicznych
  zakupów przy zachowaniu wymagań SOC. Szczegółowe pomiary produkcyjne
  pozostają w prywatnym śladzie diagnostycznym instalacji.
- Diagnostyka zapisuje BUY_VOLUME_CONTRACT i wykrywa utratę tego kontraktu.

## 0.40.78 — zapis źródła targetu zgodny ze schematem bazy

- Naprawia `Data too long for column soc_target_source`: identyfikator
  `ECONOMIC_FULL_HORIZON` przekraczał istniejące VARCHAR(16). Zapisuje krótki
  kod `ECONOMIC`; pełne pochodzenie pozostaje w diagnostyce przebiegu.
- Test pełnego przebiegu kontroluje długość parametru według deklaracji
  rzeczywistego schematu. Odtwarza błąd 0.40.77 i przechodzi po poprawce.
- Nie wymaga migracji ani zmiany danych i zachowuje logikę BUY/NEUTRAL
  oraz niezależny harmonogram HP.

## 0.40.77 — pierwotne BUY przed ekonomicznym rozszerzeniem NEUTRAL

- Pierwsze pełne rozwiązanie horyzontu wykorzystuje wyłącznie pierwotne
  uprawnienia RCE BUY. Usunięto wyprzedzające rozszerzanie okien i łańcuch
  korekt mogących osłabiać kontrakt SOC.
- Dopiero niewykonalność energetyczna uruchamia drugi przebieg. Wspólny
  optymalizator wybiera najtańsze użyteczne NEUTRAL w całym horyzoncie.
  Publikowane są jedynie dodatkowe sloty z rzeczywistym ładowaniem.
- Ekonomiczny target jest wynikiem optymalizacji cen, PV i obciążenia z HP.
  Dodatkowy replay weryfikuje pełny wolumen do targetu bez wzrostu kosztu.
- Konfiguracja minimum SOC, dzienne cele i cel końcowy nie są obniżane przy
  kolejnych próbach. Osobno raportowany jest powrót z już zmierzonego SOC
  poniżej minimum. Osiągnięcie rezerwy nie usprawiedliwia zaniechania
  wcześniejszego ładowania i późniejszego importu na odbiory.
- Osobna tabela pierwotnych okien RCE zapobiega utrwalaniu rozszerzeń przez
  kolejne replany. Publikacja atomowo zapisuje wykonawcze okna i przepływy.
- Opcjonalna sprzedaż musi przejść porównanie całego planu z wariantem bez
  sprzedaży; nie otwiera dodatkowych NEUTRAL. Błąd tej próby zachowuje
  wcześniej wykonalny wariant bez sprzedaży.
- Zachowano niezależne HP i diagnostykę 0.40.76. Logi zawierają także etap
  pierwotnego deficytu oraz dane granic osiągalnego SOC.

## 0.40.76 — diagnostyka przebiegów i niezależny harmonogram HP

- Widok Przebieg planera oraz `/api/planner-diagnostics`: identyfikatory prób,
  etapy i brakujące etapy, kompletne wejścia i wyniki optymalizacji, koszt,
  porównanie kontraktów oraz traceback. Zapis po rollbacku, retencja 7 dni.
- Harmonogram komfortu zapisany osobną transakcją przed walidacją energii.
  Błąd planera/PPD nie wymusza HP_HEAT_DHW OFF; HP korzysta z własnego
  harmonogramu. HP_DHW pozostaje trybem bazowym istniejącego skryptu.
  Brak harmonogramu jest alarmem i zachowuje stan urządzenia.
- HP ma pierwszeństwo nad SELL, a jego obciążenie pozostaje w bilansie energii.
- Usunięto podwójne liczenie PV do baterii w diagnostyce bilansu.

## 0.40.75 — wykonalny target BUY przy niedoborze

- Gdy plan osiąga wymagane minimum SOC, ale fizycznie nie może osiągnąć opcjonalnego targetu BUY, obniża wyłącznie ten target do najwyższego osiągalnego poziomu.
- Zachowuje obowiązkowe minima SOC, wyłącza sprzedaż baterii dla tej ścieżki odzyskiwania i publikuje najlepszy wykonalny plan zamiast blokować prognozę.
- Ujednolica wersję planera, runtime i manifestu aplikacji.

## 0.40.74 — zgodność osiągalności SOC z rzeczywistym BUY

- Walidator osiągalności SOC stosuje ten sam pełny wolumen ładowania BUY, limit importu i target ładowania co optymalizator.
- Uwzględnia limity SOC celu zakupu, aby walidator nie uznawał za wykonalnej ścieżki, którą odrzuci optymalizator.
- Ujednolica wersję runtime i manifestu do 0.40.74.

## 0.40.73 — ograniczone okna BUY

- Ogranicz scalony przedział BUY do najtańszego ciągłego okna o długości wymaganej do uzupełnienia baterii.
- Pozostałą neutralną pojemność otwieraj dopiero wtedy, gdy wymaga tego prognozowany most SOC.
- Ujednolić wersję runtime i manifestu do 0.40.73.

## 0.40.72 — jednoznaczne źródła rozszerzenia BUY

- Zmień nazwę audytu i metody przygotowania okien BUY na nazwy niezależne od pory dnia.
- Oznacz każdy raport jako NIGHT_HP_RESERVE, PRE_SELL_CAPACITY lub SOC_RESERVE_RECOVERY; zapisuj podsumowanie również w logu dodatku.
- Zachowaj odczyt starszych zdarzeń night_buy_capacity przy porządkowaniu wcześniejszych promocji SOC.

## 0.40.71 — ograniczenie rozszerzania okien BUY

- Kończ rozszerzanie BUY, gdy symulowana ścieżka SOC mieści się nad skonfigurowanym minimum.
- Nie porównuj początkowego SOC z zapotrzebowaniem całego horyzontu jako warunku kontynuowania; usuwa to przypadek, w którym prawie każdy slot neutralny staje się BUY.
- Przy kolejnym przebiegu przywróć do NEUTRAL sloty rozszerzone przez poprzedni przebieg odzyskiwania, o ile RCE nie zostało od tego czasu ponownie zaimportowane.

## 0.40.70 — ciągła odbudowa SOC z neutralnych slotów

- Gdy istniejące okna BUY nie zapewniają utrzymania skonfigurowanego minimum SOC, rozszerz BUY o najtańsze dostępne sloty NEUTRAL przed prognozowanym niedoborem, niezależnie od pory dnia.
- Przy SOC już poniżej minimum zaplanuj odzyskiwanie od najbliższego możliwego slotu; nie obniżaj wymaganego SOC i nie przerywaj horyzontu prognozy.
- Nie zmieniaj slotów SELL, zamkniętych ani bez ceny; zapisuj rozszerzone uprawnienia BUY przed optymalizacją.

## 0.40.69 — konfigurowalna granica bezpieczeństwa SOC

- Używaj `battery_min_soc_pct` jako minimalnej granicy SOC planera, bez dodatkowego sztywnego minimum 15%.
- Zachowaj oddzielny bufor prognozy do następnego PV/BUY i niezależne zabezpieczenie ustawione w falowniku.

## 0.40.68 — poprawka warunku niskiej liczby próbek

- Napraw warunek wyboru wartości konserwatywnej dla niskiej liczby próbek, który powodował NameError: house_ is not defined.
- Zachowaj działanie fallbacku historii SQL i oznaczanie źródła prognozy.

## 0.40.67 — poprawka profilu CWU po fallbacku historii

- Napraw odwołania do listy próbek po rozdzieleniu świeżych danych od historii SQL; usuń błąd runtime „name 'rows' is not defined” podczas generowania prognozy.
- Zachowaj awaryjny fallback z kompletnych próbek SQL z dni 8–30, jeśli świeże 7 dni nie wystarczają.

## 0.40.66 — odporny fallback prognozy zużycia

- Przy 1–2 kompletnych próbkach kwadransa zachowaj najlepszą lokalną prognozę zamiast blokować cały horyzont.
- Gdy slot nie ma próbki, użyj najbliższego kwadransa w granicy 30 minut, jeśli zawiera kompletne próbki; niskopróbkowe prognozy przyjmują ich maksimum.
- Zachowaj blokadę, jeśli brak kompletnych próbek albo profilu CWU; nie zastępuj brakujących danych zerem.
- Oznacz model jako COMPONENT_LOAD_V2 i zapisz źródło niskopróbkowego fallbacku.

## 0.40.65 — HP priorytetowo względem SELL

- Pozwól krytycznemu HP kontynuować grzanie w slotach SELL, aby osiągnąć wymagane godziny.
- Podczas pracy HP blokuj sprzedaż energii z baterii; sprzedaż PV pozostaje ograniczona do nadwyżki po obciążeniu domu i HP.
- Zachowaj ładowanie rezerwowe z nocnego BUY i zakaz importu poza BUY.

## 0.40.64 — ogrzewanie HP i rezerwa nocna

- Preferuj start HP od pierwszego dostępnego slotu około 07:00, z możliwością wydłużenia do 20:00 przed SELL.
- Niedobór godzin HP raportuj jako ostrzeżenie; nie blokuj planera i publikuj maksymalny wykonalny harmonogram.
- Wylicz rezerwę z nocnego BUY na HP do pierwszego późniejszego dziennego BUY, uwzględniając PV, sprawność i bufor.
- Raportuj brak nocnego BUY lub niewystarczającą pojemność; nie otwieraj importu poza BUY.

## 0.40.63 — pomijanie istniejących slotów BUY

- Nie zapisuj ponownie sąsiednich slotów już oznaczonych jako BUY podczas rozszerzania okna.
- Dodaj regresję dla istniejących sąsiednich uprawnień BUY.

## 0.40.62 — normalizacja czasu granicznego slotu

- Normalizuj strefę czasu przekazaną przez HA przed porównaniem z lokalnym `datetime` slotu.
- Dodaj regresje dla cutoffów strefowych w rozszerzaniu okien BUY.

## 0.40.61 — pomijanie zakończonych slotów przy rozszerzaniu BUY

- Nie otwieraj ponownie slotów historycznych ani zarejestrowanych jako wykonane.
- Rozszerzaj okna BUY wyłącznie od bieżącego slotu, aby uniknąć konfliktu zapisu blokującego przeliczenie planu.

## 0.40.60 — wymagany zapas energii przed SELL

- Rozszerzaj dostępne okna BUY przed drogimi oknami SELL według prognozy obciążenia i PV.
- Odrzucaj plan z nieosiągalnym targetem SOC, zachowując poprzedni opublikowany plan.

# EMS-GPT Core — historia zmian

## 0.40.59 — ponowienie historycznej blokady prognozy

- Ponów raz batch z `BLOCKED_NO_ACCEPTED_FALLBACK`, aby prognoza sąsiedniego kwadransa mogła odblokować już istniejący slot po aktualizacji.
- Jeśli nadal brak kwalifikowanej próbki w promieniu 30 minut, zapisz terminalny status `BLOCKED_NO_NEARBY_FALLBACK`, bez ciasnej pętli ponowień.
- Dodano regresję dla ponowienia blokady zapisanej przez poprzednią wersję.

## 0.40.58 — sąsiednia prognoza przy rzadkich próbkach kwadransa

- Gdy dokładny kwadrans ma mniej niż 3 kompletne próbki, użyj średniej z najbliższego kwadransa do 30 minut dalej, jeśli ma on co najmniej 3 próbki w tym samym 7-dniowym oknie.
- Zapisz źródło oszacowania w metadanych prognozy; bez wiarygodnej próbki w pobliżu planer nadal blokuje przebieg.
- Dodano regresję dla slotu z 2 próbkami dokładnymi i wiarygodnym profilem sąsiednim.

## 0.40.57 — zachowanie prognozy zużycia przy niekompletnej historii

- Przy brakujących próbkach bazowego zużycia zachowaj prognozę z ostatniego opublikowanego planu wyłącznie dla tego samego slotu.
- Oznacz brak wiarygodnej prognozy bez takiego fallbacku jawnie jako zablokowany; replan pozostaje fail-closed.
- Nie zatrzymuj ponownego przeliczenia po batchu oznaczonym jako niekompletny; stabilne wyniki zachowują idempotencję.
- Dodano regresje dla odzyskania prognozy z opublikowanego planu i blokady bez wiarygodnego fallbacku.


## 0.40.56 — bilans SOC, nocne BUY i replan zdarzeniowy

- Dodatkowo zatwierdzono 20.10.2026 ograniczenie pełnego replanu: po imporcie RCE, w slocie przed początkiem ciągłego BUY/SELL oraz po istotnych zdarzeniach. W neutralnych slotach i wewnątrz prawidłowo realizowanego okna nie przelicza się całego planu co 15 minut.
- Monitor działa w cyklu minutowym. Porównuje SOC w czasie pomiaru z interpolacją planu (próg 5 p.p.), zagrożenie rezerwy, zmiany prognozy domu/PV na 6 godzin (łącznie co najmniej 1 kWh i 20%), trzeci kwalifikujący odczyt HP, powrót telemetrii/restart i błędy planera/PPD. Wymaga gotowego RCE; nie ma całogodzinnej blokady po północy dla zdarzeń i granic okien.
- Po zakończeniu BUY sprawdza wykonaną energię ładowania, SOC i zapas wobec wymaganego bilansu. Niedobór 0,25 kWh lub 2 p.p. względem planu wyzwala replan; brak wykonania w danych jest oznaczany jako oczekiwanie, nie zero. Kontrola i przyczyny replanu trafiają do zdarzeń oraz statusu API.
- Co najwyżej jedna publikacja automatyczna na slot; zdarzenia poza granicami okien mają odstęp minimum 15 minut od ostatniej publikacji i zachowują backoff po błędzie. Minutowe sterowanie, ceny i blokady wykonawcy pozostają aktywne niezależnie od uruchomienia planera.
- Walidacja rozszerzonej poprawki: 449 testów Core i 35 testów ekonomicznych, kompilacja Python oraz kontrola JS — OK.
- Rozszerzenie zatwierdzone 20.10.2026: importer RCE po przygotowaniu prognoz domu/HP/PV rozszerza nocne doliny BUY (00:00–06:00) o sąsiednie opłacalne sloty, gdy dotychczasowa pojemność czasowa nie pokrywa bilansu poranka. Uwzględnia skończoną pojemność wszystkich przyszłych BUY, rezerwę, bufor i niepewność; nie opiera wymaganej długości nocy na bazowym TOU 30%.
- Rozszerzanie uprawnień pozostaje w `ingestion_service.py`, w tej samej transakcji co publikacja planu. Nie nadpisuje SELL, wykonanych slotów ani uprawnień dnia. Cena magazynowanej energii po stratach i degradacji musi być nie wyższa od ważonego kosztu unikanej energii poranka.
- Audyt `morning_energy_coverage` wylicza zapas od ostatniego nocnego BUY przez cały dostępny poranek, bez zerowania bilansu na krótkim BUY. Publikowany plan z brakującą energią/buforem lub istotnym zasilaniem domu z sieci ma powód `MORNING_ENERGY_SHORTFALL`, zamiast pozornego `OK`.

- Replan używa świeżego SOC i prognozuje jego zmianę przez pozostałą część aktywnego slotu do początku horyzontu. Nie traktuje pomiaru z 04:47 jako stanu na 05:00.
- Projekcja korzysta ze świeżej znormalizowanej mocy DC baterii i limitów fizycznych. Bez aktualnej mocy nie zakłada wykonania przyszłego ładowania; uwzględnia planowane rozładowanie jako konserwatywny wariant.
- Zaakceptowany target aktywnego zakupu przechodzi na pozostałe sloty tego samego ciągłego okna BUY. Przesunięcie początku horyzontu nie obniża progu zatrzymania falownika; nowy deficyt może podnieść cel, a jawny limit konfiguracji go ogranicza.
- Niedobór osiągalności pozostaje raportowany osobno, przy pełnym dostępnym wolumenie BUY i bez sprzedaży baterii. Cel nie przechodzi przez przerwę lub poza BUY.
- Nowe testy odtwarzają incydent 20.10.2026 (33,2% → 24,1%), sprawdzają dalsze pełne ładowanie do 30,1% przy rzeczywistym starcie 22% oraz jawny brak 3,1 p.p. Dodano regresję do GitHub Actions.

## 0.40.55 — ładowanie BUY przy równoczesnym poborze domu

- Naprawiono rozbieżność modelu osiągalności i dispatchu: rzeczywiste ładowanie baterii w BUY może współistnieć z zasilaniem domu z sieci, w granicach wspólnego limitu importu.
- Dotychczasowa kontrola odrzucała przejścia ładowania przy obciążeniu domu; po ograniczeniu targetów w 0.40.54 prowadziło to do zerowego zakupu w BUY, spadku SOC do rezerwy i późniejszego zasilania domu z sieci.
- Dodano regresje dla dwóch slotów BUY z obciążeniem domu, wspólnego limitu importu, zakazu ładowania poza BUY oraz zapasu na późniejsze nocne zużycie. Skorygowano starą asercję profilu, która utrwalała wadliwe odrzucanie ładowania.

## 0.40.54 — wykonalny sufit ładowania BUY i jawny niedobór SOC

- Surowe zapotrzebowanie SOC ponad pojemność pozostaje dostępne dla walidatora osiągalności; nie jest ukrywane jako pozornie poprawny cel 100%.
- Wykonawczy target ciągłego okna BUY jest ograniczony fizycznym maksimum SOC osiągalnym na końcu tego okna, wyliczonym przed optymalizacją ekonomiczną. Wszystkie sloty okna dostają wspólny target od początku.
- Oryginalny cel i brakujący SOC są zapisywane osobno w zdarzeniu `soc_charge_target_physical_limit`. Recovery nie przywraca niewykonalnego sufitu podczas kolejnych przebiegów.
- Zachowano pełny fizyczny wolumen wybranego BUY do targetu, osiągalne wysokie cele (np. 95%), poprawne cele zamknięcia doby oraz blokadę sprzedaży przy niewykonalnym bilansie.
- Zmiana logiki i publikacja zatwierdzone przez użytkownika 19.10.2026. Aktualizacja z 0.40.53 wymaga instalacji nowej wersji dodatku.
- Uaktualniono stare testy kontraktu do modułów po refaktorze; bez zmiany algorytmu prognoz.

## 0.40.53 — naprawa importu profilu pompy ciepła

- Dodano brakujący import `json` używany przy odczycie `heat_profile_json`; planner nie kończy już przebiegu błędem `NameError` podczas przygotowania planu HP.
- Dodano test regresyjny potwierdzający dostępność parsera JSON w module planowania HP.


## 0.40.52 — poprawka walidacji prognozy PV

- Dodano brakujący import modułu `math`, który powodował błąd przy każdym przeliczeniu planera.
- Włączono testy ciągłości prognozy PV do obowiązkowego workflow regresji.

## 0.40.51 — podział funkcjonalny planera

- Wydzielono logikę pompy ciepła i przygotowanie danych HP/DHW do `planner_hp_service.py`.
- Wydzielono walidację wejść, obliczenia SOC, ekonomikę taryfową i dispatch do osobnych modułów usług.
- `planner_service.py` zachowuje dotychczasowe importy publiczne i odpowiada za orkiestrację, transakcję SQL oraz publikację planu.
- Zmiana strukturalna; zachowanie planera pozostaje bez zmian.

## 0.40.50 — dokończenie cyklu HP po replanningu

- Replan zachowuje minimalny czas pracy cyklu HP już rozpoczętego przed granicą horyzontu, nawet gdy dzienny wymóg ogrzewania został już policzony.
- Dodano regresję dla spełnionego limitu dziennego i niedokończonego cyklu.
- Podział modułu planera na części funkcjonalne pozostaje kolejnym etapem.

## 0.40.49 — porządkowanie kodu nieużywanego w runtime

- Usunięto 11 helperów planera bez odwołań w ścieżce produkcyjnej (około 415 niepustych linii).
- Usunięto testy wywołujące wyłącznie te helpery; zachowano pozostałe testy planera i kontrakty produkcyjne.
- Bez zmiany algorytmu, wersji planera ani zachowania runtime.


## 0.40.48 — jawny niedobór celu BUY przy spełnionym minimum

- Naprawiono odrzucenie planu 0.40.47: 16.10, slot 21:45,
  target 33,3%, osiągalny wynik 33,0%. Regresję odtworzono z odczytanych
  danych horyzontu od 17:15 i SOC początkowego 67%.
- Wyłącznie wariant bez sprzedaży baterii może zgłosić niedobór celu BUY,
  jeżeli nadal spełnia wszystkie obowiązkowe minima SOC. Target ładowania
  pozostaje bez zmian; wynik i różnica są jawne w audycie.
- Nie poluzowano pełnego wolumenu wybranego zakupu, minimum SOC,
  wymagań końca doby, limitów mocy ani importu. Brak obowiązkowej energii
  nadal odrzuca plan. Nie wprowadzono tolerancji ukrywającej niedobór.
- Zgodność kontroli końcowych z jawnym niedoborem jest sprawdzana osobno;
  bez takiego potwierdzenia kontrola targetu zachowuje dotychczasową ostrość.
- Walidacja: 427 testów Core, 32 economic-shadow, UI, compileall, diff-check.
- Publikacja zatwierdzona przez użytkownika 16.10.2026; instalacja wymaga
  aktualizacji dodatku z 0.40.47.

## 0.40.47 — pełny wolumen każdego wybranego BUY

- Usunięto możliwość śladowego zakupu przy dużym zapasie do targetu,
  również gdy kolejne sloty ciągłego okna BUY mają zużycie domu.
- Każde dodatnie przejście zakupu wykorzystuje maksimum dla swojego
  początkowego SOC, z limitem dynamicznego targetu, mocy baterii, PV,
  kwantyzacji SOC i łącznego importu obiektu po zasileniu domu.
- Zachowano alternatywy OFF i rozładowania na dom, aby osiągnięty target
  nie powodował fikcyjnego zakupu ani utraty wykonalności reszty okna.
- Mały zakup jest poprawny wyłącznie wtedy, gdy wyczerpuje rzeczywistą
  dostępną moc lub pozostałe miejsce do targetu.
- Walidacja: 424 testy Core, w tym cztery nowe regresje; zmieniono starszy
  test wymagający sztucznego częściowego zakupu przed końcem okna.
- Publikacja zatwierdzona przez użytkownika 16.10.2026; instalacja wymaga
  aktualizacji dodatku z 0.40.46.

## 0.40.46 — wersjonowana prognoza dom/CWU/CO

- Wspólny kontrakt rozliczenia pomiarów dla analityki i prognozy; braki danych
  i niezmierzone PV_CWU nie są uczone jako zero lub zużycie domu.
- Pełne cykle CWU, zachowanie ich energii i fazy przy replanie, profil CO
  z kontynuacją po krótkiej przerwie oraz jawne zachowanie starszych wejść.
- Partia/model, dowody i statusy w SQL, API odczytu oraz audycie planera.
- Wpływ cyrkulacji jest uczony przez energię i odstępy cykli HP_CWU;
  bez podwójnego narzutu za straty ciepła.
- Schemat Supervisora przyjmuje wycofany agent_api_token jako opcjonalne hasło;
  aplikacja nadal ignoruje ten klucz.
- Zatwierdzono publikację przez użytkownika 16.10.2026; instalacja dodatku
  wymaga aktualizacji z 0.40.45.

## 0.40.45 — podtrzymanie i odczyt ustawień BUY

- Dodano kontrolę rejestrów po dispatch: cofnięcie Grid/ON nie pozostaje
  niewykryte do końca slotu. Wznowienie wymaga ważnego polecenia ON,
  zgodnego planu i PPD, aktywnego BUY, świeżej telemetrii i SOC poniżej targetu.
- Ręczne OFF, wygasłe/stare polecenie, awaria planera/PPD, SELL i osiągnięty
  target blokują ponowne włączenie. Nie zmieniono algorytmu planera.
- Odczyt po zapisie rozróżnia potwierdzone ustawienia od samego HTTP ACK.
- Zatrzymanie importu czeka na skrypt OFF, wyłącza Grid we wszystkich
  programach i zapisuje konkretną przyczynę wraz z targetem oraz SOC.
- Dodano regresje cofnięcia rejestrów, braku potwierdzenia zapisu,
  niedostępnego SOC i warunków blokujących wznowienie.

## 0.40.44 — osiągalny target BUY przy późniejszym obciążeniu domu

- Zachowano alternatywne ścieżki SOC, gdy ładowanie do sufitu w pierwszym slocie
  okna BUY uniemożliwiałoby późniejsze ładowanie podczas zasilania domu z sieci.
- Target końcowy okna pozostaje twardy; limit zakupu nadal wynika z dynamicznego
  targetu SOC. Dodano test regresyjny dla błędu `BUY_TARGET_UNREACHABLE`.

## 0.40.43 — dynamiczny target od początku ciągłego okna BUY

- Przeniesiono najwyższy target SOC wyliczony dla danego ciągłego okna BUY na jego pierwszy slot.
- Zachowano osobno `soc_required_pct` jako minimalny most energetyczny; target nadal jest sufitem zakupu i nie jest stałą 40% ani 100%.
- Dodano regresję potwierdzającą rozpoczęcie zakupu w pierwszym slocie, gdy wcześniejszy target per-slot był poniżej celu końca okna.

## 0.40.42 — sufit BUY równy wyliczonemu targetowi SOC

- Ujednolicono limity ładowania z sieci: target wyliczony dla slotu BUY ogranicza zakup i nie jest zastępowany limitem 100% SOC.
- Planer nadal wybiera maksymalny fizycznie dostępny wolumen w ramach dynamicznego targetu; po jego osiągnięciu ładowanie siecią wynosi zero.
- Dodano regresje dla targetu 40%, targetów zmiennych slot po slocie, współbieżnego zasilania domu oraz kwantyzacji SOC.

## 0.40.41 — ładowanie BUY nie blokuje zasilania domu

- Usunięto sprzeczność, przez którą dodatni import na zużycie domu w slocie BUY unieważniał równoczesne ładowanie baterii.
- Podczas rzeczywistego ładowania BUY domowy pobór pozostaje oddzielnym `grid_load_kwh`; nie zwiększa `planned_buy_kwh` ani `grid_charge_kwh` i podlega łącznemu limitowi importu.
- Dodano regresję dla nocnego okna BUY z prognozowanym obciążeniem oraz symulację 40% targetu z pełnym dostępnym wolumenem BUY.

## 0.40.40 — pełny dostępny zakup w każdym BUY

- Każdy slot BUY wykorzystuje pełną fizycznie dostępną moc ładowania w ramach pojemności baterii i limitu importu.
- Dodano regresję wykorzystania pełnego dostępnego wolumenu BUY.

## 0.40.39 — pełny dostępny zakup w każdym BUY

- W każdym slocie BUY planer ładuje baterię maksymalnym dostępnym wolumenem, z uwzględnieniem pojemności, limitu mocy i limitu importu.
- Niewykonalny cel końca okna BUY odrzuca kandydata; planer nie publikuje już niższego, osiągalnego SOC jako pozornego sukcesu.
- Dodano regresje pełnego wykorzystania wolumenu BUY i twardego odrzucenia nieosiągalnego celu.

## 0.40.38 — fizyczny residual obciążenia przy limicie baterii

- Reachability i optymalizator dopuszczają nieunikniony import na odbiory wyłącznie przy osiągnięciu limitu mocy rozładowania lub rezerwy SOC.
- Residual pozostaje w `grid_load_kwh`; nie zwiększa planowanego BUY ani `grid_charge_kwh` i nie chroni SOC przed późniejszą sprzedażą.
- Dodano regresje limitu mocy i rezerwy oraz zaktualizowano kontrakt planera.

## 0.40.37 — naprawa przeliczenia planera

- Rozdzielono moduł zegara monotonicznego od `datetime.time`; wcześniejszy import nadpisywał nazwę `time` i zatrzymywał każde przeliczenie już w fazie STARTUP.
- Zachowano reguły zakupów i cel SOC z 0.40.36; zmiana usuwa wyłącznie błąd uruchomienia planera.

## 0.40.36 — cel SOC po nocnym BUY przed CWU

- Przesunięto historyczny cel zamknięcia 40–45% na koniec ostatniego ciągłego okna BUY przed 06:00, także gdy okno zaczyna się po północy.
- Niezależny most SOC nadal pokrywa prognozowane zużycie, w tym codzienne CWU od 06:00, do następnego PV/BUY.
- Dodano regresje dla nocnych okien BUY oraz zakupów zaczynających się dopiero o 06:00.

## 0.40.35 — zakup wyłącznie do baterii, SOC dobowy i nocne BUY

- Usunięto wyjątki Pass 4 dopuszczające import dla domu jako most SOC; import z sieci służy ładowaniu baterii w BUY.
- Cel historyczny 40–45% nie wymusza już doładowania przed północą, gdy pierwszy slot nowej doby należy do ciągłego okna BUY; cel jest wymagany na końcu tego okna, przy zachowaniu mostu SOC na zużycie do najbliższego PV/BUY.
- Dodano regresję okna BUY rozpoczynającego się o północy oraz aktualizacje testów dla polityki charge-only.
- Prognoza zużycia bazowego zachowuje CWU z wykonanych danych telemetrycznych; profil diagnostyczny CWU nie jest dodawany ponownie.

## 0.40.34 — zakupy tylko do baterii i Observer 24 h

- Pass 4 nie dopuszcza dobrowolnego importu do zasilania domu w celu zachowania SOC na późniejszą sprzedaż; dotyczy to także slotów z równoczesnym ładowaniem baterii.
- Opłacalność sprzedaży energii z baterii pozostaje weryfikowana przez FIFO kosztu zakupu energii do baterii oraz porównanie planu sprzedaży z wariantem bez sprzedaży.
- Historia i przyszłe sloty analizowane przez Observer są ograniczone do ostatnich 24 godzin; wskaźniki odchyleń prognoz są liczone w tym samym oknie.

# EMS-GPT Core — historia zmian

## 0.40.33 — blokada sprzedaży poniżej wartości importu do domu

- Przywrócono ekonomiczną kontrolę Pass 4: opcjonalny import domu zachowujący energię baterii jest dopuszczalny tylko wtedy, gdy późniejsza sprzedaż pokrywa bieżącą cenę zakupu, sprawność rozładowania, degradację i minimalną marżę.
- Sprzedaż baterii jest blokowana, jeśli energia wcześniej pobrana z sieci do zasilania domu zostaje później sprzedana poniżej jej ceny zakupu, z uwzględnieniem degradacji i minimalnej marży.
- Ocena działa także, gdy plan sprzedaży i wariant bez sprzedaży mają ten sam import domu, czyli gdy poprzednia kontrola różnicy importu nie wykrywała straty.
- Dodano regresje dla sprzedaży poniżej i powyżej wartości wcześniejszego importu; konfiguracja planera pozostaje bez zmian.


## 0.40.32 — pełne przełączanie ładowania BATTERY_IMPORT

- BUY ustawia target SOC oraz `Charging=Grid` we wszystkich sześciu programach TOU, a następnie uruchamia skonfigurowany skrypt importu.
- BUY OFF wyłącza skrypt ładowania, ustawia `Charging=Disabled` w programach 1–6 i przywraca SOC z konfiguracji dodatku.
- Jeśli przygotowanie BUY nie powiedzie się dla któregokolwiek programu, wykonawca przechodzi do OFF, wyłącza programy i odtwarza konfigurację SOC.
- Dodano testy regresji przejścia ON/OFF dla wszystkich sześciu programów.

## 0.40.31 — poprawna kontrola poboru domu podczas ładowania BUY

- Naprawiono odrzucenie VOLUNTARY_GRID_LOAD_WITHOUT_SALE, gdy w BUY sieć zasila dom równocześnie z zaplanowanym ładowaniem baterii.
- Kontrola braku sprzedaży i kontroli poboru po sprzedaży korzystają z tej samej kwalifikacji aktywnego BUY. Wyjątek wymaga rzeczywistego planowanego ładowania ponad próg wykonawczy, BUY oraz braku SELL.
- Optymalizator korzysta z tego samego progu ładowania co kwalifikacja komend; symboliczny przepływ poniżej progu nie uzasadnia poboru na dom.
- Dodano trzy regresje: ładowanie BUY bez sprzedaży, nieuprawniony pobór nadal blokowany, techniczna resztka pomijana.

## 0.40.30 — tańszy zakup wcześniej i wspólny target BUY

- Oddzielono wymagane SOC i terminy od opcjonalnych sufitów optymalizacji zakupów. Tańszy wcześniejszy BUY może zastąpić droższy późniejszy BUY w pełnym bilansie horyzontu.
- Wykonawca od pierwszego slotu ciągłego zakupu otrzymuje wspólny najwyższy target wybranego ciągu; opcjonalny limit optymalizacji nie jest automatycznie przekazywany do falownika.
- Rezerwy, cele zamknięcia doby, sprawności, limity ładowania i zakaz BUY w SELL pozostają ograniczeniami bilansu. Okna RCE nie są zmieniane.
- Lista prognozy zużycia pokazuje najnowszy rekord najpierw; wykres nadal korzysta z osobnych danych w kolejności chronologicznej.
- Dziewięć nowych testów regresji zakupów; opis walidacji w docs/BUY_TARGETS_0_40_30.md.

## 0.40.29 — naprawa konfliktu Charging=Grid w wykonawcy

- Komendy OFF są wykonywane przed ON; nazwane usługi skryptów czekają na zakończenie sekwencji.
- SELL_BAT OFF nie cofa Charging=Grid podczas aktywnego importu, również bez nowej komendy importu ON.
- Nieudane bateryjne OFF blokuje nowe bateryjne ON w tym przebiegu. Import OFF nadal wyłącza źródło ładowania TOU.
- Dodano cztery testy regresji konfliktu oraz opis incydentu z 14.10.2026.
- Bez zmiany logiki i konfiguracji planera.

## 0.40.28 — stabilizacja terminalnego SOC 40–45%

- Ograniczono historyczny cel SOC zamknięcia do pasma 40–45%, aby błędne niskie lub wysokie zamknięcia z ostatnich dni nie zaniżały lub zawyżały celu.
- Wymagane SOC w slotach nadal wynika z bilansu zużycia, PV, sprawności i dostępnych okien BUY; nie wprowadzono zakupu do 100% jako stałej reguły.
- Dodano testy granic 40% i 45%, rezerwy technicznej oraz limitu SOC targetu.
- Dodano tylko-do-odczytu endpoint `/api/executor-diagnostics` z 48-godzinnym zakresem i stronicowaniem; łączy target SOC wykonawcy, plan BUY, decyzje PPD, komendy i wykonanie.

## 0.40.27 — wcześniejsza kwalifikacja HP_HEAT_DHW

- Okno pomiarowe obejmuje 19:00 poprzedniego dnia–05:59 dnia ogrzewania.
- HP_HEAT_DHW kwalifikuje się po trzech rzeczywistych odczytach temperatury ogrodowej ściśle poniżej skonfigurowanego progu; replanning może przygotować plan od razu po trzecim odczycie.
- Nie zmienia się wykonawca, PPD ani próg temperatury.

## 0.40.26 — panel energii i wykres prognozy

- Dodano panel energii z bieżącym planem 15-minutowym, wykresami PV, zużycia i SOC, podsumowaniem zakupów/sprzedaży oraz harmonogramem.
- Poprawiono wykres prognozy zużycia: osie czasu i energii, podziałkę oraz szerokość dopasowaną do widoku.
- Zmiany dotyczą panelu WWW; bez zmian w logice planera, PPD i wykonawcy.


## 0.40.21 — diagnostyka nieosiągalnego celu BUY

- Jawny błąd BUY_TARGET_UNREACHABLE_PRESERVED_PLAN z wymaganym i osiągalnym SOC oraz datą slotu.
- Bez obniżania targetu, modyfikacji okien RCE lub publikacji nieosiągalnego planu.
- Zmiana diagnostyczna: nie usuwa źródłowej nieosiągalności celu.

## 0.40.20 — odczyt danych P dla planera E (SHADOW)

- Dodano tylko-do-odczytu endpoint /api/economic-shadow z kontrolą kompletności danych przyszłych slotów P.
- Dodano zakładkę Planer E (SHADOW) z sumami energii i jawnym statusem nieporównywalności modeli P/E.
- Brak obliczania lub publikowania oszczędności P/E do czasu rozszerzenia symulatora o eksport PV, ograniczanie PV i odbiory elastyczne.
- Dodano testy adaptera; brak zmian w produkcyjnym P, PPD i egzekutorze.

## 0.40.19 — pełny widok dostępnych slotów i walidacja E

- Usunięto filtr daty w panelu Planer. Widok pobiera do 500 bieżących i przyszłych slotów (limit API) oraz pokazuje licznik rekordów.
- Adapter odczytowy planera E odrzuca NaN, nieskończoności, ujemne energie i niepoprawne wartości SOC; dodano testy.
- Uzupełniono dokumentację wymagań integracji danych produkcyjnych z E.
- Bez zmian w algorytmie planera P, PPD i egzekutorze; planer E pozostaje SHADOW bez automatycznego uruchamiania.


## 0.40.18 — izolowany planer ekonomiczny E (SHADOW)

- PR #181: dodano symulator, optymalizator horyzontowy, porównanie P/E i adapter raportów JSON w trybie tylko do odczytu.
- Planer E nie jest automatycznie uruchamiany, nie zapisuje do produkcyjnych tabel i nie steruje falownikiem.
- Dodano testy izolacyjne oraz weryfikację regresji planera produkcyjnego.
- Ujednolicono numer wersji aplikacji, manifestu dodatku i dokumentacji.
- Nie zmieniono algorytmu ani konfiguracji planera P, PPD i egzekutora.


## 0.40.17 — pełny widok planera i aktualizacja kontraktu

- PR #178: panel Planer pobiera do 288 slotów zamiast 96, udostępnia zakres Wszystkie / Dzisiaj / Jutro i licznik rekordów; wybór jest zapamiętywany lokalnie.
- Uzupełniono PLANNER_CONTRACT.md o wymagania SOC, rzeczywistego ładowania w BUY, walidacji fizycznej oraz zasadę odrębnej zgody na zmianę konfiguracji planera.
- Bez zmian w algorytmie planera, PPD i egzekutorze.


## 0.40.16 — walidacja fizycznego zakupu i ochrona targetu SOC

- Scalono poprawki PR #176: usunięto ciche obniżanie celu SOC w oknie BUY i awaryjne usuwanie terminów jego osiągnięcia.
- Dodano kontrolę rzeczywiście zaplanowanego ładowania baterii z sieci: wyłącznie w BUY, z łącznym limitem mocy ładowania PV + sieć 5 kW oraz ciągłością SOC.
- Przed zaakceptowaniem planu sprawdzany jest SOC osiągnięty na końcu okna BUY, zamiast zakładać hipotetyczną zdolność importu.
- Dodano testy regresyjne oraz workflow GitHub Actions; ostatni przebieg testów PR #176 zakończył się sukcesem.
- Nie zmieniono konfiguracji falownika, egzekutora ani PPD.
- Uwaga: testy regresyjne nie zastępują weryfikacji pełnego planu na danych produkcyjnych po ręcznej aktualizacji dodatku.


## 0.40.15 — czytelne szczegóły diagnostyki

- Wiersze raportów diagnostycznych otwierają szczegółowy widok analogiczny do rekordu TODO.
- Statusy, wyzwalacze i wyniki kontroli są prezentowane po polsku; nieudane kontrole pokazują oczekiwane wartości i zrozumiałe podsumowanie.
- Zmiana dotyczy wyłącznie odczytowego panelu WWW; nie zmienia diagnostyki, planera ani sterowania urządzeniami.

## 0.40.14 — rezerwacja SOC mostu z importem na obciążenie domu

- Planer i walidator osiągalności traktują energię powyżej aktywnego wymogu SOC jako dostępną do rozładowania; import na dom jest konieczny, gdy rozładowanie naruszyłoby wymagany SOC.
- Niedostępny cel SOC w oknie BUY jest ograniczany do osiągalnej wartości zamiast odrzucać wykonalny plan.
- Pozwala to przejść przez długą przerwę do kolejnego okna BUY bez odrzucania całego planu, z zachowaniem rezerwy technicznej i limitu importu z sieci.
- Dodano regresję dla 42 slotów, SOC startowego 80%, limitu sieci 12 kW i ładowania baterii 5 kW.

- Weryfikacja wdrożenia (10.10.2026, Europe/Warsaw): dodatek działa na 0.40.14 ze statusem `RUNNING` i gotowością `READY`; import RCE dla 2026-10-11 zakończony dla 96/96 slotów. Replan `CORE_0_40_14` opublikował 133 sloty ze statusem `ACCEPTED` (`OK`), obejmujące resztę 10.10 i całą dobę 11.10. Wykonawca pozostaje wyłączony.

## 0.40.13 — zgodność osiągalności SOC z limitem sieci

- Walidacja osiągalności SOC stosuje te same zasady co optimizer: jednoczesny import na dom i baterię jest dozwolony w oknie BUY, ale łączny import nie przekracza ustawionego limitu sieci.
- Usunięto rozbieżność, która wyznaczała niewykonalne wymagania SOC i kończyła planowanie błędem `SOC_SAFETY_BRIDGE_UNREACHABLE`.
- Wersja widoczna w statusie dodatku jest zgodna z wydaniem.
- Dodano regresję dla limitu 12 kW i ładowania 1,25 kWh na slot.


## 0.40.12 — wspólny limit importu domu i baterii

- Planer uwzględnia łączny limit importu z sieci dla zużycia domu i ładowania baterii; domyślnie 12 kW (3 kWh na slot 15-minutowy).
- W oknie BUY może zasilać dom z sieci równolegle z ładowaniem baterii, ograniczonym do 5 kW (1,25 kWh na slot 15-minutowy).
- Osiągalność celu SOC na końcu okna BUY uwzględnia obciążenie domu w tym samym slocie; niemożliwy cel zapisuje niedobór zamiast przerywać planowanie.
- Replan bierze świeży, bieżący SOC jako stan początkowy; dodano regresję dla połączonego importu domu i ładowania.


## 0.40.11 — recovery wykonalnego SOC

- Gdy wymagany SOC mostu bezpieczeństwa jest fizycznie nieosiągalny, planer obniża wymóg wykonawczy wyłącznie do osiągalnego SOC, z zachowaniem rezerwy technicznej.
- Oryginalny target dobowy i sufit ładowania pozostają w kontrakcie; niedobór jest jawnie rejestrowany. Sprzedaż baterii pozostaje wyłączona po wykryciu niewykonalnego mostu.
- Dodano regresję dla nieosiągalnego zamknięcia doby.


## 0.40.10 — zachowanie targetu końca doby

- Recovery osiągalności SOC nie obniża już targetu końca lokalnej doby ani sufitu ładowania wyznaczonego przez bilans dobowy.
- Gdy target jest fizycznie nieosiągalny, sprzedaż baterii jest wyłączana, a wymagany SOC, osiągalny SOC i niedobór są jawnie rejestrowane.
- Dodano regresję, że ograniczenie osiągalności nie zastępuje targetu dobowego niższym SOC.

## 0.40.9 — naprawa startu planera

- Domknięto wywołanie `deterministic_soc_target_contract`, które powodowało `SyntaxError` i uniemożliwiało uruchomienie dodatku.
- Bez zmian w logice targetu SOC wprowadzonej w 0.40.8.

## 0.40.8 — target zakupów z bilansu dobowego

- Usunięto stały próg 95% dla pojedynczego pozostałego okna BUY. Target ładowania wynika z wymaganej średniej SOC na zamknięcie doby i bilansu prognozowanego obciążenia/PV z uwzględnieniem sprawności, rezerwy i fizycznej mocy ładowania.
- Horyzont obejmuje target zamknięcia następnej doby, gdy kompletne sloty RCE i prognozy są dostępne; każdy koniec doby pozostaje osobną granicą SOC.
- W bilansie dodatkowym obciążeniem jest wyłącznie zaplanowany `HP_HEAT_DHW`; `HP_DHW` pozostaje w prognozie zużycia bazowego.
- Dodano regresje dla wyliczanego targetu BUY, mostka na przyszłą dobę i dodatkowego obciążenia HP.


## 0.40.7 — zachowanie celu SOC doby i ostatniego BUY

- Ostatnie pojedyncze okno BUY bieżącej doby podnosi cel ładowania do
  konfigurowalnego minimum 95% (maksymalnie do 100%); ograniczenie fizyczne
  pozostaje jawne i planer wybiera najwyższy osiągalny poziom.
- Cel końca doby oparty na średniej SOC 7/14/28 nie jest już po cichu
  zastępowany rezerwą techniczną po nieudanym przebiegu. Plan zachowuje
  osiągalny cel i raportuje shortfall.
- Dodano testy regresyjne dla pojedynczego pozostałego okna BUY i recovery
  targetu bieżącej doby.

## 0.40.6 — naprawa endpointu aktywnego bilansu

- Przywrócono jawny import `calculate_slot_energy_balance` w API. Brak importu
  powodował `NameError` na każdym odczycie `/api/status`, przez co aktywny
  bilans nie był publikowany mimo poprawnych odpowiedzi HTTP.
- Korekta bilansu: przydział PV do ładowania baterii jest teraz uwzględniany
  również po stronie zapotrzebowania.
- Dodano test regresyjny uruchamiający handler `/api/status` i sprawdzający
  wyliczony bilans aktywnego slotu.
- Weryfikacja: pełny zestaw testów i kompilacja modułów.

## 0.40.5 — rozdzielenie właścicieli planu i kontrola bilansu

- Kontrakt SOC jest liczony bezpośrednio z prognozy obciążenia/PV, rezerwy i
  fizycznej dostępności okien BUY, przed optymalizacją ekonomiczną. Dodano
  regresję dla pełnego 48-godzinnego horyzontu.
- Import RCE jest jedynym właścicielem okien BUY/SELL; planer je waliduje i nie
  zapisuje ich ponownie.
- Planer nie zapisuje kolumn końcowej alokacji PV i rekomendacji. PPD oblicza
  nadwyżkę z prognozy, obciążenia HP i PV→baterii, a następnie publikuje swój
  podział CWU/EV/eksport/ograniczenie i decyzje.
- Bilans API i diagnostyki uwzględnia obciążenie HP, wylicza fizyczny pobór
  sieci oraz sprawdza SOC i nadmierny nieplanowany import.
- `/api/plan` honoruje parametr `limit`. Wersje usług planera/PPD są zgodne z
  wydaniem.
- Weryfikacja: pełny zestaw 347 testów zaliczony.

## 0.40.4 — propagacja targetu przez wieloslotowe okno BUY

- Naprawiono dopasowanie terminu mostka SOC do końca całego okna BUY. Wcześniejsze
  sloty mostka odzyskują właściwy sufit targetu, zamiast pozostawać na niższym
  poziomie bezpieczeństwa aż do końcowych slotów zakupu.
- Dodano regresję dla targetu dobowego i wieloslotowego zakupu.

## 0.40.3 — walidacja fallbacku SOC i historia odrzuconych planów

- Końcowa walidacja korzysta z wymagań SOC faktycznie egzekwowanych przez
  ostatni dispatch; fallback może obniżyć opcjonalny, niewykonalny kontrakt
  tylko do niezależnie zweryfikowanego minimum bezpieczeństwa.
- Niezaakceptowany kandydat jest zapisywany po rollbacku w osobnej tabeli przez
  90 dni i udostępniany w API oraz panelu w zakładce „Odrzucone plany”.
  Nie trafia do planu zaakceptowanego, PPD ani wykonawcy.
- Dodano regresje walidacji kontraktu i odczytu odrzuconego przebiegu.


## 0.40.2 — zachowanie historycznego SOC target

- Usunięto stałe obniżenie historycznego SOC końca doby o 5 p.p.
- Kontrakt SOC nie jest już obcinany do trajektorii wcześniejszego przebiegu
  ekonomicznego; wykonalność rozstrzyga przebieg ograniczony wraz z istniejącą
  obsługą odzyskiwania.
- Dodano regresje dla obu przypadków.
- Wydanie nie zmienia rezerwacji bezpieczeństwa, helperów ani konfiguracji HA.

## 0.40.1 — walidacja aktywnych terminów BUY

- Końcowa walidacja planu korzysta z terminów BUY faktycznie zachowanych przez
  ostatni przebieg optymalizatora, także po fallbacku.
- Terminy jawnie poluzowane podczas odzyskiwania nie blokują już publikacji
  bezpiecznego planu; twardy wymagany SOC i limit importu pozostają sprawdzane.
- Dodano regresję obejmującą jednocześnie termin poluzowany i nadal aktywny.
- Wydanie poprawkowe do 0.40.0; bez zmian encji, helperów ani konfiguracji
  sterowania.
- Weryfikacja: 95 testów planera i terminów SOC zaliczone; kompilacja Python
  poprawna.

## 0.40.0 — spójne odzyskiwanie terminów SOC

- Po odrzuceniu niewykonalnych terminów opcjonalnego BUY końcowa kontrola SOC
  sprawdza tylko terminy nadal egzekwowane przez wybrany dispatch.
- Limit importu, niezależny wymagany SOC, rezerwa bezpieczeństwa i cel końca
  doby pozostają zachowane podczas odzyskiwania planu.
- Dodano regresję dla rozbieżności pomiędzy terminami po fallbacku a kontrolą
  publikowanego SOC.
- Zaktualizowano numer wydania w konfiguracji dodatku, aplikacji i README.
- Weryfikacja lokalna: 334 testy (331 testów usług/UI i 3 testy ochrony TOU)
  zaliczone; kompilacja modułów Python poprawna.


## 0.39.36 — zgodność przejść SOC i raportowania wyniku horyzontu

- Wynik SOC końca horyzontu zachowuje wybrany stan terminalny po odtworzeniu
  ścieżki; nie używa już stanu początkowego jako końcowego.
- Ładowanie PV poniżej kwantu SOC nie jest doliczane do baterii bez zmiany SOC.
  Walidator sprawdza bilans energii wewnętrznej baterii dla każdego slotu.
- Brak jawnego `buy_window` nie daje prawa do ładowania z sieci.
- Dodano regresje dla wyniku terminalnego, podkwantowego PV i domyślnej blokady
  BUY. Pełny zestaw testów: 328 zaliczonych.

## 0.39.35 — bezpieczne odzyskiwanie planera przy nieosiągalnym terminie BUY

- Jeśli etap `TARGET_COMMITMENT` nie znajduje wykonalnej trajektorii SOC,
  planer najpierw wyłącza sprzedaż baterii, a następnie ponawia przebieg bez
  wymuszonego terminu realizacji opcjonalnego zakupu.
- Ponowienie zachowuje wymagany SOC w każdym slocie, rezerwę bezpieczeństwa,
  cel końca doby i limit importu. Zakup z sieci nie może przekroczyć
  wymaganego SOC; ładowanie z PV nadal może przekroczyć ten poziom.
- Jeśli trajektoria pozostaje niewykonalna przy zachowaniu twardych wymagań,
  planer nadal zgłasza błąd i pozostaje w trybie fail-safe.
- Dodano test regresji fallbacku. Weryfikacja lokalna: 325 testów zaliczonych.

## 0.39.34 — odzyskiwanie z nieosiągalnego historycznego SOC końca horyzontu

- Przy błędzie `No feasible terminal SOC state for complete horizon` planner
  najpierw wyłącza sprzedaż baterii, a następnie może obniżyć wyłącznie
  historyczny cel końcowy do niezależnego SOC bezpieczeństwa.
- Dotyczy także horyzontu kończącego się w przyszłej dobie. Wymagania mostu
  SOC i minimalna rezerwa pozostają twarde; jeżeli sam poziom bezpieczeństwa
  jest nieosiągalny, przebieg nadal kończy się błędem i nie publikuje planu.
- Dodano testy kolejności fallbacku: najpierw wyłączenie sprzedaży, potem
  relaksacja celu historycznego, bez relaksacji bezpieczeństwa.
- Weryfikacja lokalna: 324 testy zaliczone; kompilacja modułów Python poprawna.

## 0.39.33 — wspólna osiągalność SOC i dispatchu bez sprzedaży baterii

- Walidator mostu SOC liczy osiągalność według tych samych zasad co retry
  planera z wyłączoną sprzedażą baterii.
- BUY nie może podtrzymywać SOC równolegle z dobrowolnym importem dla domu;
  wymagania przekraczające wspólnie osiągalną trajektorię są ograniczane do
  fizycznie wykonalnej ścieżki, a sprzedaż baterii jest wyłączana.
- Dodano regresje dla importu domu ukrywanego w BUY oraz dla trajektorii,
  której osiągalność lokalna nie zgadzała się z pełnym przebiegiem.
- Weryfikacja: 23 testy bezpieczeństwa SOC zaliczone.

## 0.39.32 — PPD nadwyżki PV dopiero przy pełnym SOC

- `soc_target` nadal ogranicza wyłącznie ładowanie baterii z sieci; ładowanie
  baterii z PV może trwać do fizycznego 100% SOC.
- Kandydackie okno `PV_CWU`/`PV_EV` jest otwierane dopiero dla slotów z
  prognozowanym SOC 100%; świeży pomiar wykonawczy poniżej 100% blokuje oba
  procesy, nawet gdy przekroczył `soc_target`.
- Zaktualizowano opis produkcyjny i kontrakt planera, usuwając sprzeczne
  reguły, które dopuszczały odbiorniki elastyczne po samym osiągnięciu targetu.
- Dodano regresje dla prognozowanego i rzeczywistego SOC poniżej 100%.
- Weryfikacja: 38 testów PPD/executora zaliczonych. Nie oznacza to instalacji
  ani odbioru wydania w Home Assistant.

## 0.39.31 — spójny target zakupu i walidacja całego przepływu

- Target wybranego BUY jest wyprowadzany z wymagania po oknie uzupełnienia; nie jest kopiowany z SOC znalezionego przez nieograniczony przebieg ekonomiczny. Ujemna cena nie powoduje sama zakupu do 100%.
- Wcześniejsze sloty tego samego mostu dziedziczą target BUY, aby dostępne PV mogło zastąpić późniejszy import.
- Resztkowe PV poniżej kwantu SOC respektuje pozostałą moc ładowania i fizyczną pojemność.
- Recovery i optymalizator nie traktują nakładających się BUY/SELL jako uprawnionego zakupu.
- PPD/executor wymagają zgodności `eligible` z jawną polityką `ALLOW/BLOCK` lub `ALLOWED/BLOCKED`.
- Poprawiono sprzeczne zapisy kontraktu dotyczące targetu >100%, limitu PV i recovery.
- Testy regresyjne obejmują zakup przy ujemnej cenie, PV przed BUY, limit mocy, nakładające się okna i niespójne uprawnienia.

## 0.39.28 — granica recovery SOC i alarm diagnostyczny

- Walidacja limitu SOC działa po recovery ograniczonym do slotów przed pierwszym przyszłym BUY; wymagania po BUY nadal odrzucają plan bez obniżania rezerwy.
- Diagnostyka uwzględnia stan runtime planera/PPD i błędy zatrzaśnięte, nawet gdy w bazie pozostaje starszy plan.
- Testy regresyjne obejmują recovery przed BUY, twardy błąd po BUY i raportowanie zdegradowanego planera.
- Kontrola spójności wersji obejmuje dokumentację i oba pliki README.


## 0.39.27 — zgodność wersji API i dodatku

- Ujednolicono wersję zgłaszaną przez API Core z wersją wydania dodatku.
- Status i endpoint `/live` raportują teraz wersję 0.39.27.


## 0.39.26 — odzyskiwanie planu po naruszeniu bufora SOC

- Jeżeli bieżący SOC jest już poniżej bufora bezpieczeństwa, planer utrzymuje
  techniczną rezerwę do pierwszego przyszłego okna BUY zamiast odrzucać cały
  przebieg jako `SOC_SAFETY_BRIDGE_UNREACHABLE`.
- W pierwszym dostępnym oknie BUY przywraca pierwotne wymaganie SOC, aby
  zaplanować możliwe uzupełnienie baterii. Planer zapisuje zakres odzyskiwania
  w audycie.
- Dodano regresję potwierdzającą, że plan z niskiego SOC zachowuje rezerwę i
  uwzględnia zakup w najbliższym oknie BUY.


Ten plik rejestruje wydania. Nie jest specyfikacją; obowiązujące reguły są w `DOCS.md` i `PLANNER_CONTRACT.md`.

## 0.39.25 — widok wykonania slotów i usunięcie Agenta AI

- Widok Wykonanie zestawia plan z wykonaniem dla slotów 15-minutowych:
  PV, zużycie, import, eksport, ładowanie i rozładowanie baterii, PV→EV oraz SOC.
- Bieżący slot jest zwracany jako `IN_PROGRESS` i oznaczony „W toku”.
  Pokazuje plan, a niewypełnione jeszcze pola wykonania pozostają puste.
  Tabela odświeża się w istniejącym cyklu 30 sekund.
- Usunięto z Core skrzynkę Agenta AI, jej API, konfigurację, panel, Worker
  add-on i integrację wyników workera z Observerem. Wbudowany AI Observer
  pozostaje bez zmian w trybie `SHADOW_READ_ONLY`.
- Nie usunięto danych historycznych: tabela wiadomości oraz rekordy
  Observera zachowują dotychczasową zawartość.
- Testy kontraktów potwierdzają pary plan/wykonanie, widoczność bieżącego
  slotu oraz pozostawienie panelu AI Observera.

## 0.39.23 — tryb bezpieczny po błędzie planera lub PPD

- Po błędzie planera, PPD albo oczekiwaniu na poprawny plan wstrzymywane są
  decyzje z poprzedniego przebiegu; executor wystawia OFF dla PV_CWU, PV_EV
  oraz HP_HEAT_DHW.
- Skrypt OFF dla HP przełącza pompę na „DHW only” i pozostawia jej zasilanie.
  Polecenia bezpieczeństwa są wysyłane także przy niedostępnej telemetrii.
- Po poprawnym przebiegu planera i PPD odrzucone są niewysłane polecenia
  awaryjne, a sterowanie wraca do bieżącego planu i istniejących override'ów.
- Zabezpieczenie nie zapisuje celów SOC ani nie zmienia reguł BUY/SELL.

## 0.39.24 — zabezpieczenie PPD i odporność rozruchu

- Przy błędzie planera/PPD lub braku poprawnego planu executor odrzuca stare
  decyzje i wystawia OFF dla PV_CWU, PV_EV oraz HP_HEAT_DHW; skrypt HP ustawia
  „DHW only” i pozostawia pompę zasiloną. Polecenia awaryjne są audytowane.
- Core nie rozpoczyna automatycznego replanu bez świeżej telemetrii. Brak albo
  nieprawidłowa migawka TOU jest traktowana jako niedostępność wejścia; ponowienia
  planera mają ograniczony backoff 30–300 s.
- AI Observer Worker 0.1.7 czeka na endpoint `/live` Core i ponawia połączenie
  co 10 s. Nie publikuje ponownie ustalenia odrzuconego lub rozwiązanego bez
  dowodu z czasu po przeglądzie.
- Zmiany nie modyfikują algorytmu SOC ani reguł BUY/SELL; dodatkowe odbiory
  pozostają wyłączone w ścieżce fail-safe.
- Dodano testy dla poleceń fail-safe, backoffu planera, nieobecnej migawki TOU,
  oczekiwania Worker na Core oraz filtrowania starych findingów.

## 0.39.22 — plan i wykonanie zestawione parami

- Widoki godzinowy i dobowy pokazują główne wielkości obok siebie: PV plan / PV wykonanie, zużycie plan / zużycie wykonanie, a następnie import, eksport, ładowanie i rozładowanie baterii oraz wynik PLN.
- Pozostałe wielkości planowane i wykonane są umieszczone po parach głównych; kolumny jakości i SOC zachowują dotychczasowe dane.
- Nagłówki są jednopoziomowe i zachowują etykiety „plan” oraz „wykon.”, dzięki czemu nie sugerują osobnych bloków planu i wykonania.
- Bieżąca godzina i doba nadal są prezentowane z wartościami narastającymi. Ograniczenie do zamkniętych rekordów pozostaje wyłącznie w widoku 15-minutowym.
- Zmiana dotyczy kolejności i nagłówków kolumn; nie zmienia obliczeń planera ani wykonania.

## 0.39.21 — czytelne zestawienie planu i wykonania oraz odpowiedzi agenta

- Widoki godzinowy i dobowy grupują kolumny w bloki „Planowane”,
  „Wykonanie narastająco” oraz „Jakość i podsumowanie”. Zachowują otwartą
  bieżącą godzinę i bieżącą dobę z dostępnym wykonaniem; filtr wyłącznie
  zamkniętych slotów nadal dotyczy tylko widoku 15-minutowego.
- Widok agenta sprawdza nowe wiadomości co 15 sekund i przebudowuje listę
  tylko wtedy, gdy zmieni się jej treść lub status. Zachowuje pozycję czytania,
  zamiast przewijać do końca przy każdym odświeżeniu.
- Worker domyślnie odbiera nowe pytania z Core co 5 sekund (wcześniej 30 s);
  ustawienie pozostaje konfigurowalne.
- Powiadomienia e-mail nie zostały włączone: w HA nie ma obecnie skonfigurowanej
  integracji/encji SMTP ani wskazanego odbiorcy. Wynik pozostaje w panelu agenta.
- Weryfikacja przed odbiorem: składnia skryptu JavaScript UI sprawdzona,
  odczyt zwrotny zmian na gałęzi potwierdzony. Nie wykonano pełnego zestawu
  testów repozytorium ani odbioru wizualnego w HA; wersje wymagają instalacji
  ręcznej i odbioru operatora.

## 0.39.20 — zakres, uwagi operatora i rozdzielenie trybów HP

- Interaktywne analizy używają domyślnie ostatnich 7 dni; jawnie wskazany
  okres w pytaniu jest respektowany w zakresie 1–28 dni.
- Agent odpowiada na konkretne pytanie bez stałej checklisty. Uwagi z
  odrzuconych TODO są informacją zwrotną; odrzucony wniosek wraca tylko przy
  nowym, wskazanym dowodzie.
- Kontekst i audyt Observera rozdzielają tryby HP_HEAT_DHW oraz HP_DHW:
  planowane okno grzania, prognozę CWU, rzeczywiste ogrzewanie i rzeczywiste
  CWU. Zużycie CWU samo w sobie nie jest dowodem pracy trybu grzania.
- Zmiany dotyczą analizy i prezentacji dowodów; planer i PPD pozostają bez zmian.

## 0.39.19 — cel końca doby i niezależna rezerwa przed PV/BUY

- Historyczny cel SOC z 7/14/28 dni obowiązuje tylko na końcu doby i ma
  tolerancję 5 punktów procentowych. Usunięto jego ponowne wymuszanie przed
  porannym SELL.
- Dodano niezależny bilans bezpieczeństwa: minimum 15% plus konfigurowalny
  bufor (domyślnie 2 p.p.), zużycie domu/HP, sprawności i niepewność prognoz.
  Potrzeby nocne mogą podnieść cel końca doby ponad średnią minus 5 p.p.
- Najbliższe BUY uwzględnia limit mocy/czasu; PV tylko nadwyżkę po odbiorach
  ograniczoną mocą ładowania. Końcowy kontrakt odejmuje rzeczywisty przydział
  zakupu, a nie całe potencjalne okno.
- Rezerwa bezpieczeństwa pozostaje wymagana we wszystkich przebiegach.
  Fallback usuwa sprzedaż przed obniżeniem niewykonalnego celu historycznego;
  nie może znieść rezerwy. Niewykonalna rezerwa daje jawny błąd zamiast
  publikacji niebezpiecznego wariantu.
- Testy obejmują przejście północy, poranny SELL, krótkie i pominięte BUY,
  opóźnione PV, moc ładowania, HP, niewykonalność i stabilność przeliczeń.
- Weryfikacja: 320 testów OK, `compileall` i `git diff --check` OK.
  Dodatkowo wykonano izolowane porównanie bilansu SOC na migawce 130
  aktualnych slotów HA; nie jest to pełny odbiór planera ani wykonania.
- Zmiana wymaga instalacji dodatku; odbiór na produkcji nie został wykonany.

## AI Observer Worker 0.1.4 — naprawa niepoprawnego JSON

- Gdy model zwróci niepoprawny JSON albo odpowiedź niezgodną z kontraktem,
  worker wykonuje jedną próbę naprawy formatu i ponownie waliduje wynik.
- Niepoprawna odpowiedź nie jest wykonywana ani zapisywana do Observera.
  Po nieudanej naprawie worker zapisuje w logu przyczynę walidacji; kolejny
  cykl może ponowić analizę, ponieważ watermark nie jest przesuwany.
- Dodano testy udanej i nieudanej naprawy odpowiedzi.
- Wersja Core pozostaje 0.39.18; wersja workera: 0.1.4.

## 0.39.18 — siedmiodniowa analiza Observera

- Observer Core pobiera maksymalnie 7 dni historii. Przeglądy zdarzeń obejmują
  tylko sloty zapisane po watermarku poprzedniego przebiegu, aby nie ponawiać
  tych samych historycznych błędów; trendy nadal liczone są z całego okna.
- Worker prosi o kontekst 7-dniowy podczas przeglądu cyklicznego i zapamiętuje
  watermark slotów. Odpowiedzi na pytania operatora zachowują kontekst do 28 dni.
- Obie ścieżki pozostają tylko do odczytu. Wersje: Core 0.39.18, Worker 0.1.3.

## 0.39.17 — TODO dostępne w kontekście projektu

- Konektor Core udostępnia filtrowanie listy TODO po statusie, w tym
  `ACCEPTED`, aby czaty projektu mogły pobrać sugestie skierowane do analizy.
- Read-only kontekst agenta zawiera do 25 TODO z opisem, dowodami, statusem
  oraz notatką operatora. Szczegóły są ograniczone, aby utrzymać odpowiedź
  w rozsądnym rozmiarze. Worker przekazuje je dalej do analizy.
- `ems_gpt_core_todo` pozostaje jedynym źródłem prawdy; nie powstaje druga lista.
  Akceptacja kieruje sugestię do analizy i ewentualnej propozycji zmiany
  projektu. Nie uruchamia zmian Core, planera ani urządzeń.
- Dokumentacja wskazuje ścieżkę konektora
  `api/todo?status=ACCEPTED&limit=10` dla kolejnych czatów EMS-GPT.
- Wersja Core: 0.39.17; Worker: 0.1.2. Dodano test filtra API oraz testy
  obecności TODO w kontekście Core i workera.

## 0.39.16 — ciągłość prognozy PV przy zmianie miesiąca i awarii źródła

- Prognoza slotowa używa kompletnego profilu bieżącego miesiąca lub,
  przy jego braku, najbliższego kompletnego miesiąca z historii. Wybór
  uwzględnia cykliczny kalendarz grudzień–styczeń i jest zapisywany w audycie.
- Zachowano osobne prognozy i korekty PV1/PV2 oraz ich sumy energii.
- Przy chwilowym braku źródła PV lub profilu zachowywana jest kompletna
  prognoza zapisana w SQL. Brakujące sloty mogą zostać odtworzone z ostatniej
  poprawnej migawki zaakceptowanego, opublikowanego planu dla tych samych
  znaczników czasu. Dane wykonania i kompletne prognozy nie są nadpisywane.
- Planer odrzuca brakujące, ujemne, nienumeryczne lub niespójne prognozy PV
  przed obliczeniami i publikacją. Rzeczywiste zero źródła jest dozwolone;
  brak danych nie jest zamieniany na zero.
- Testy obejmują wszystkie zmiany miesiąca, sumy PV1/PV2, zachowanie SQL,
  odzyskanie właściwej migawki oraz walidację danych wejściowych.
- Nie zmieniono algorytmu SOC, ekonomiki ani zasad BUY/SELL; zachowano
  poprawkę odczytu minionych okien HP z 0.39.15.

## 0.39.15 — odblokowanie planera przy brakach historii HP

- Usunięto krytyczną blokadę `INVALID_BOOLEAN:heat_pump_window:None`
  podczas odczytu minionych slotów ogrzewania.
- Do wykonanego ogrzewania zaliczane są wyłącznie znane okna opublikowanego
  planu. Slot nieopublikowany lub z brakującą flagą HP nie daje zaliczenia
  ogrzewania i nie przerywa kolejnego planowania.
- Braki są jawnie rejestrowane w `hp_elapsed_plan_history_missing`; odczyt
  nie zmienia historii i nie osłabia walidacji flag bieżącego planu.
- Dodano test regresyjny odczytu SQL i dalszej optymalizacji ogrzewania,
  granic dnia/slotu, nieopublikowanych okien i odrzucania błędnych flag.
- Zachowano ekonomię sprzedaży baterii i limit importu według wymaganego SOC.

## 0.39.14 — limit importu według wymaganego SOC

- Egzekutor podczas aktywnego ładowania sprawdza `soc_charge_target_pct`
  (z aliasem zgodnościowym `soc_target_pct`) i zatrzymuje import natychmiast
  po osiągnięciu wymaganego celu, niezależnie od wyższego `soc_end_plan_pct`.
- Brak targetu w opublikowanym planie bezpiecznie zatrzymuje import. Kontrola
  eksportu nadal używa osobnego końcowego SOC slotu.
- Zachowano kontrolę ekonomii `SELL_BAT` z 0.39.13. Testy używają
  przykładowych danych bez stawek przedstawianych jako reguły produkcyjne.
- Dodano regresję dla rozbieżności między targetem ładowania a SOC końcowym.

## 0.39.12 — rozszerzony audyt AI Observera

- Observer uruchamiany po analizie okresowej przegląda do 28 dni zamkniętych
  slotów oraz do 96 przyszłych slotów planu.
- Dodano audyt eksportu przy cenie <= 0, importu poza BUY, powtarzalnego
  niedoszacowania PV1/PV2/PV łącznie i zużycia, okien HP oraz SOC na zamknięciu
  doby i zgodności planu z wymaganym SOC.
- TODO zawiera zakres sprawdzonych danych, wykryty błąd, próg, sloty/pomiary,
  wniosek i rekomendację; alarm krytyczny trafia od razu do statusu OPEN.
- Dodano osobny worker LLM uruchamiany poza Core. Po nowym przebiegu analityki
  zapisuje analizę do AI Observer/TODO; obsługa skrzynki pytań pozostaje
  odrębną funkcją.
- Worker i Core Observer pozostają `SHADOW_READ_ONLY`: nie zapisują planu, PPD,
  ustawień ani poleceń. Wymagają osobnej konfiguracji i nie uruchamiają się
  automatycznie po ustawieniu tokenu API.
- Testy obejmują wykrywanie naruszeń, próg szumu technicznego i wymóg
  powtarzalności dla niedoszacowania prognozy.

## 0.39.11 — kanał komunikacji z agentem AI

- Dodano trwałą skrzynkę pytań i odpowiedzi operatora z osobnym uwierzytelnieniem
  tokenem agenta. Agent może pobierać wiadomości, odczytywać ograniczony
  kontekst przyszłych slotów, wykonania, analityki i Observera oraz zapisywać
  wyłącznie odpowiedź na przejęte pytanie.
- Agent nie otrzymuje adapterów planera, PPD, wykonawcy, usług Home Assistant,
  poleceń ani konfiguracji sterowania. Kontekst ma jawny tryb tylko do odczytu.
- Dodano zakładkę `Agent AI` do panelu operatora oraz testy cyklu wiadomości
  i izolacji uprawnień.
- Sam token włącza API agenta, ale nie uruchamia modelu ani procesu worker.
  Kontrakt integracji opisano w `docs/AI_AGENT.md`.

## 0.39.10 — rzeczywista nadwyżka mimo rozbieżności planu SOC

- PPD uwzględnia świeży pomiar PV, zużycia i SOC przy otwieraniu najbliższego
  okna CWU/EV, gdy planowany SOC lub przydział nadwyżki odbiega od pomiaru.
  Prognoza nadal wyznacza dalszy plan.
- Executor może uruchomić CWU/EV w bieżącym slocie przy rzeczywistej nadwyżce
  i osiągniętym target SOC, nawet gdy wcześniejsza prognoza oznaczyła slot
  jako `BLOCK`. Zachowuje progi mocy, histerezę, ręczne `OFF` i wymóg świeżych
  danych.
- Skrypt Home Assistant kończący import nie zapisuje już sztywnych wartości
  SOC 20/20/40/40/40/30. Przywracanie korzysta z konfiguracji executora.

## 0.39.9 — prognoza nie blokuje odbioru rzeczywistej nadwyżki

- Wspólne okno `PV_CWU` i `PV_EV` otwiera się po osiągnięciu targetu,
  gdy plan wykazuje istotną dodatnią nadwyżkę PV. Nie wymaga już, aby
  prognoza slotu przekraczała próg startowy CWU lub EV.
- Progi 2,0/1,5 kW, pierwszeństwo CWU, histereza, świeża telemetria
  i kontrola bieżącego SOC pozostają w wykonawcy. Słaba prognoza nie
  zablokuje odbiorników przy rzeczywistej nadwyżce i niedodatniej cenie
  sprzedaży.

## 0.39.8 — wspólne okno PV_CWU/PV_EV i priorytet runtime

- PPD publikuje wspólne okno dopuszczenia odbiorów elastycznych po osiągnięciu
  targetu. Osobne progi prognozy nie mogą już dać EV=ALLOWED przy CWU=BLOCKED.
- Wewnątrz wspólnego okna executor stosuje rzeczywistą telemetrię i osobne
  progi ON/OFF: najpierw CWU 2,0 kW, następnie EV 1,5 kW z pozostałej mocy.
- Zachowano histerezę, tryby ręczne oraz brak wpływu CWU/EV na target i load.

## 0.39.7 — odbiory PV po osiągnięciu targetu

- Po osiągnięciu opublikowanego targetu runtime guard liczy energię dostępną
  dla `PV_CWU/PV_EV` jako `PV - load`, bez odejmowania dalszego ładowania
  baterii ponad target.
- Włączenie CWU/EV naturalnie zmniejsza moc ładowania baterii; target pozostaje
  bramą odczytywaną przez executor i nie jest modyfikowany.
- Zachowano kolejność CWU przed EV, progi 2,0/1,5 kW oraz histerezę.
- Nie zmieniono obliczeń SOC target, SOC required, floor ani trajektorii SOC.

## 0.39.6 — niezależne procesy sprzedaży baterii i PV

- Zastąpiono niejednoznaczną nazwę procesu PPD `BATTERY_EXPORT` nazwą
  `SELL_BAT`; istniejące rekordy procesów są migrowane przy starcie.
- Dodano niezależny proces informacyjny `SELL_PV`. Każdy z procesów sprzedaży
  ma dwie osobne osie: politykę `ALLOWED/BLOCKED` oraz wykonanie `ON/OFF`.
  Dodatnia cena pozwala na `SELL_PV=ALLOWED`, a cena mniejsza lub równa zero
  daje `SELL_PV=BLOCKED`; obecność nadwyżki niezależnie ustala ON/OFF.
- `SELL_PV` nie uruchamia skryptów baterii. Dotychczasowe skrypty eksportu
  baterii są przypisane wyłącznie do `SELL_BAT`.
- Sprzedaż baterii nie przecina już okna `PV_CWU/PV_EV`; odbiory elastyczne
  korzystają z niezależnej nadwyżki PV i zachowują priorytet przed sprzedażą PV.
- Nie zmieniono targetu, required, floor ani trajektorii SOC.

## 0.39.5 — przywrócenie priorytetu nadwyżki PV

- Przywrócono stałą kolejność wykorzystania PV: odbiory domu wraz z HP,
  ładowanie baterii, PV_CWU, PV_EV, a dopiero potem eksport pozostałego PV.
  Cena możliwego eksportu PV nie może już blokować PV_CWU ani PV_EV.
- Sprzedaż baterii jest bezwzględnie wykluczona przy cenie sprzedaży mniejszej
  lub równej zero: podczas wyznaczania okien, w optymalizatorze oraz w końcowej
  walidacji opublikowanego przepływu.
- Nie zmieniono obliczeń SOC target, SOC required, podłóg ani trajektorii SOC.
- W trybie AUTO wykonawca przepuszcza `PV_CWU` i `PV_EV` dopiero po kontroli
  świeżej telemetrii: rzeczywistego PV, load, ładowania baterii i osiągnięcia
  opublikowanego targetu. CWU ma pierwszeństwo, EV otrzymuje wyłącznie
  pozostałość, a brak danych lub zanik nadwyżki wymusza stan OFF.
- Dodano histerezę wykonawczą oraz osobne wersjonowanie przejść ON/OFF w slocie.
  Odbiory elastyczne pozostają poza load i nie zmieniają żadnej wartości SOC.

## 0.39.4 — ekonomika sprzedaży, przywracanie SOC i historia targetu

- Plan z `SELL_BAT` przechodzi dodatkową symulację bez sprzedaży przy tym samym
  horyzoncie, prognozie i wymaganym SOC. Weryfikacja uwzględnia wybrane sloty
  ładowania i ich ceny, wartość energii pozostającej w baterii oraz dodatkowy
  import dla domu. Niekorzystny wariant jest ponownie planowany bez sprzedaży.
- Wynik i przyczyna odrzucenia są zapisywane w zdarzeniu
  `battery_sale_counterfactual`.
- Po restarcie znacznik przywracania programu falownika nie zawiera już
  dawnego SOC. Executor odczytuje obowiązującą wartość z bieżących opcji
  dodatku; stary plik z zapisanym `20%` jest traktowany jako sam znacznik.
- Nieukończony, ciągły horyzont historii targetu otrzymuje stan `OCZEKUJE`,
  pozostaje w zakładce historii i nie zwiększa licznika próbek nieważnych.
  Przerwany horyzont nadal jest oznaczany jako nieważny.

## 0.39.3 — bazowe zużycie bez HP i historyczna moc ogrzewania

- Awaryjna prognoza zużycia bazowego odejmuje rzeczywistą energię pompy ciepła
  i EV, więc odbiory sterowane nie są drugi raz dodawane do bilansu planera.
- Planowana moc ogrzewania korzysta z ważonej średniej rzeczywistych aktywnych
  slotów HP z okien 7/14/28 dni, z tymi samymi wagami co target SOC.
- Przy braku historii startowy fallback HP wynosi 1,5 kW. Planer zapisuje źródło,
  liczbę próbek i wynikową moc w zdarzeniu audytowym.

## 0.39.2 — terminalny fallback we wszystkich przebiegach planera

- Wspólna obsługa niewykonalnego terminalnego SOC obejmuje teraz także iteracje
  zabezpieczeń TOU, ich końcową walidację oraz przebieg `TARGET_COMMITMENT`.
- Każdy z tych etapów najpierw ponawia obliczenia bez `SELL_BAT`, a dla bieżącej
  doby publikuje najwyższy fizycznie osiągalny SOC zamiast wycofywać cały plan.
- Dodano nazwę etapu do zdarzeń audytowych, aby kolejna niewykonalność wskazywała
  dokładne miejsce bez analizy stosu wyjątków.

## 0.39.1 — przywrócenie fallbacku terminalnego SOC

- Błąd `No feasible terminal SOC state for complete horizon` ponawia plan bez
  `SELL_BAT`, przywracając zasadę bezpieczeństwa wprowadzoną w 0.38.3.
- Jeżeli po wyłączeniu sprzedaży cel końcowy bieżącej doby nadal jest fizycznie
  nieosiągalny, planer publikuje najwyższy osiągalny SOC i jawny niedobór zamiast
  wycofywać cały plan. Dzięki temu może opublikować także `HP_HEAT_DHW`.
- Cele końcowe przyszłych dób pozostają twarde i nie korzystają z fallbacku.

## 0.39.0 — jedno źródło konfiguracji i ochrona porannego SOC

- Zastąpiono `deye_program_soc_baseline_json` sześcioma osobnymi opcjami
  dodatku. Programy 1–5 mają wartość 10%, program 6 — 30%. Panel aplikacji nie
  przechowuje drugiej kopii tych parametrów, a dawna wartość runtime jest
  jawnie ignorowana.
- Encja rzeczywistej temperatury ogrodu jest opcją dodatku
  `garden_temperature_entity`; nie jest już wpisana na sztywno w `app.py`.
- Widok Daily nie wykonuje globalnego zliczania wszystkich dób i nie pokazuje
  pól `Doby razem`, `Doby do nauki` ani `Doby poza nauką`.
- Przed rozpoczęciem porannego okna SELL planer wymaga historycznego targetu
  końcowego SOC danej doby. Bilans wsteczny zachowuje dodatkowo energię na
  nocne odbiory, dlatego target północy nie może zostać zużyty przed porannym
  szczytem RCE.

## 0.38.9 — ochrona SOC po sprzedaży i kontrolowany most do BUY

- Sprzedaż z baterii zachowuje bazowy SOC aktywnego programu TOU oraz energię
  potrzebną odbiorom do chwili wejścia kolejnego, niższego programu. Planner
  nie może już sprzedać dokładnie do 40% i wymusić później importu dla domu.
- Programy 5 i 6 mogą zostać tymczasowo obniżone wyłącznie wtedy, gdy ten sam
  opublikowany plan zawiera rzeczywisty zakup do baterii w ciągu maksymalnie
  180 minut oraz bezpieczne zamknięcie doby co najmniej na `soc_required`.
- Executor prowadzi próg programu 5/6 za ilościową trajektorią SOC, wyłącza
  ładowanie programu podczas mostu i przywraca bazowe wartości po utracie
  warunków, zmianie planu lub zakończeniu zakupu.

## 0.38.8 — bezpieczna migracja relacji `slot_id`

- Zastąpiono pełne, restartowe `UPDATE JOIN` migracją wykonywaną partiami dobowymi.
- Przed backfillem tworzone są indeksy dla `slot_id/slot_start` oraz kalendarza lokalnych slotów.
- Po każdej partii wykonywany jest commit; błąd powoduje rollback bieżącej partii, a kolejny start bezpiecznie wznawia migrację.
- Po pełnym zakończeniu zapisywany jest trwały marker `slot_id_backfill_batched_0_38_8`; kolejne restarty nie powtarzają aktualizacji historycznej.
- Połączenie używane przez migrację ma lokalnie wydłużony timeout 120 s, bez zmiany zwykłych połączeń runtime.
- Dodano test regresyjny symulujący 730 dni historii i 5 110 krótkich partii.

## 0.38.7

- Naprawiono ostatni etap ochrony `BATTERY_IMPORT`: `planned_buy_kwh` pobrane z
  MariaDB jest teraz konwertowane jako skalar SQL, a nie jako obiekt stanu Home
  Assistant. Poprawny zakup nie jest już odrzucany z
  `IMPORT_PLAN_OR_SOC_UNAVAILABLE` mimo obecnej energii planu, targetu i SOC.

## 0.38.6

- Executor wiąże ochronę `BATTERY_IMPORT` z dokładnym `plan_run_id` zapisanym
  w wersji komendy. Nie może już odrzucić poprawnego zakupu jako
  `IMPORT_PLAN_OR_SOC_UNAVAILABLE` wskutek odczytu innego rekordu tego samego
  slotu z `planned_buy_kwh=NULL`.
- Obserwacja `PV_CWU` korzysta ze stanu rzeczywiście sterowanej grzałki
  `light.sm_pro_3248d_1_grzalka_cwu`. Autonomiczne grzanie CWU przez pompę
  ciepła nie jest już klasyfikowane jako ręczne uruchomienie `PV_CWU`.
- Obserwacja `BATTERY_EXPORT` obejmuje wyłącznie rozładowanie przypisane do
  rzeczywistego eksportu sieciowego. Autokonsumpcja bateria→dom nie jest już
  klasyfikowana jako ręczna sprzedaż.

## 0.38.5

- Naprawiono klasyfikację wykonania `BATTERY_IMPORT`: ładowanie baterii z PV
  nie jest już oznaczane jako ręczne uruchomienie importu. Obserwowana energia
  procesu obejmuje wyłącznie część dodatniego importu sieciowego pozostałą po
  pokryciu rzeczywistego deficytu odbiorów i jest ograniczona zmierzonym
  ładowaniem baterii.

## 0.38.4

- Konfiguracja aplikacji zawiera teraz dziesięć jawnych odniesień do skryptów
  `ON/OFF` executora dla `BATTERY_IMPORT`, `BATTERY_EXPORT`, `PV_CWU`, `PV_EV`
  oraz `HP_HEAT_DHW`. Pola mają domyślne wartości odpowiadające istniejącym
  encjom `script.ems_gpt_core_*` i można je edytować w panelu konfiguracji.
- Executor korzysta z jawnych pól jako źródła prawdy. Dotychczasowy
  `connector_service_map_json` pozostaje wyłącznie fallbackiem migracyjnym.

## 0.38.3

- Jeżeli sprzedaż z baterii koliduje z historycznym celem SOC końca doby,
  planer najpierw przelicza cały horyzont bez `SELL_BAT`. Bateria nadal może
  zasilać odbiory domu; blokowany jest wyłącznie celowy eksport jej energii.
- Replan po ostatnim wykonalnym oknie uzupełnienia nie odrzuca już całego
  planu, gdy historyczny cel końca bieżącej doby stał się fizycznie
  nieosiągalny. Cel pozostaje publikowany, a planer zapisuje jawny shortfall i
  wybiera najlepszą wykonalną trajektorię.
- Zwolnienie niewykonalnej granicy dotyczy wyłącznie konkretnej doby; cele
  kolejnych dób pozostają twardymi ograniczeniami.

## 0.38.2

- Historyczna prognoza końcowego SOC 7/14/28 jest twardą minimalną granicą
  zamknięcia każdej doby w horyzoncie, a nie wyłącznie ostatniej doby planu.
  Przy obecnej średniej około 40% planer nie może publikować końca dnia około 20%.
- BUY pozostaje zakupem energii do baterii: nie może powstać wyłącznie dla
  zużycia domu, a energia ładowania musi być co najmniej równa dobrowolnej
  części zasilania odbiorów z sieci. Poza BUY pozostaje tylko techniczny ślad
  kwantyzacji albo import nieunikniony z powodu rezerwy lub limitu mocy.

## 0.38.1

- Naprawiono interpretację bazodanowego zera dla `heat_pump_window`: PPD nie
  może już zamienić wartości `0`, `"0"` ani `b'\\x00'` na rekomendację `ON`.
- Executor niezależnie sprawdza opublikowane okno planera przed utworzeniem i
  przed wysłaniem komendy `HP_HEAT_DHW=ON`; niespójność działa fail-closed.
- Energia planowana procesu HP jest prezentowana jako zero, gdy opublikowane
  okno HP jest wyłączone; historyczna energia CWU nie udaje już ogrzewania.
- Usunięto uproszczone, zdublowane walidacje importu domu z końca planera i z
  PPD. O fizycznie nieuniknionym imporcie decyduje wyłącznie optymalizator,
  który uwzględnia limit 5 kW, dostępną energię, rezerwę i sprawność baterii.
  Import wynikający z przekroczenia mocy rozładowania nie odrzuca już planu po RCE.

## 0.38.0

- Rozdzielono odpowiedzialność planera, PPD i executora. Planer pozostaje
  jedynym właścicielem ilościowych przebiegów `BATTERY_IMPORT`,
  `BATTERY_EXPORT` i `HP_HEAT_DHW`, ponieważ procesy te wpływają na bilans,
  trajektorię SOC i target.
- PPD nie przelicza już ekonomiki importu ani eksportu baterii i nie nadpisuje
  polityk sieciowych planera. Publikuje zamrożone rekomendacje do executora.
- PPD odrzuca publikację, jeżeli `BUY_ALLOWED` nie zgadza się z ilościowym
  `planned_buy_kwh` albo `SELL_BAT` z `planned_sell_kwh`; zerowy plan zakupu nie
  może zostać ukryty pod aktywną decyzją automatyczną.
- Widok Procesy rozdziela rekomendację planera, stan planowany, tryb
  `AUTO/FORCE_ON/FORCE_OFF`, stan efektywny oraz planowaną energię. Wiersz
  `BATTERY_IMPORT` z zerową energią jest prezentowany jako plan `OFF`, a ręczna
  blokada HP nie jest już mylona z rekomendacją planera `ON`.
- Planer nie odczytuje już `ems_gpt_core_process_decisions` ani override'ów.
  Minione sloty HP rozlicza według własnego wcześniej opublikowanego planu;
  również brak telemetrii nie usuwa zaplanowanego slotu z ciągłości cyklu.
  Różnice ręczne i rzeczywiste pozostają odchyleniem wykonania.
- `AUTO`, `FORCE_ON` i `FORCE_OFF` pozostają wyłącznie w warstwie wykonawczej.
  Nie zmieniają wstecz planu ani targetu.
- `PV_CWU` i `PV_EV` pozostają niezależną alokacją PPD po zamrożeniu targetu.
- Kwalifikacja temperaturowa `HP_HEAT_DHW` korzysta z rzeczywistych zapisów
  `sensor.klimat_w_ogrodzie_temperature`, a nie z prognozy `weather.dom`.
  Wymagane są co najmniej 3 zapisy z okna 00:00–06:00, dzięki czemu częściowa
  awaria HA nie blokuje planu, ale zbyt mała próbka nadal działa fail-closed.
- Średnie końcowego SOC 7/14/28 dni są liczone z trzech niezależnych okien
  kompletnych dób bez awarii, bez zależności od 7-dniowego zakresu odbudowy
  tabel agregacyjnych.
- Dodano regresje kontraktu planer→PPD oraz niezależności planera od PPD.

## 0.37.8

- Aktywne `FORCE_OFF` procesu `HP_HEAT_DHW` blokuje teraz również automatyczne okna planera, a nie tylko wykonanie komendy.
- Przycisk `Wyłącz` wymusza `heat_pump_window=0` i usuwa obciążenie HP z planu; dopiero `Auto` przywraca kwalifikację temperaturową.
- Usunięto rozbieżność, w której wykonanie miało `OFF`, lecz tabela Procesy nadal publikowała `HP_HEAT_DHW=ON / TAK`.

## 0.37.7

- Naprawiono klasyfikację wykonania `HP_HEAT_DHW`: zwykła energia przygotowania CWU nie jest już doliczana do energii ogrzewania domu.
- Tryb `DHW only` nie może już zostać zapisany jako zewnętrzne/ręczne `HP_HEAT_DHW=ON` i przeniesiony do kolejnych przebiegów planera.
- Stan procesu ogrzewania wynika wyłącznie z energii obiegu CO; energia CWU pozostaje raportowana oddzielnie.

## 0.37.6

- Publikacja bieżących cen jest ponawiana co minutę aż do potwierdzenia obu helperów; pojedynczy błąd HA przy otwarciu slotu nie pozostawia już ceny nieaktualnej przez cały slot.
- Po `input_number.set_value` Core odczytuje helper i sprawdza zapisaną wartość. Diagnostyka pokazuje oczekiwaną i rzeczywistą wartość oraz zakres `min`/`max` helpera.
- Wynik ostatniej próby publikacji jest dostępny w stanie aplikacji jako `current_prices`.

## 0.37.5

- Planer nie dziedziczy już `heat_pump_window=1` z poprzedniego planu; każdy przebieg rozpoczyna ocenę HP od `NIE`.
- Próg HP ponownie pochodzi wyłącznie z ustawienia panelu `night_heating_threshold_c`.
- Bieżąca cena zakupu jest zapisywana wyłącznie do istniejącej encji `input_number.ems_gpt_cena_zakupu_biezaca`.
- Usunięto równoległą publikację cen do `sensor.gpt_ems_*`; Core aktualizuje tylko dwa istniejące helpery i nie tworzy duplikatów encji.

## 0.37.4

- Próg uruchomienia `HP_HEAT_DHW` jest pobierany z helpera `input_number.temperatura_nocna_pompy_ciepla`; brak lub niedostępność helpera blokuje automatyczne ogrzewanie.
- Bieżące ceny są publikowane bezpośrednio do kanonicznych sensorów `sensor.gpt_ems_cena_zakupu` i `sensor.gpt_ems_cena_sprzedazy`. Zapis do dotychczasowych helperów pozostaje zgodnościowy i jego błąd nie blokuje sensorów.

## 0.37.3

- Naprawiono wykonawcę `HP_HEAT_DHW`: automatyczny stan `OFF` z opublikowanego planu nie jest już pomijany, gdy sprężarka nadal pracuje. Tylko jawny `FORCE_ON` może utrzymać ogrzewanie poza zaplanowanym oknem.
- Usunięto błędne przejmowanie trwającego cyklu EMS jako sterowania zewnętrznego po 30 minutach pracy.

## 0.37.2

- Przywrócono twarde dzienne okno automatycznego `HP_HEAT_DHW`.
- W dni robocze i weekend ogrzewanie może rozpocząć się najwcześniej o 07:00,
  bezpośrednio po zakończeniu porannego okna `SELL`.
- Okno kończy się najpóźniej o 19:00 albo wcześniej, przed początkiem
  wieczornego `SELL`; żaden slot `SELL` nie może uruchomić ogrzewania.
- Okna `BUY` nie wpływają na początek ani koniec okna pompy ciepła.
- Energia `HP_HEAT` jest dodawana do bilansu i targetu BUY wyłącznie po
  spełnieniu skonfigurowanego progu nocnej temperatury. Kwalifikacja wymaga
  kompletnych 24 próbek prognozy 00:00–06:00; brak danych, niepełna prognoza
  oraz temperatura równa lub wyższa od progu dają `HP_HEAT=0`.
- Optymalizator otrzymuje wyłącznie sloty należące do okna. Ręczne `Włącz`
  pozostaje nadrzędnym poleceniem operatora.

## 0.37.1

- Naprawiono `No feasible SOC state at horizon slot` po wdrożeniu 0.37.0.
- Kontrakt `SOC required` korzysta teraz z faktycznych przepływów baterii,
  więc nie zalicza nieuniknionego poboru sieciowego jako energii, którą
  bateria musi posiadać przed najbliższym oknem uzupełnienia.
- Wymagany SOC jest ograniczony do fizycznie osiągalnej trajektorii bez
  dobrowolnej sprzedaży; przyszłe okno BUY/PV nie tworzy wymagania wcześniej,
  niż energia może zostać dostarczona.
- Dodano regresję startu na rezerwie oraz zachowano test 48 h / 192 slotów.

## 0.37.0

- Przebudowano logikę SOC na cztery niezależne kontrakty: rezerwę fizyczną,
  ciągły `SOC required`, cel ładowania BUY i floor sprzedaży.
- `SOC required` jest liczony wstecz z dokładnie przydzielonych kWh PV/BUY;
  samo okno uzupełnienia nie resetuje już wymagania do 15%.
- Usunięto oscylacyjną pętlę targetu. Plan powstaje deterministycznie w dwóch
  przebiegach: ekonomicznym i kontraktowym.
- Minimalny wymagany SOC jest egzekwowany w każdym slocie, a cel ładowania
  wyłącznie kończy import do baterii w BUY.
- PPD pozostaje tylko czytelnikiem planu i odrzuca ukryty import na zużycie,
  zamiast oznaczać go jako `NEUTRAL`.
- Dodano kolumny `soc_reserve_pct`, `soc_required_pct`,
  `soc_charge_target_pct` i `soc_sale_floor_pct`; stare pola pozostają aliasami
  zgodności podczas migracji.

## 0.36.15

- Naprawiono regresję 0.36.14, w której obsługa cyklu ścieżek BUY wracała
  do planu bez kontraktu targetu i mogła obniżyć SOC przez około 22% do
  technicznej rezerwy 15%.
- Przy oscylacji zachowywany jest ostatni wykonalny plan policzony z pełnym
  mostem energetycznym oraz jego terminami osiągnięcia targetu.
- Plan bazowy bez targetów nie jest już publikowany jako rozwiązanie awaryjne.

## 0.36.14

- Naprawiono błąd `SOC_TARGET_PATH_OSCILLATION`, w którym dwa wykonalne
  zestawy slotów BUY naprzemiennie zmieniały się po przeliczeniu targetu.
- Przy wykryciu cyklu planer używa stabilnego, pełnohoryzontowego wyniku
  ekonomicznego, który już spełnia bilans fizyczny i terminalny SOC.
- Targety wykonawcze dla BUY i SELL są wtedy wiązane z zaakceptowanym SOC
  końcowym tych przepływów; oscylacja i wybrana ścieżka są zapisywane w
  diagnostyce zamiast przerywać każdy replan.

## 0.36.13

- Naprawiono krytyczny błąd, w którym niewykonalny wariant `PV_FIRST`
  przerywał cały replan komunikatem `No feasible SOC state`.
- `PV_FIRST` jest wariantem alternatywnym: gdy nie da się go wykonać przy
  aktualnym SOC i ograniczeniach mocy, planer odrzuca wyłącznie ten wariant,
  publikuje wcześniej zweryfikowany plan `STANDARD` i zapisuje powód
  odrzucenia w diagnostyce.

## 0.36.12

- Dodano wariant planu `PV_FIRST`. Jeżeli drogi wcześniejszy zakup zajmuje
  pojemność, a pobliska nadwyżka PV byłaby sprzedawana taniej, target końca
  okna BUY jest obniżany wyłącznie o energię możliwą do bezpiecznego
  przesunięcia na PV bez zejścia poniżej rezerwy przed jego nadejściem.
- Planer porównuje pełny wynik PLN wariantu standardowego i `PV_FIRST` przy
  identycznym SOC początkowym i terminalnym, po czym publikuje wariant
  ekonomicznie lepszy. Wyniki i wybór zapisuje diagnostyka przebiegu.
- `Daily` ponownie zapisuje rzeczywiste godziny początku i końca produkcji PV,
  również podczas odbudowy historycznej.
- Widok `Daily` pokazuje liczbę wszystkich dób, dób dopuszczonych do uczenia
  i rekordów otwartych lub odrzuconych.
- Dla każdej doby zapisano średnie rzeczywistego SOC końcowego z 7, 14 i 28
  dni, liczebności prób oraz ważoną prognozę terminalnego SOC.

## 0.36.11

- Wydzielono PPD jako osobny przebieg uruchamiany dopiero po atomowej
  publikacji planu. PPD otrzymuje własny `ppd_run_id` i jawny status w tabeli
  przebiegów modułów.
- Planer nie zapisuje już decyzji wykonawczych. PPD czyta wskazany
  `plan_run_id`, nie może zmieniać SOC ani targetu i zapisuje wyłącznie
  polityki, rekomendacje, elastyczny podział nadwyżki PV oraz decyzje procesów.
- Executor wersjonuje polecenia parą `plan_run_id` + `ppd_run_id`, dlatego nie
  wykona decyzji pochodzącej z innego przebiegu PPD.
- Bliskie okno PV może teraz usunąć wcześniej wybrany poranny BUY. Iteracje
  targetu zastępują zbiór zakupów aktualnym wynikiem zamiast kumulować go;
  oscylacja BUY–PV kończy przebieg bez publikacji.

## 0.36.10

- Zamknięto lukę, w której minimalny krok ładowania `+0,25% SOC` pozwalał
  zasilać znacznie większe bieżące zużycie domu z sieci w oknie BUY.
- W każdym celowym slocie BUY energia kierowana do baterii musi być co
  najmniej równa dobrowolnemu importowi na zużycie. Import technicznie
  nieunikniony po osiągnięciu minimalnego SOC pozostaje dozwolony.
- Panel automatycznie włącza kolumny `SOC początek` i `SOC koniec` w zapisanych
  wcześniej konfiguracjach widoków Godzinowe i Dobowe, zachowując pozostałe
  preferencje kolumn użytkownika.

## 0.36.9

- Usunięto krytyczny mechanizm `SOC_HOLD_FOR_FUTURE_SALE`, który mógł
  zasilać bieżące odbiorniki z sieci i sztucznie utrzymywać stały SOC baterii
  w oczekiwaniu na późniejszą sprzedaż.
- Usunięto rekomendację „Ochrona SOC przed sprzedażą”. Poza celowym
  ładowaniem w oknie BUY import odbiorników jest dopuszczalny wyłącznie jako
  fizycznie nieunikniony przepływ po osiągnięciu technicznego minimum SOC.
- Autokonsumpcja z baterii nie jest blokowana przez przyszłe okno sprzedaży;
  każdy slot nadal musi spełnić pełny bilans energii.

## 0.36.8

- Agregacje godzinowe i dzienne zapisują rzeczywisty `SOC początek` oraz
  `SOC koniec` wyłącznie z zamkniętych slotów wykonania.
- `SOC początek` okresu jest równy ostatniemu rzeczywistemu `SOC koniec`
  poprzedniego okresu, dzięki czemu zmiana stanu baterii jest ciągła między
  kolejnymi godzinami i dobami.
- Odbudowa agregacji po restarcie stosuje tę samą zasadę; wartości planowane
  ani przyszłe sloty nie są używane do domykania rzeczywistego bilansu.
- Panel godzinowy i dzienny pokazuje obie granice SOC.
- Rzeczywisty SOC zamknięcia kompletnych dób wyznacza ważoną prognozę SOC
  na koniec horyzontu: domyślnie 50% dla średniej 7-dniowej oraz po 25% dla
  średnich 14- i 28-dniowej. Wagi są konfigurowalne i muszą sumować się do
  100%.
- Historyczna prognoza jest wyłącznie terminalnym warunkiem końca doby.
  Target każdego slotu 15-minutowego nadal powstaje wstecz z jego bilansu
  energii, prognozowanego zużycia, PV, HP/CWU, sprawności i okien zakupu.

## 0.36.7

- Panel Planera pokazuje prognozę całego poboru HP oraz osobno historyczny
  pobór CWU, które od wersji 0.36.6 są używane do wyliczania `soc_target`.
- Analityka raportuje plan–wykonanie ładowania i rozładowania baterii jako
  WAPE, błąd aktywnych slotów, F1 zdarzeń oraz bias energii.
- Metryki baterii pozostają wyłącznie diagnostyczne (`DIAGNOSTIC_READ_ONLY`)
  i nie wprowadzają automatycznych korekt do planera ani PPD.
- Agregacja analityczna ponownie filtruje każdy historyczny tryb HP, dzięki
  czemu stare próbki jałowego kanału CO sprzed 0.36.4 nie są już sumowane w
  bieżącym 30-dniowym raporcie.

## 0.36.6

- Prognoza obciążenia pompy ciepła używana przez optymalizator SOC jest teraz
  zapisywana również w planie slotowym. Osobna kolumna CWU pokazuje historyczny
  pobór przypisany do cyklu, w tym powtarzalne grzanie około 06:00.
- Plan, diagnostyka i wyliczenie targetu korzystają z tego samego obrazu
  przyszłego obciążenia HP; wartości nie pozostają już wyłącznie wewnątrz
  przebiegu optymalizatora.

## 0.36.5

- Decyzja sprzedaży baterii ma końcową kontrolę ekonomiczną typu fail-closed:
  cena sprzedaży musi pokrywać najtańszy późniejszy odkup z uwzględnieniem
  sprawności ładowania i rozładowania, degradacji oraz minimalnej marży.
- Diagnostyka decyzji `BATTERY_EXPORT` zapisuje cenę odkupu, wymagany próg
  sprzedaży, oczekiwaną marżę i wynik kontroli ekonomicznej.
- Historia targetu pozostaje wyłącznie diagnostyczna, ale odciążenie PV jest
  teraz rozpoznawane na podstawie rzeczywistej nadwyżki PV ponad nieuniknione
  zużycie przez dwa kolejne sloty. Sama produkcja PV mniejsza od obciążenia nie
  skraca już sztucznie horyzontu i nie zaniża targetu wymaganego z perspektywy
  wykonania.

## 0.36.4

- Odfiltrowano pobór jałowy nieaktywnego kanału pompy ciepła, który był
  błędnie raportowany jako energia CO mimo zatrzymanego kompresora i zerowej
  produkcji ciepła.
- Energia pobrana, wytworzona i COP pozostają liczone niezależnie dla CO, CWU
  i chłodzenia; żaden wspólny COP nie służy do przypisywania trybu pracy.
- Dodano niezależne, przełączalne korekty: stała korekta bezpieczeństwa ±10%
  jest domyślnie wyłączona, a korekta historyczna PV jest stosowana osobno do
  PV1 i PV2 po osiągnięciu wymaganej jakości danych.
- Otwarte prognozy zużycia są ponownie wyliczane z aktualnego profilu
  historycznego zamiast zachowywać zawyżoną wartość zapisaną wcześniej.
- Planer uczy się osobnego profilu poboru HP w trybie CWU dla dni roboczych
  i weekendów. Powtarzalny poranny cykl około 06:00 jest uwzględniany w
  zapotrzebowaniu i `soc_target` jeszcze przed jego uruchomieniem.

## 0.36.3

- Naprawiono regresję kroczącego replanu, w której nieosiągalny w ostatnim
  slocie termin `soc_target` usuwał wszystkie stany DP i przełączał planer
  oraz PPD w tryb ograniczony.
- Termin targetu jest teraz ograniczany do najwyższego SOC fizycznie
  osiągalnego z aktualnego zbioru stanów, dostępnej mocy, PV i uprawnienia
  BUY. Oryginalny target nadal pozostaje sufitem ładowania z sieci.
- Publikowany `soc_target` odzwierciedla wartość rzeczywiście wykonalną;
  niezasilony hard target poza terminem nadal kończy się błędem zamkniętym.

## 0.36.0

- Wydzielono `PV_CWU` i `PV_EV` z `planner_service.py` do osobnego
  `ppd_service.py`, wykonywanego dopiero po zamrożeniu pełnej trajektorii
  `soc_target`. Odbiorniki elastyczne nie zwiększają i nie zmieniają targetu.
- Każdy proces otrzymuje jedno ciągłe dzienne okno PPD od pierwszego do
  ostatniego wykonalnego punktu. Słabszy slot PV wewnątrz okna nie rozcina
  zgody; rzeczywiste włączanie i wyłączanie pozostaje po stronie automatyzacji.
- Cykliczny replan używa aktualnego SOC, więc nieplanowany wzrost SOC z PV
  może przesunąć początek okna wcześniej.
- Sprzedaż baterii oraz ekonomiczna blokada są twardymi granicami okna.
- `PV_EV` wymaga osiągnięcia `soc_target`, bez wcześniejszego dodatkowego
  warunku `soc_target + 20 pp`. CWU zachowuje pierwszeństwo w ilościowym
  przydziale prognozowanej nadwyżki.
- Dodano testy ciągłości, izolacji targetu, korekty po zmianie SOC, granicy
  sprzedaży baterii i rozdzielenia dni.

## 0.35.8

- `soc_target` ogranicza wyłącznie ładowanie baterii z sieci. Nadwyżka PV może
  ładować baterię dalej, aż do fizycznego maksimum SOC, zanim zostanie
  przeznaczona do odbiorników elastycznych albo eksportu.
- Panel tłumaczy stany techniczne: `RUNNING` jako `URUCHOMIONY`, `STARTING`
  jako `STARTUJE`, `LIVE`/produkcję jako `URUCHOMIONE`, a `OFF` i `DISABLED`
  jako `WYŁĄCZONY`.
- Kolory stanów: start — żółty, uruchomienie/produkcja — zielony, `OFF` —
  czerwony, `DISABLED` — niebieski.

## 0.35.7

- Dodano obserwacyjny moduł historycznej oceny `soc_target`. Moduł rekonstruuje
  wymagany target z rzeczywistego zużycia pomniejszonego wyłącznie o EV do pierwszego
  potwierdzonego odciążenia PV albo następnego okna BUY; nie uczy się z dawnych
  targetów jako prawdy i nie zapisuje niczego do planera ani wykonawcy.
- Zużycie ogrzewania i DHW pompy ciepła pozostaje częścią wymaganego targetu;
  produkcyjnego `actual_dhw_kwh` nie uznano błędnie za elastyczną grzałkę.
- Próbki z luką slotów, awarią, niedostateczną telemetrią, brakującą energią lub
  niezamkniętym horyzontem są jawnie odrzucane. Brak danych kolejnej doby nie
  jest zastępowany sztucznym zerem ani targetem 15%.
- Dodano metryki niedoszacowania P80/P90, limitowaną sugestię korekty oraz
  osobną kontrolę slotu 18:30. Sugestia pojawia się dopiero po minimalnej
  liczbie poprawnych próbek i pozostaje `SHADOW_READ_ONLY`.
- Dodano tabelę i widok `Historia targetu` oraz parametry zakresu analizy,
  minimalnej liczby próbek, limitu korekty i progu odciążenia PV.
- Wykonawca pozostaje domyślnie wyłączony.

## 0.35.6

- Rozszerzono ciągłość targetu z pojedynczego punktu PV na całe ciągłe okno
  produkcji. Największy wymagany target okna obowiązuje jako sufit ładowania od
  pierwszego prognozowanego PV, z podziałem przy faktycznie wybranym BUY.
- Naprawiono produkcyjny przypadek 07:00–09:00, w którym SOC pozostawał na
  17,75%, a poranna nadwyżka PV była eksportowana do 11:45.
- Wykonawca pozostaje domyślnie wyłączony.

## 0.35.5

- Target końcowego slotu uzupełnienia PV jest propagowany wstecz na całe
  podejście do tego okna. Wcześniejsza poranna nadwyżka ładuje baterię do
  targetu zamiast być sprzedawana przy niskim SOC.
- Techniczne minimum SOC pozostaje rezerwą awaryjną, a nie celem operacyjnym.
- Dodano regresję dla przejścia nocnego minimum do wieloslotowego okna PV.
- Wykonawca pozostaje domyślnie wyłączony.

## 0.35.4

- Naprawiono odczyt bilansu aktywnego slotu po wdrożeniu 0.35.3. Import domu
  jest wyliczany z istniejących przepływów PV, baterii i obciążenia zamiast z
  nieistniejącej kolumny `grid_load_kwh`.
- Prognoza zużycia jest uzupełniana dla całego otwartego horyzontu profilem
  slotu, a przy zbyt krótkiej historii konserwatywną średnią z ostatnich trzech
  dób. Planer blokuje publikację, jeśli mimo tego pozostanie `NULL`.
- Pusty slot bez przepływów otrzymuje rekomendację `Neutralny`; etykieta
  `Zasilanie z sieci` wymaga rzeczywistego, nieuniknionego importu domu.
- Produkcyjny replan 0.35.3 potwierdził zbieżność: `ACCEPTED`, 124 sloty.
- Wykonawca pozostaje domyślnie wyłączony.

## 0.35.3

- Usunięto oscylację ścieżki targetu, gdy PV przed wybranym BUY całkowicie
  zastępuje zakup. Okno uzupełnienia pozostaje granicą targetu niezależnie od
  końcowej liczby kupionych kWh.
- Bilans aktywnego slotu używa jednej strony pomiarowej: uwzględnia sprawność
  ładowania i rozładowania, import domu oraz tylko PV należące do bilansu
  podstawowego. Elastyczna nadwyżka PV pozostaje poza bilansem targetu.
- Błąd replanu jest zatrzaskiwany jako `DEGRADED` do czasu kolejnego
  poprawnego planu i nie jest nadpisywany przez cykl statusowy.
- Wykonawca pozostaje domyślnie wyłączony.

## 0.35.2

- Naprawiono zamykanie wstecznego kontraktu `soc_target`: faktycznie wybrany
  BUY odcina wcześniejsze sloty od zapotrzebowania po tym oknie, a wystarczające
  konserwatywne PV odcina most dopiero po pełnym pokryciu zobowiązania.
- Granica BUY zachowuje przed oknem tę część energii, której nie można fizycznie
  uzupełnić w wybranych slotach przy limicie 5 kW i sprawności ładowania.
- Częściowe PV nadal pomniejsza wymagany target, ale nie usuwa niedoboru.
- Kafelki modułów mają stałą wysokość i są tworzone tylko raz. Odświeżanie
  zmienia wyłącznie ich tekst i klasy stanu, bez przebudowy całej siatki.
- Kafelek RCE przeniesiono na ostatnią pozycję siatki modułów.
- Kafelek aktywnego slotu pokazuje czas bez sufiksu strefy oraz obie strony
  planowanego bilansu energii i ich odchylenie.
- Wykonawca pozostaje domyślnie wyłączony.

## 0.35.1

- Rozdzielono technicznie nieunikniony import domu przy minimalnym SOC od
  decyzji `BUY`, która nadal służy wyłącznie ładowaniu baterii. Planer nie
  kończy już błędem `No feasible SOC state at horizon slot 0`, gdy PV i energia
  ponad rezerwę nie wystarczają do pokrycia pierwszego slotu.
- Panel pokazuje dla każdego modułu stan, aktualną/ostatnią czynność i czas jej
  odświeżenia.
- Dodano przycisk **Przelicz plan**, korzystający z tej samej serializowanej,
  atomowej ścieżki publikacji co replan automatyczny. Panel pokazuje trwanie,
  sukces albo dokładny błąd przebiegu.
- Stały kontrakt importu wymuszonego, BUY i ręcznego replanu zapisano w
  `PLANNER_CONTRACT.md` i `DOCS.md`.

## 0.35.0

- Rozdzielono kompletność importu RCE od wyniku prognoz i planera. Pełny zestaw
  `96/96` pozostaje zatwierdzonym importem również wtedy, gdy późniejszy przebieg
  planera kończy się błędem.
- Błąd przebiegu zależnego ma osobny status `planner=ERROR` i zdarzenie
  `rce_dependent_cycle_failed`; nie uruchamia ponownego importu ani nie zastępuje
  kompletnych cen częściowym zestawem.
- Ręczne odświeżenie RCE zwraca wynik kompletności cen niezależnie od błędu
  późniejszego planowania.
- Plan po RCE i późniejsze replany korzystają z tej samej serializowanej ścieżki
  planowania oraz atomowej publikacji.
- Zastąpiono godzinny replan przebiegiem dla każdego slotu 15-minutowego. Start
  następuje po ustabilizowaniu wejść; nieudany przebieg może zostać ponowiony w
  tym samym bezpiecznym oknie bez usuwania ostatniego zaakceptowanego planu.
- Replan jest blokowany bez zatwierdzonego RCE oraz podczas odświeżania prognoz
  po północy. Błąd replanu degraduje moduł planera, ale nie oznacza awarii bazy.
- Dodano kanoniczny `PLANNER_CONTRACT.md`: trwałe definicje bilansu,
  `soc_target`, `soc_floor`, priorytetu PV, BUY/SELL, etapów i walidacji.

## 0.34.5

- `soc_floor` is now derived per accepted battery-sale slot from its planned
  ending SOC; it is no longer copied from the active Deye TOU program.
- Outside deliberate battery sale, `soc_floor` falls back to the technical
  reserve and does not constrain battery discharge for native consumption.
- `soc_target` remains the independent energy commitment and sale safeguard.

## 0.34.4

- `soc_floor` pozostaje wyłącznie sprzętową podłogą celowej sprzedaży baterii;
  nie jest podnoszony do `soc_target` i nie ogranicza autokonsumpcji.
- Energia dostępna dla `SELL_BAT` jest liczona wyłącznie ponad efektywnym
  progiem `max(soc_floor, soc_target)`. Gdy bieżący SOC jest niższy od targetu,
  planowana sprzedaż baterii wynosi zero również w ekonomicznym oknie SELL.
- Publikacja planu jest blokowana przez `SALE_TARGET_VIOLATION`, jeżeli celowa
  sprzedaż kończy slot poniżej targetu energetycznego.
- Przy każdym otwarciu slotu Core publikuje do Home Assistant obie ceny z tego
  samego rekordu `ems_gpt_slots`. Sensory `sensor.gpt_ems_cena_zakupu` oraz
  `sensor.gpt_ems_cena_sprzedazy` nie zależą już od starego modelu RCE.
- Wykonawca pozostaje domyślnie wyłączony.

## 0.34.3

- Cała nadwyżka PV poniżej `soc_target` jest przypisywana do baterii, także
  gdy jest mniejsza niż krok prognozy SOC 0,25%. Kwantyzacja SOC nie może już
  tworzyć fałszywego eksportu ani rekomendacji `Sprzedaż PV`.

## 0.34.2

- Wybrane okno BUY wyznacza termin osiągnięcia `soc_target`, ale nie obniża
  sufitu ładowania we wcześniejszych slotach PV.
- Przy zachowaniu bilansu PV jest kierowane do baterii przed sprzedażą, jeżeli
  zastępuje późniejszy, droższy zakup sieciowy. Dodano regresję dla sekwencji
  `PV surplus → BUY`.

## 0.34.1

- Planer publikuje wynik wieloprzebiegowy wyłącznie po zbieżności wybranych
  slotów BUY z kontraktem `soc_target`; brak zbieżności kończy przebieg
  bezpiecznym odrzuceniem.
- Ponowne liczenie bez osieroconej ochrony SOC nie może po cichu zmienić ścieżki
  zakupu. Taka zmiana również odrzuca plan zamiast publikować nieaktualny target.

## 0.34.0

- Okno `BUY` jest wyłącznie zezwoleniem. Target nie jest już zerowany na każdym
  kolejnym oknie, lecz na faktycznie wybranym ekonomicznie uzupełnieniu.
- Dodano wieloprzebiegowe planowanie: pełnohoryzontowy dispatch, wsteczny
  kontrakt SOC z wybranej ścieżki oraz ponowną optymalizację do zbieżności.
- Wcześniejszy tani BUY może zasilić baterię ponad późniejszym drogim oknem,
  z zachowaniem pojemności, sprawności, limitu 5 kW i końcowego SOC.
- `soc_target` pozostaje sufitem ładowania, a w slocie sprzedaży jest co
  najmniej równy podłodze sprzedaży `soc_floor`.
- Zablokowano niejawne zasilanie domu z sieci przy technicznym minimum SOC;
  wyjątek pozostaje wyłącznie dla potwierdzonej ekonomicznej ochrony SOC przed
  późniejszą sprzedażą.
- Dodano regresje dla taniego wieczornego BUY, drogiego porannego BUY oraz
  częściowej odbudowy przez PV. Wykonawca pozostaje domyślnie wyłączony.

## 0.31.2

- Usunięto sztywne poranne i wieczorne sesje kupna/sprzedaży. Okna wynikają z
  cen, PPD oraz ograniczeń SOC, a nie z godziny zegarowej.
- Po wykonanej sprzedaży planer śledzi energię wymagającą odtworzenia i korzysta
  z kolejnych opłacalnych slotów zakupu aż do pokrycia deficytu, utraty
  rentowności albo osiągnięcia limitu pojemności.
- Ocena cyklu uwzględnia sprawność ładowania i rozładowania, koszt degradacji,
  minimalną marżę, `soc_floor`, `soc_target`, aktywny próg TOU i limit 5 kW.
- Wykresy RCE mają trwały poziomy pasek przewijania oraz tooltip punktu z datą
  i czasem, ceną sprzedaży i ceną zakupu w PLN/kWh z trzema miejscami po przecinku.
- Wykonawca kontroluje SOC co minutę i kończy binarny import lub eksport po
  osiągnięciu ilościowego `SOC po` zaplanowanego dla bieżącego slotu.
- Bez zapisów do programów SOC Deye 1–6.

## 0.31.1

- Dodano natywny wykres cen RCE bez zewnętrznych bibliotek.
- Widok 48-godzinny pokazuje sloty 15-minutowe, cenę sprzedaży, cenę zakupu
  z marżą oraz tła okien zakupu i sprzedaży.
- Widok 365-dniowy agreguje historię do średnich dziennych, aby nie obciążać
  panelu dziesiątkami tysięcy punktów.
- Endpoint `/api/rce-chart` jest wyłącznie odczytowy i zachowuje `no-store`.
- Bez zmian w planerze, PPD, wykonawcy LIVE i programach SOC Deye 1–6.

## 0.31.0

- Dodano osobny kontrakt gotowości `/ready`, który kontroluje świeżość telemetrii HA.
- Scheduler nie maskuje już braku telemetrii statusem `RUNNING` i heartbeat procesu.
- Po braku wejścia HA wykonawca nie wystawia ani nie wysyła nowych poleceń.
- Status API publikuje wiek ostatniej poprawnej próbki oraz liczbę kolejnych niepowodzeń.
- Dodano konfigurowalne progi `telemetry_degraded_seconds` i `telemetry_stale_seconds`.
- Dodano test regresyjny incydentu 2026-09-13 23:45–06:21.
- Wszystkie odpowiedzi API i odczyty panelu używają `no-store`; Diagnostyka pokazuje
  najnowsze raporty oraz jawny czas ostatniego odświeżenia.
- Przełączanie zakładek jest blokowane na czas aktywnego odczytu.
- Czas w panelu ma format `HH:MM:SS`, a data z czasem `YYYY-MM-DD HH:MM:SS`
  w strefie `Europe/Warsaw`, bez migracji ani zmiany semantyki pól w MariaDB.
- Widok Sugestie / TODO został skrócony do opisu i statusu; pełna rekomendacja,
  metadane przebiegu, notatka operatora oraz decyzje są dostępne w popupie.
- Recovery nadal domyka wszystkie zakończone sloty idempotentnie; brak materiału
  źródłowego pozostaje jawnym `MISSING_OUTAGE`, bez syntetycznych pomiarów.
- Bez zmian w planerze, PPD i semantyce wykonawcy LIVE. Observer pozostaje
  `SHADOW_READ_ONLY`, a `COOL_DHW` pozostaje nieaktywną zapowiedzią na lato.

## 0.30.1

- Ujednolicono dobowe początki i końce pracy CO, CWU i COOL do typu `TIME`
  (`HH:MM:SS`), zgodnego z istniejącym schematem produkcyjnym.
- Usunięto błąd startu 0.30.0 `Data too long for column
  'dhw_production_start_time'`; materializacja pozostaje idempotentna.

## 0.30.0

- Rozszerzono wykonanie, agregację godzinową, dobową i analitykę pompy ciepła
  na trzy niezależne tryby: CO, CWU i chłodzenie.
- Dla każdego trybu zapisywane są energia pobrana, energia wytworzona i COP;
  osobno utrzymywane są także sumy całej pompy oraz liczba slotów pracy.
- Dobowe wykonanie zawiera początki i końce produkcji CO, CWU i chłodzenia.
- Zarejestrowano sześć istniejących liczników energii HP z Home Assistant jako
  kontrakt uzgodnienia i późniejszego importu historii, w tym pracy letniej.
- Dodano `COOL_DHW` do panelu zarządzania jako nieaktywny proces planowany na
  lato. Nie wykonuje decyzji ani poleceń i nie wpływa na tryb LIVE.

## 0.29.1

- Przywrócono idempotentną aktualizację materializacji godzinowej i dobowej po
  każdym przejściu do nowego slotu 15-minutowego.
- Zakończone godziny są automatycznie domykane, a zaległości po przerwie
  uzupełniane bez wymyślania danych pomiarowych.
- Aktywna tabela panelu odświeża się automatycznie co 30 sekund, z pominięciem
  edytowanej konfiguracji.
- Dodano test kontraktowy chroniący połączenie harmonogramu z materializacją.

## 0.28.0

- Zakończono refaktoryzację monolitu: schemat i migracje wydzielono do
  `schema_service.py`, a planer, PPD i optymalizator HP do `planner_service.py`.
- `app.py` pozostaje warstwą kompozycji usług; algorytmy, SQL i kolejność
  publikacji planu nie zostały zmienione.
- Usunięto z panelu pole czasu ręcznego `HP_HEAT_DHW`. Ręczne
  `Włącz / Blokuj / Auto` pozostaje, a `FORCE_ON` pobiera czas z
  `hp_min_cycle_hours` w centralnej konfiguracji.
- Dodano bezsekretny plan dwóch kopii `ems_gpt`: lokalnej i na OMV,
  z retencją, sumami SHA-256, testem odtworzenia i procedurą wdrożenia.
- Bez zmian w wykonawcy LIVE, logice PPD, Observerze `SHADOW_READ_ONLY`,
  recovery, strefie `Europe/Warsaw` i ochronie programów SOC Deye 1–6.

## 0.27.5

- Usunięto tymczasowy endpoint i cały kod operatorski archiwizacji po poprawnym zakończeniu operacji 45/45.
- W bazie pozostały wyłącznie zweryfikowane kopie `archive_20260913__*` oraz 23 aktywne tabele produkcyjne.
- Bez zmian w planerze, PPD, wykonawcy, recovery, Observerze i programach SOC Deye 1–6.

## 0.27.4

- Dodano jednorazową, jawnie potwierdzaną archiwizację 45 zatwierdzonych tabel historycznych.
- Każda tabela jest kopiowana pod prefiks `archive_20260913__` wraz ze strukturą i indeksami, liczba rekordów jest porównywana, a oryginał usuwany dopiero po zgodności.
- Operacja jest wznawialna, ograniczona stałą listą i wymaga identyfikatora zweryfikowanego backupu HA.
- Bez zmian w planerze, PPD, wykonawcy, recovery, Observerze i programach SOC Deye 1–6.

## 0.27.3

- Rozszerzono audyt o lekki, wyłącznie odczytowy katalog wszystkich tabel schematu `ems_gpt`: rozmiar, estymowana liczba rekordów i zależności SQL.
- Katalog nie skanuje zawartości tabel produkcyjnych; dokładne liczenie i daty pozostają ograniczone do wymaganego audytu tabel `v3`.
- Dodano endpoint `GET /api/database-catalog` i bezsekretowe wpisy `database_catalog_*` w logu dodatku.
- Bez zmian w planerze, PPD, wykonawcy, recovery, Observerze i programach SOC Deye 1–6.

## 0.27.2

- Dodano wyłącznie odczytowy audyt obiektów MariaDB zawierających `v3` w nazwie: dokładna liczba rekordów, rozmiar, możliwy ostatni zapis oraz zależności z widoków, triggerów, procedur, zdarzeń i kluczy obcych.
- Audyt jest wykonywany raz podczas startu i zapisuje bezsekretowy manifest w logu dodatku, dzięki czemu może zostać odebrany przez konektor EMS-HASS-MCP.
- Dodano endpoint `GET /api/database-audit`; nie wykonuje on operacji DDL ani DML i nie udostępnia konfiguracji połączenia.
- Bez zmian w planerze, PPD, wykonawcy, recovery, Observerze i programach SOC Deye 1–6.

## 0.27.1

- Po restarcie przed 14:00 stan RCE odtwarza również poprawny znacznik `NEXT` zapisany poprzedniego dnia dla bieżącej doby.
- Usunięto błędne `NOT_RUN` przy kompletnych cenach; logika cen, planera, PPD i wykonawcy pozostaje bez zmian.

## 0.27.0

- Skomasowano kolejny etap analityki w jednym wydaniu: PV WAPE jest liczone wyłącznie dla aktywnych slotów produkcji, z jawną liczbą slotów PV.
- Dla sporadycznych przepływów importu i eksportu dodano MAE aktywnych slotów oraz F1 wykrycia zdarzenia; historyczne WAPE pozostaje dla ciągłości porównań.
- Dodano ocenę wiarygodności metryk narastającą do pełnego siedmiodniowego okna Core.
- Analityka wylicza ograniczone rekomendowane mnożniki korekty PV1, PV2 i zużycia; wartości są obserwacyjne i nie zmieniają planu automatycznie.
- Diagnostyka kontroluje świeżość i jakość analityki oraz zgodność najnowszego przebiegu Observera z analizą źródłową.
- Panel Analityka pokazuje nowe metryki, a Observer otrzymuje je w trwałym, wyłącznie odczytowym wejściu.
- Brak zmian w PPD, planerze, wykonawcy i programach SOC Deye 1–6; Observer pozostaje `SHADOW_READ_ONLY`.

## 0.26.21

- Oddzielono bazowe zużycie domu od odbiorników planowanych osobno: EV oraz pompy ciepła/CWU.
- Profile uczenia, Load WAPE, Load bias i błąd slotu korzystają teraz z obciążenia bazowego; całkowite wykonanie i rozliczenia energii pozostają bez zmian.
- Dodano jawny znacznik metodologii `HOUSEHOLD_EXCLUDING_EV_AND_HEAT_PUMP` do szczegółów przebiegu analityki.

## 0.26.20
- Usunięto wyścig aktualizacji z watchdogiem: serwer HTTP startuje przed inicjalizacją i odtwarzaniem bazy.
- Dodano lekki endpoint liveness `/live`, używany wyłącznie przez Supervisor do kontroli procesu.
- Endpoint `/health` nadal sprawdza pełną gotowość: bazę, stan silnika i świeżość heartbeat.

## 0.26.19
- Ujednolicono zakres WAPE, bias, SOC MAE i odchylenia finansowego z oknem jakości EMS-GPT Core.
- Obserwator nie miesza już bieżących wyników Core ze starszymi planami i wykonaniami V3.
- Dane historyczne nadal służą do budowy profili zużycia i PV; liczba slotów metryk jest zapisywana w szczegółach przebiegu.

## 0.26.18
- Doprecyzowano okno jakości analityki do slotów opublikowanych i wykonanych przez telemetrię EMS-GPT Core.
- Jawne sloty `MISSING_OUTAGE` pozostają w oknie jakości, więc przerwy i awarie nadal obniżają wynik.
- Wykluczono starsze opublikowane rekordy V3 bez wykonania Core, które w 0.26.17 nadal zaniżały ocenę.

## 0.26.17
- Naprawiono zaniżoną ocenę jakości analityki: mianownik obejmuje teraz sloty z planem opublikowanym przez EMS-GPT Core.
- Historyczne sloty importowane bez planu Core nadal uczestniczą w dostępnych metrykach, ale nie są błędnie traktowane jako braki Core.
- Brak danych w opublikowanym slocie nadal obniża wynik; liczebność okna jakości jest zapisywana w szczegółach przebiegu.

## 0.26.16
- Wydzielono wartości domyślne i ładowanie konfiguracji do modułu `config_service.py`.
- Zachowano kolejność nadpisywania: wartości domyślne → opcje dodatku → ustawienia runtime.
- Dodano testy wartości domyślnych, priorytetu ustawień runtime i izolacji konfiguracji.

## 0.26.15
- Wydzielono obliczanie czasu lokalnego i początku slotu z `app.py` do modułu `time_service.py`.
- Zachowano dotychczasową konwersję strefy czasowej i zaokrąglanie do konfigurowalnej długości slotu.
- Dodano testy granic slotów, konwersji UTC do Europe/Warsaw i walidacji długości slotu.

## 0.26.14

- Spolszczono techniczne statusy w panelu: `CONNECTED` jest prezentowane jako `POŁĄCZONY`, a `LIVE` jako `PRODUKCJA`.
- Zmieniono etykietę i potwierdzenie przycisku wykonawcy na tryb `PRODUKCJA`.
- Wartości kontraktu API pozostają bez zmian dla zgodności wykonawcy i diagnostyki.

## 0.26.13

- Wydzielono bootstrap starszych tabel i odtwarzanie przerwanych przebiegów do `recovery_service.py`.
- Zachowano idempotentne oznaczanie starych przebiegów jako `ABORTED_RECOVERED` oraz audyt diagnostyczny.
- Migracja ze źródłowej bazy pozostaje domyślnie wyłączona i korzysta z walidowanych nazw SQL.
- Bez zmian w planerze, PPD, wykonawcy, obserwatorze i programach SOC 1–6.

## 0.26.12

- Wydzielono połączenie z MariaDB i walidację identyfikatorów SQL do `database_service.py`.
- Zachowano transakcje commit/rollback, timeouty oraz ustawianie strefy czasowej sesji bazy.
- `app.py` korzysta z jednego współdzielonego adaptera bazy dla wszystkich modułów.
- Bez zmian w schemacie, planerze, PPD, wykonawcy, obserwatorze i programach SOC 1–6.

## 0.26.11

- Wydzielono współdzielony stan procesu i blokadę ciężkich zadań do `runtime_service.py`.
- Harmonogram, API i inicjalizacja nadal korzystają z jednego obiektu stanu i jednej blokady wykonania.
- Zachowano kontrakt odtwarzania, statusy modułów i ostrzeganie o oczekiwaniu na blokadę.
- Bez zmian w planerze, PPD, wykonawcy, analityce, obserwatorze i programach SOC 1–6.

## 0.26.10

- Wydzielono komunikację z Home Assistantem do `ha_gateway_service.py`.
- Odczyt stanów, wywołania usług i konwersja wartości zachowują dotychczasowe timeouty oraz obsługę błędów.
- Odczyt sześciu programów Deye TOU pozostaje wyłącznie do odczytu; programy SOC 1–6 nie są modyfikowane.
- Bez zmian w planerze, PPD, wykonawcy, analityce i obserwatorze.

## 0.26.9

- Wydzielono kanoniczny kalendarz slotów i backfill relacji do `slot_calendar_service.py`.
- Zachowano obsługę dni DST z 92, 96 albo 100 rzeczywistymi slotami oraz jednoznaczne `slot_id` w UTC.
- Dodano testy długości doby przy zmianie czasu w Europie/Warszawie.
- Bez zmian w telemetrii, planerze, PPD, wykonawcy i programach SOC 1–6.

## 0.26.8

- Wydzielono zamykanie slotów, szczegóły wykonania, agregaty i odbudowę po restarcie do `materialization_service.py`.
- Zachowano kolejność: telemetria → zamknięcie slotu → szczegóły wykonania → agregaty godzinowe/dobowe.
- Usługa otrzymuje jawne adaptery bazy, zegara, konfiguracji i audytu.
- Bez zmian w planerze, PPD, wykonawcy i programach SOC 1–6.

## 0.26.7

- Wydzielono równoległy odczyt encji Home Assistant i zapis próbek do `telemetry_service.py`.
- Zachowano mapowanie encji, normalizację W/kW/MW, znak mocy baterii i relację do kanonicznego slotu DST.
- `app.py` przekazuje telemetrii jawne adaptery źródeł, zegara i bazy.
- Bez zmian w zamykaniu slotów, planerze, PPD, wykonawcy i programach SOC 1–6.

## 0.26.6

- Dodano kafelek RCE w panelu ze statusem, dniem docelowym, liczbą slotów i wynikiem planera.
- Odtworzenie dziennego wyniku RCE po restarcie jest teraz widoczne także w logu dodatku.
- Bez zmian w przebiegu RCE, cenach, planerze, PPD, wykonawcy i programach SOC 1–6.

## 0.26.5

- Dodano jawny stan ostatniego przebiegu RCE do `/api/status`: wynik, dzień docelowy, liczba slotów i status planera.
- Po restarcie stan RCE jest odtwarzany z dziennego zdarzenia sukcesu, bez ponawiania już zakończonego importu.
- Log dodatku zapisuje rozpoczęcie, zakończenie albo błąd automatycznego importu RCE.
- Niepełna doba pozostaje `PARTIAL` i nie uruchamia publikacji planu; wyjątek ustawia stan RCE na `ERROR`.
- Bez zmian w cenach, oknach, planerze, PPD, wykonawcy i programach SOC 1–6.

## 0.26.4

- Wydzielono pobieranie prognoz PV, prognozy pogody i cen RCE do `ingestion_service.py`.
- Usługa danych otrzymuje jawne adaptery bazy, zegara, kalendarza DST, Home Assistant i audytu.
- Zachowano dotychczasowe źródła Open-Meteo i PSE oraz identyczne reguły wyznaczania okien zakupu i sprzedaży.
- Bez zmian w planerze, PPD, wykonawcy i programach SOC 1–6. Observer pozostaje `SHADOW_READ_ONLY`.

## 0.26.3

- Wydzielono ustawienia operatora, override'y procesów i cykl życia komend do `executor_service.py`.
- `app.py` przekazuje wykonawcy jawne adaptery stanu, bazy, zegara, Home Assistant i audytu.
- Zachowano dotychczasowy allowlist skryptów, potwierdzenie aktywacji, TTL komend i blokadę eksportu poniżej aktywnego floor TOU.
- Bez zmian w harmonogramie, planerze, PPD i programach SOC 1–6. Observer pozostaje `SHADOW_READ_ONLY`.

## 0.26.2

- Wydzielono serwer HTTP i komplet endpointów Ingress do `api_service.py`.
- `app.py` buduje handler z jawnych adapterów, pozostając koordynatorem uruchomienia.
- Zachowano identyczne ścieżki GET/POST, limity odpowiedzi, kontrolę zdrowia i nagłówek użytkownika Ingress.
- Panel nadal jest dostarczany z osobnego `webui.html`.
- Bez zmian w harmonogramie, planerze, PPD, wykonawcy i programach SOC 1–6.

## 0.26.1

- Wydzielono obliczenia analityczne do `analytics_service.py`; kontrakt metryk i zapisy SQL pozostały bez zmian.
- Wydzielono minutowy harmonogram do `scheduler_service.py` z jawną listą adapterów operacji.
- `app.py` koordynuje uruchomienie usług i zachowuje dotychczasowe nazwy funkcji używane przez API.
- Zachowano częstotliwości: telemetria co minutę, replan w minutach 07/22/37/52, analityka raz na godzinę oraz diagnostyka cztery razy na dobę.
- Bez zmian w PPD, programach SOC 1–6, oknach procesów i trybie wykonawcy.

## 0.26.0

- Rozpoczęto modularizację rdzenia: panel WWW przeniesiono do osobnego zasobu, a Observer, diagnostykę i cykl życia TODO do niezależnych usług.
- `app.py` pozostaje koordynatorem zgodności dla harmonogramu i API; publiczne endpointy oraz wywołania nie zmieniły nazw.
- Usługi otrzymują jawne adaptery bazy, zegara i audytu, co ogranicza sprzężenie z serwerem HTTP i ułatwia osobne testowanie.
- Obraz dodatku kopiuje wszystkie moduły Pythona i plik panelu.
- Bez zmian w PPD, planerze, programach SOC 1–6 i wykonawcy. Observer nadal działa wyłącznie jako `SHADOW_READ_ONLY`.

## 0.25.20

- Wszystkie komendy `READY_FOR_CONNECTOR`, `DISPATCHED` i `ACCEPTED` po przekroczeniu TTL są atomowo zamykane jako `EXPIRED`; diagnostyka nie raportuje już historycznych komend jako aktywnych.
- Sugestie Observera mają trwały cykl życia. Pierwsze dwa kolejne dni mają status `WATCHING`, a dopiero trzeci kolejny dzień tego samego problemu podnosi wpis do `SUGGESTED`.
- Znikające obserwacje są archiwizowane, a po północy archiwizowane są również rozpatrzone i nieaktualne wpisy.
- Nieaktualne alarmy diagnostyczne są automatycznie oznaczane jako `RESOLVED` po pierwszym raporcie, w którym problem już nie występuje.
- Dodano audytowalne decyzje operatora `ACCEPTED`, `REJECTED` i `RESOLVED` przez endpoint `/api/todo/review`.
- Observer pozostaje `SHADOW_READ_ONLY`; nie zapisuje planu, PPD, komend ani usług Home Assistant. Programy SOC 1–6 pozostają chronione.

## 0.25.19

- Ograniczono pełną odbudowę 7 dni z wykonywania co minutę do startu aplikacji i jednego przebiegu dziennie około 01:00.
- Zserializowano ciężkie zadania bazy danych uruchamiane przez silnik i ręczne endpointy.
- Naprawiono harmonogram analityki, który wcześniej sprawdzał minutę początku slotu i nie mógł trafić w minutę 8.
- Watchdog HTTP uwzględnia teraz wiek heartbeat i uznaje silnik za niesprawny po 180 sekundach bez aktualizacji.
- Bez zmian w PPD, wykonawcy i programach SOC 1–6.

## 0.25.17

- Połączono plan okna HP z bilansem energii i ścieżką SOC baterii.
- Energia HP wpływa na floor, target, rozładowanie oraz plan taniego doładowania.
- Dodano test regresyjny zapobiegający ponownemu rozdzieleniu planu HP od SOC.

## 0.25.16

- Naprawiono pobieranie godzinowej prognozy z Home Assistant: `weather.get_forecasts` jest wywoływane z wymaganym `return_response`.
- Parametr odpowiedzi jest używany wyłącznie dla usług, które zwracają dane; wywołania skryptów wykonawcy pozostają bez zmian.
- Wykonawca pozostaje domyślnie wyłączony.

# EMS-GPT Core — changelog

## 0.25.8 — poprawny kafelek stanu aplikacji

- usunięto informację o pompie cyrkulacyjnej z górnego kafelka `Stan`;
- kafelek `Stan aplikacji` pokazuje status EMS-GPT Core, wersję i czas ostatniego heartbeat;
- odczyt stanu pompy pozostaje dostępny przez API procesu, bez eksponowania go w kafelku aplikacji.
- przy każdym uruchomieniu aplikacja przechodzi w tryb produkcyjny `LIVE`, jeżeli kompletny bezpieczny zestaw skryptów wykonawczych jest dostępny;
- operator nadal może wyłączyć wykonawcę (`OFF`) i ponownie włączyć go (`LIVE`) z kafelka;
- brak pełnego mapowania skryptów powoduje bezpieczny start `OFF` zamiast częściowego sterowania.

## 0.25.7

- Planer i wykonawca respektują sprzętowy próg SOC aktywnego programu TOU Deye.
- Niewykonalna sprzedaż baterii jest blokowana z jawną diagnostyką bez zapisu programów SOC 1–6.

## 0.25.6 — uproszczenie panelu cyrkulacji

- usunięto z karty `MANUAL_CIRCULATION` dodatkową kontrolkę stanu pompy;
- rzeczywisty stan pompy przeniesiono do górnego kafelka `Stan`;
- kafelek pokazuje `DZIAŁA`, `WYŁĄCZONA` albo `BRAK DANYCH` i odświeża się co 5 sekund;
- pozostawiono przyciski procesu `Włącz / Blokuj / Auto`;
- encja `switch.sm_lite_1616r_2_pompa_cyrkulacyjna` oraz odczyt API pozostają dostępne poza kartą.

## 0.25.5 — stan cyrkulacji i poprawny status wykonawcy

- karta `MANUAL_CIRCULATION` pokazuje rzeczywisty stan przekaźnika pompy;
- wskaźnik rozróżnia `DZIAŁA`, `WYŁĄCZONA` oraz `BRAK DANYCH`;
- stan encji `switch.sm_lite_1616r_2_pompa_cyrkulacyjna` jest odświeżany co 5 sekund;
- aktywny i potwierdzony wykonawca pokazuje teraz `LIVE`, zamiast mylącego `CONNECTOR_REQUIRED`.
- naprawiono adapter usług HA: `script.turn_on` nie żąda już nieobsługiwanych danych zwrotnych, które powodowały `HTTP 400`;
- wyłączony wykonawca pokazuje teraz jednoznacznie `OFF`.

## 0.25.4 — porządek kart operatora

- usunięto kartę `HP_DHW` z panelu Procesy;
- proces `HP_DHW`, jego API, historia i skrypty „Wymuś ciepłą wodę” pozostają dostępne w backendzie;
- karta `HP_HEAT_DHW` nadal obsługuje automatyczne przełączenie `Heat+DHW` i powrót do `DHW only`.
- karta „Wykonawca” po kliknięciu udostępnia szybkie `Włącz LIVE` i `Wyłącz`;
- aktywacja LIVE wymaga potwierdzenia, kompletnego mapowania skryptów i jest zapisywana trwale bez restartu.

## 0.25.3 — właściwa polityka pompy ciepła

- Stan bazowy pompy pozostaje `DHW only`.
- `HP_HEAT_DHW` przełącza na `Heat+DHW` tylko w skonfigurowanym oknie HP, gdy minimalna prognozowana temperatura nocna 00:00–06:00 jest niższa od parametru `Nocny próg ogrzewania [°C]`.
- Brak prognozy temperatury działa fail-closed i blokuje automatyczne `Heat+DHW`.
- Po zakończeniu okna decyzja `OFF` przywraca `DHW only`.
- `HP_DHW ON/OFF` zachowuje osobną obsługę `Wymuś ciepłą wodę` i jest procesem wyłącznie na żądanie operatora.
- Executor pozostaje domyślnie w `DRY_RUN`; programy SOC 1–6 nie są modyfikowane.

## 0.25.2 — siódmy proces i komplet wykonawczy

- Dodano proces `HP_HEAT_DHW` jako niezależny od `HP_DHW`, z trwałymi decyzjami, override `AUTO/FORCE_ON/FORCE_OFF`, przebiegiem i kartą w panelu.
- `HP_HEAT_DHW` pozostaje domyślnie `ON_DEMAND`; automatyczna polityka godzinowa wymaga osobnego odbioru i nie jest aktywowana w tej wersji.
- Przygotowano mapowanie do osobnych, idempotentnych skryptów CORE `ON` i `OFF`; executor po aktualizacji nadal pozostaje w `DRY_RUN`.
- Naprawiono serializację dat w zdarzeniach override (`datetime is not JSON serializable`).
- Zachowano dynamiczne pobieranie marży zakupu z konfiguracji; `0,59 PLN/kWh` jest wyłącznie wartością domyślną.

## 0.25.1 — konfiguracja stałych operacyjnych

- Usunięto ostatnie wykonawcze zależności telemetrii od V1/V2/V3: RCE jest odczytywane z kanonicznego rekordu `ems_gpt_slots`, a moc baterii bezpośrednio z falownika Deye.
- Zachowano migrację starej opcji `legacy_helpers`; jest interpretowana jako `discharge_positive` i nie powoduje odczytu usuniętych helperów.
- Recovery SLOT/HOUR/DAILY obejmuje domyślnie 7 dni (konfigurowalne w panelu w zakresie 1–31 dni), a kolejka zamykania obsługuje do 2688 zaległych slotów.
- Brak bezpośredniego sensora baterii działa fail-closed: nie są tworzone zastępcze wartości ładowania ani rozładowania.

- Potwierdzono, że marża zakupu jest pobierana dynamicznie z ustawienia panelu; `0,59 PLN/kWh` pozostaje wyłącznie bezpieczną wartością domyślną dla nowej instalacji.
- Do panelu przeniesiono tolerancję okna zakupu, progi przepływów planowanych i technicznych oraz limity SOC floor/target.
- Konfigurowalne są okna sprzedaży oraz okna pracy HP dla dni roboczych i weekendów.
- Do panelu przeniesiono progi kompletności telemetrii, kwalifikacji do uczenia oraz progi ostrzeżeń AI Observera.
- Ujednolicono ocenę jakości SLOT, HOUR i backfillu tak, aby korzystała z jednego progu konfiguracyjnego.
- Pakiet przygotowany offline; bez publikacji, stagingu i restartu dodatku przed odbiorem RCE.

## 0.25.0 — migracja analiz, AI Observer i pełny horyzont RCE

- Rozszerzono analitykę V3 o bias PV/zużycia/importu/eksportu, błąd SOC oraz odchylenie wyniku PLN.
- Dodano AI Observer w trybie `SHADOW_READ_ONLY`: zapis wejścia, wyniku, autooceny i sugestii/TODO bez prawa zmiany planu, PPD lub urządzeń.
- Panel otrzymał osobny widok AI Observer oraz dodatkowe kolumny analityczne.
- Planer przetwarza wszystkie ciągłe przyszłe sloty z dostępnym RCE zamiast stałego limitu 96.
- Diagnostyka ocenia pełny dostępny horyzont RCE, z uwzględnieniem dób DST 92/96/100.
- Executor pozostaje wyłączony; brak zapisów do programów SOC 1–6.

## 0.24.3 — zgodność metadanych wersji

- Agregaty HOUR zapisują `source_version` wyliczany z bieżącej wersji aplikacji zamiast historycznej stałej `CORE_0_22_1`.
- Ujednolicono numer wersji runtime i manifestu lokalnego dodatku.
- Executor pozostaje wyłączony; brak zapisów do programów SOC 1–6.

## 0.24.2 — allocator PV w HOUR i DAILY

- Dodano osobne sumy PV→BAT, PV→CWU, PV→EV, PV→sieć i ograniczenia PV w HOUR.
- Dodano dobowe sumy PV→BAT, PV→CWU, PV→EV i ograniczenia PV w DAILY.
- Odbudowa po awarii wylicza pola ze SLOT bez imputacji wartości actual.
- Executor pozostaje wyłączony; brak zapisów do programów SOC 1–6.

## 0.24.1 — domknięcie audytu migracji

- Nowe rekordy wykonania procesów otrzymują kanoniczny `slot_id` już przy zapisie; nie wymagają restartowego backfillu.
- Przepływ baterii poniżej 0,050 kWh/slot jest traktowany jako techniczny i nie uruchamia obserwacji procesu importu/eksportu.
- Diagnostyka przed publikacją cen następnego dnia używa realnie dostępnego horyzontu do końca doby zamiast fałszywego wymagania 96 cen.
- Otwarte TODO diagnostyczne są deduplikowane per dzień, moduł i tytuł.
- Status AI Observer jest jawny: `DISABLED` albo `NOT_IMPLEMENTED`; sam kontrakt tabeli nie jest raportowany jako działający moduł.
- Executor pozostaje wyłączony; nie zmieniono programów SOC 1–6.

## 0.24.0

- Rozdzielono `SOC przed`, `SOC po`, `SOC floor` i `SOC target`; target nie jest już wymuszany do wartości floor.
- Końcowy przebieg SOC jest liczony sekwencyjnie, z ciągłością między sąsiednimi slotami.
- Dodano ilościowy allocator PV→BAT→CWU→EV→sieć/ograniczenie.
- Rozszerzono relacje tabel zależnych o kanoniczny `slot_id` i bezpieczny backfill danych historycznych.
- Naprawiono formatter panelu usuwający literę T z nazw BATTERY, NEUTRAL i podobnych wartości.

## 0.23.0

- Dodano kanoniczny kalendarz slotów oparty o UTC z `slot_id`, offsetem, foldem i lokalnym indeksem doby.
- Doby Europe/Warsaw mają automatycznie 92, 96 albo 100 slotów podczas zmian DST.
- RCE zachowuje ceny ujemne, oczekuje liczby slotów właściwej dla doby i jest ponawiane od 14:00 co 10 minut.
- Usunięto pełne uruchomienie planera o północy; nowy plan powstaje po kompletnym imporcie następnej doby RCE.
- Naprawiono kwalifikację procesu BATTERY_IMPORT dla polityki `BUY_ALLOWED`.
- Migracja jest addytywna: dotychczasowy `slot_start` pozostaje kluczem zgodności do osobnego odbioru przełączenia historycznych relacji SQL.

## 0.22.1 — recovery SLOT/HOUR/DAILY po awarii

- Zaległe sloty są przetwarzane chronologicznie w zakresie do 384 rekordów na cykl.
- Slot bez telemetrii po zakończeniu otrzymuje terminalny stan `MISSING_OUTAGE`; wartości actual pozostają `NULL`.
- Slot odtworzony z zachowanych próbek otrzymuje jawny stan `RECOVERED` i ocenę pokrycia.
- HOUR jest przebudowywany dla bieżącej i poprzedniej doby oraz zapisuje liczniki expected/terminal/recovered/missing, pokrycie, stan zamknięcia i bramę uczenia.
- DAILY jest przebudowywany dla obu dotkniętych dób, obsługuje 92/96/100 slotów DST, a `closed_at` jest ustawiane tylko po terminalnym zamknięciu zakończonej doby.
- Niepełne i brakujące sloty nie zasilają profili uczenia.
- Panel HOUR i DAILY pokazuje kompletność, jakość, odzyskanie, braki oraz kwalifikację do uczenia.
- Executor pozostaje wyłączony, a recovery nie steruje urządzeniami.

## 0.22.0 — kompletna, jawna macierz PPD

- Dodano trwałe, osobne flagi PPD dla sieci: `BUY_ALLOWED`, `NO_BUY` i `NEUTRAL`.
- Dodano rozdzielone decyzje sprzedaży baterii i PV: `SELL_BAT/NO_SELL_BAT` oraz `SELL_PV/NO_SELL_PV`.
- Dodano trzy wzajemnie wykluczające się stany pompy ciepła: `PREFERRED`, `NEUTRAL` i `AVOID`.
- Walidacja planu odrzuca publikację, jeśli którakolwiek grupa PPD nie jest kompletna lub jednoznaczna.
- Macierz PPD jest zapisywana zarówno w stagingu planera, jak i w opublikowanych slotach.
- Executor pozostaje wyłączony; migracja PPD nie uruchamia sterowania urządzeniami.

## 0.21.2

- Dodano tabelę „Przebiegi” z planem, stanem obserwowanym, energią i źródłem sterowania.
- Rozbieżność plan–obserwacja jest jawnie klasyfikowana; aktywność bez komendy CORE otrzymuje oznaczenie „ZEWNĘTRZNE / RĘCZNE”.
- Bieżący rekord dobowy bez zakończonej kontroli jakości jest pokazywany jako OPEN.
- Kolumny nowej tabeli można konfigurować w ostatniej karcie „Konfiguracja”.

## 0.21.1 — konfigurowalne i rozszerzone tabele

- Rozszerzono Planer o PV1/PV2, plan pompy ciepła, okna BUY/SELL, przepływy baterii, pełne decyzje PPD i przyczynę decyzji.
- Rozszerzono tabelę godzinową o SOC, liczbę slotów i czas aktualizacji.
- Rozszerzono tabelę dobową o baterię, eksport PV, pompę ciepła, CWU/CO, czasy produkcji oraz jakość i kompletność danych.
- Dodano edytor widoczności kolumn w karcie Konfiguracja, osobny dla każdego widoku tabeli.
- Wybór kolumn jest przechowywany lokalnie w przeglądarce i można go przywrócić do wartości domyślnych.
- Brak opcjonalnej encji bezpośredniej mocy baterii nie przerywa cyklu telemetrii po restarcie HA.

## 0.21.0 — pakiet offline do walidacji etapowej

- Dodano bezpieczny wybór źródła mocy baterii: dotychczasowe helpery pozostają domyślne, a `sensor.inverter_battery_power` można włączyć dopiero po potwierdzeniu znaku.
- PPD zachowuje złożoność O(n), uwzględnia konfigurowalną wartość końcowego SOC, wagę niepewności oraz bazowy cel około 60% o 20:00.
- Dodano trwałe ręczne override `AUTO/FORCE_ON/FORCE_OFF` dla sześciu procesów, z czasem ważności, przyczyną i historią.
- Dodano kontrakt komend z TTL, idempotencją intencji, wersją planu, źródłem decyzji i śladem bezpieczeństwa.
- Dodano potwierdzenia konektora `ACCEPTED/EXECUTED/REJECTED/FAILED`; wygasła komenda nie może zostać przyjęta ani wykonana.
- Executor pozostaje domyślnie wyłączony. Tryb techniczny jest domyślnie `DRY_RUN` i nie wywołuje usług Home Assistant.
- Zamknięcie slotu zapisuje plan, efektywny stan, obserwację i energię procesu; brak poboru EV jest oznaczany jako `IDLE_OR_DISCONNECTED`, a nie automatycznie jako błąd.
- Diagnostyka kontroluje wygasłe aktywne komendy, wielokrotne override oraz bramę executora.
- Alerty diagnostyczne tworzą deduplikowane po raporcie wpisy w trwałej tabeli TODO.
- Rozbudowano API o `overrides`, `commands`, `process-execution`, `todo`, zmianę override, staging komend i potwierdzenie konektora.
- Widok Procesy otrzymał responsywne sterowanie operatora dla sześciu procesów; ręczna cyrkulacja domyślnie trwa 45 minut.
- Dodano dokument etapowego odbioru. Pakiet nie jest przeznaczony do aktywacji executora przed ukończeniem bramek.

## 0.20.0

- Wykonanie zapisuje SOC początku, minimum, końca i zmianę SOC w slocie.
- Rzeczywista temperatura pochodzi z `sensor.klimat_w_ogrodzie_temperature`.
- Moce ogrzewania, CWU i chłodzenia HeishaMon są całkowane do energii kWh na slot.
- Zapisywane są energie pobrane/użytkowe oraz COP osobno dla trybów i łącznie.
- Dodano tryb HP, licznik uruchomień i godziny pracy sprężarki.
- Tabela Wykonanie pokazuje nowe pola SOC, temperatury i efektywności pompy.

## 0.19.0

- Telemetria odczytuje niezależne moce PV1 i PV2 bezpośrednio z falownika.
- Wykonanie zapisuje rzeczywistą energię PV1/PV2 w każdym slocie.
- Dodano temperatury zasilania i powrotu HP, delta T, częstotliwość i prąd sprężarki oraz przepływ.
- Slot zapisuje jednoznaczny status pracy pompy na podstawie częstotliwości sprężarki.
- Tabela Wykonanie pokazuje nowe pola PV i pompy; pola logiczne zachowują format `TAK/NIE`.
- Analityka liczy osobne WAPE dla PV1, PV2 i produkcji łącznej.

## 0.18.0

- Kompletny import 96 cen RCE automatycznie uruchamia jeden spójny cykl zależny.
- Po RCE odświeżane są prognozy PV i pogody, uzupełniane profile zużycia i publikowany Planer/PPD.
- Cykl RCE działa również podczas blokady zwykłych przeliczeń w godzinie 14:00.
- Ręczne odświeżenie RCE używa identycznego przebiegu i zwraca wynik publikacji planu.
- Niepełny import nie publikuje planu i jawnie zwraca `WAITING_FOR_96_RCE_ROWS`.

## 0.17.1

- Odtwarzanie po restarcie uzupełnia brakujące szczegóły Wykonania z telemetrii ostatnich 24 godzin.
- Migracja jest idempotentna i nie nadpisuje istniejących rekordów szczegółowych.
- Historyczne próbki CWU zapisane w kW są normalizowane podczas odtworzenia.

## 0.17.0

- Wykonanie zapisuje osobny, trwały rekord szczegółów każdego slotu.
- Dodano rzeczywistą energię EV i CWU, całkowity eksport sieciowy, liczbę próbek i procent pokrycia slotu.
- Eksport nie jest arbitralnie dzielony na PV/baterię; do czasu danych o trybie falownika ma status `UNRESOLVED`.
- Diagnostyka kontroluje średnie pokrycie telemetrii i liczbę slotów z pokryciem poniżej 80%.
- Tabela Wykonanie pokazuje nowe przepływy oraz jakość danych.
- Czujniki mocy są normalizowane do watów; obsługiwane są źródła raportujące W, kW i MW.
- Wszystkie widoki tabel mają jawny poziomy pasek przewijania.
- Binarne pola PPD są prezentowane jako `TAK` i `NIE`, bez zmiany zwykłych wartości liczbowych 0/1.
- Nagłówek tabeli i pierwsza kolumna `Slot` pozostają zablokowane podczas przewijania.
- Druga kolumna Planera i Wykonania pokazuje trwałą rekomendację planu.

## 0.16.0

- Konfigurację przeniesiono do ostatniej zakładki głównego panelu tabel.
- Parametry są grupowane w sekcje: Ceny i ekonomia, Bateria oraz Prognozy i procesy.
- Układ zakładki jest przygotowany do rozbudowy o kolejne grupy ustawień.

## 0.15.1

- Parametry operacyjne PPD usunięto z konfiguracji Supervisor po potwierdzeniu działania karty.
- Konfiguracja dodatku zawiera wyłącznie ustawienia techniczne; wartości PPD pozostają w trwałym pliku runtime.

## 0.15.0

- Panel zawiera kartę Parametry PPD z walidowanymi polami i przyciskiem Zastosuj.
- Parametry operacyjne są zapisywane trwale w `/data/runtime-settings.json`.
- Zmiany obowiązują od następnego przeliczenia bez restartu aplikacji.
- Każda aktualizacja parametrów jest zapisywana w dzienniku zdarzeń MariaDB.

## 0.14.1

- Po imporcie nowej doby RCE aplikacja natychmiast uzupełnia prognozę zużycia z profili.
- Endpoint RCE przyjmuje parametr `day=YYYY-MM-DD`, co umożliwia bezpieczne odświeżenie otwartych slotów bieżącej doby po zmianie marży.

## 0.14.0

- Harmonogram używa rzeczywistej minuty lokalnej zamiast minuty zaokrąglonego slotu.
- Naprawiono automatyczne uruchomienia planera, analityki i diagnostyki.
- Import następnej doby RCE jest ponawiany co 5 minut od 14:00 do 16:59 aż do uzyskania 96 rekordów.
- Po kompletnym imporcie RCE aplikacja odświeża Open‑Meteo przed uruchomieniem PPD.

## 0.13.0

- Pojemność, minimalny SOC, moc baterii, minimalną marżę i P80 przeniesiono do konfiguracji aplikacji.
- Progi PV→CWU i PV→EV są konfigurowalne; wartości startowe to 2,0 kW i 1,5 kW.
- CWU otrzymuje nadwyżkę po osiągnięciu dynamicznego celu SOC, bez wcześniejszego sztucznego wymogu 90%.
- EV zachowuje priorytet po CWU i rezerwę 20 punktów procentowych ponad cel SOC.

## 0.12.1

- Do konfiguracji dodano sprawność ładowania i rozładowania baterii.
- Do konfiguracji dodano koszt degradacji magazynu energii w PLN/kWh.
- PPD oraz okna ekonomiczne RCE nie zależą już od helperów V3 dla tych parametrów.

## 0.12.0

- Marża zakupu została przeniesiona do edytowalnej konfiguracji aplikacji.
- Domyślna wartość `purchase_margin_pln_kwh` wynosi 0,59 PLN/kWh.
- Import RCE nie zależy już od zerowego helpera pozostałego po V3.

## 0.11.1

- Źródło PV1/PV2 zmieniono na dedykowane encje Open‑Meteo.
- Prognoza temperatury, zachmurzenia i opadów pochodzi z godzinowej prognozy `weather.dom` (Open‑Meteo).
- Usunięto zależność prognoz aplikacji od Forecast.Solar.

## 0.11.0

- PPD zapisuje trwałą macierz sześciu procesów wraz z decyzją, przyczyną i ważnością.
- Dodano procesy BATTERY_IMPORT, BATTERY_EXPORT, PV_CWU, PV_EV, MANUAL_CIRCULATION i HP_DHW.
- Sprzedaż baterii jest wyznaczana niezależnie od starego planu V3 oraz blokowana poniżej podłogi SOC.
- Panel otrzymał widok Procesy; wszystkie decyzje pozostają niewykonywalne bez przyszłego konektora.

## 0.10.0

- Aplikacja tworzy sezonowe profile rozkładu produkcji PV z rzeczywistych wykonań.
- Dzienne prognozy Forecast.Solar PV1/PV2 są rozkładane na kwadranse z zachowaniem dokładnej sumy energii.
- Prognozy PV nie zależą już od ciągłego zapisu wykonywanego przez produkcyjny V3.

## 0.9.0

- Analityka tworzy 672 profile zużycia: dzień tygodnia × godzina × kwadrans.
- Profile przechowują średnią, średnią obciętą, P80, liczbę próbek i WAPE.
- Prognoza brakującego zużycia korzysta z profilu rzeczywistych wykonań po minimum trzech próbkach.

## 0.8.0

- Wykonanie: bezpośrednie próbkowanie dokładnej mocy ładowania i rozładowania baterii.
- Wykonanie: trwała energia ładowania/rozładowania w zamykanym slocie.
- Telemetria: dodano moc EV i CWU do danych źródłowych przyszłej analityki procesów.
- Odczyty Home Assistant są wykonywane równolegle, aby skrócić cykl próbkowania.

## 0.7.1

- Idempotentne odzyskiwanie przerwanych przebiegów planera i analityki po restarcie aplikacji.

## 0.7.0

- PPD: pełny, ciągły horyzont 96 slotów i wyłącznie ceny `PSE_API`.
- PPD: liniowy przebieg wsteczny dla przyszłych cen i ryzyka pogodowego.
- PPD: koszt odtworzenia energii uwzględnia sprawność, degradację i minimalną marżę.
- Analityka: trwałe przebiegi, jakość slotów i WAPE dla PV, zużycia, importu i eksportu.
- Diagnostyka: raporty świeżości telemetrii, kompletności planu, cen, wykonania i zablokowanych przebiegów.
- Panel: nowe widoki Analityka i Diagnostyka.

## 0.6.0 — 2026-09-09

- wdrożono aplikację Supervisor bez oznaczenia V3/V4;
- dodano własną ikonę i panel Ingress;
- utworzono odseparowaną bazę MariaDB `ems_gpt`;
- zmigrowano 50 tabel `ems_gpt_*` 1:1;
- odcięto konto aplikacji od bazy rekordera po migracji;
- przeniesiono zegar slotów, telemetrię i wznowienie po restarcie;
- przeniesiono etapowy planer oraz atomową publikację;
- przeniesiono dynamiczne SOC floor/target i polityki PPD;
- dodano bezpośredni import RCE PSE z dynamiczną marżą;
- dodano zamykanie wykonania, agregację godzinową i otwartą dobę;
- dodano profilowanie brakującego zużycia;
- wykonawca urządzeń pozostaje wyłączony do czasu wdrożenia konektora.

## Testy odbiorowe

- kompilacja Python: OK;
- instalacja i healthcheck: OK;
- MariaDB i odczyt HA: OK;
- migracja 50 tabel: OK;
- plan manualny: ACCEPTED, 54 otwarte sloty opublikowane;
- zapis wykonania: OK, slot zamknięty z 17 próbek;
- agregacja godzinowa: OK;
- agregacja dobowa: OK;
- restart wyłącznie aplikacji: OK, plan i baza zachowane;
- brak poleceń do urządzeń: potwierdzony.
