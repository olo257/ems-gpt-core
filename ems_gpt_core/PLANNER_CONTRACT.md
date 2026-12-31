# EMS-GPT Core — kanoniczny kontrakt RCE, planera i SOC

## Zasilanie domu bez rozładowania baterii

Planer porównuje cenę zakupu sieciowego z kosztem oddania 1 kWh AC ze
zmagazynowanej energii. Bateria ma ważoną wycenę energii z zakupów według
ceny zakupu i energii PV według utraconego dodatniego przychodu z eksportu.
Obliczenie uwzględnia sprawność ładowania i rozładowania. Niezidentyfikowanej
energii w baterii nie przypisuje się kosztu zakupu. Inwentaryzacja pochodzi
z zamkniętych, zmierzonych slotów i jest wyrównywana do SOC.

Przy niższej cenie sieci i wykonalnym bilansie planer powtarza obliczenia
z blokadą rozładowania w wybranych kwadransach, a potem ponownie weryfikuje
wycenę użytej trajektorii. Przy wykonalnym planie bazowym przyjmuje wariant
z blokadą tylko wtedy, gdy obniża koszt modelu całego horyzontu o ponad
0,001 PLN i zachowuje co najmniej końcowy SOC planu bazowego. Gdy plan
bazowy jest niewykonalny, GRID_FEED może przywrócić wykonalność.
Gdy opcjonalna grupa nie daje zweryfikowanego wyniku, planer może sprawdzić
maksymalnie cztery różne podzbiory (według przewagi cenowej i czasu).
Każdy przechodzi ten sam kontrakt, aktualną wycenę i porównanie z bazą.
Opcjonalne próby korzystają z istniejącego budżetu GRID_FEED; brak
zaakceptowanego wariantu pozostawia plan bazowy. Nie jest to pełne
przeszukiwanie wszystkich kombinacji.
`GRID_FEED` oznacza bezpośrednie zasilanie
odbiorów, również poza BUY. Ładowanie z sieci nadal wymaga BUY, a eksport
energii z baterii w kwadransie GRID_FEED jest blokowany. PV w pierwszej
kolejności pokrywa zapotrzebowanie odbiorów.

Wykonawca LIVE ustawia dla bieżącego kwadransa 100% w aktywnym programie
TOU przy wyłączonym ładowaniu z sieci i wyłączonej sprzedaży baterii.
Po wyjściu z reguły przywraca bazowe ustawienia TOU albo realizuje
kolejną opublikowaną akcję. Kontrola Observer odróżnia dozwolony import
na zmierzone zapotrzebowanie domu od nadmiarowego importu poza BUY.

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

## Uzupełnienie od 0.40.80: źródłowe okna SELL

Opłacalność sprzedaży z późniejszym odkupem jest warunkiem koniecznym,
ale nie wystarczającym do oznaczenia chronionego SELL. Klasyfikator wybiera
prominentne maksima w czterogodzinnym sąsiedztwie oraz przyległe sloty
mieszczące się w tolerancji ceny. Niższy lokalny szczyt nie może wchłonąć
wyższego szczytu poprzez nieograniczoną ekspansję. Odcinki poza wybranym
szczytem mogą być NEUTRAL albo należeć do pierwotnej doliny BUY.

Rozszerzenie planera nadal dopuszcza tylko NEUTRAL i nigdy nie przełamuje
wybranego SELL. Brak wykonalności nie jest naprawiany obniżeniem SOC.
Źródłowa tabela okien ma `algorithm_version=PEAKS_V2`; wpisy starszej wersji
są odtwarzane z zapisanych cen przed pierwszym planowaniem. Nie ma potrzeby
ponownego pobierania RCE z sieci. Wersja algorytmu trafia do dowodów etapu
ORIGINAL_WINDOWS. Opublikowany plan atomowo aktualizuje uprawnienia wykonawcze.


## Uzupełnienie obowiązujące od 0.40.79: pełny wolumen

Ekonomiczny wynik nie może sam uzasadniać limitu pełnego zakupu przez
ustawienie targetu o 0,2 p.p. wyżej od początku slotu. Wariant 0.40.78
umożliwiał w ten sposób 0,031 kWh ładowania i znacznie większe zasilanie
odbiorów z sieci. Limit wolumenu jest teraz osobnym kontraktem obliczanym
wstecz z pozostałego zużycia domu/HP, PV i obowiązkowych celów SOC.
Przyszłe zakupy nie są odejmowane od tego zapotrzebowania, więc drogi
późniejszy BUY nie blokuje tańszego wcześniejszego zakupu.

Każde dodatnie ładowanie z sieci osiąga maksymalne przejście do tego limitu,
z uwzględnieniem mocy baterii, limitu importu i wolnej pojemności. Kontrakt
jest identyczny w wyborze pierwotnego BUY, rozszerzeniu NEUTRAL i replay.
Publikowany target pozostaje sufitem wykonawczym wybranego przejścia,
ale nie może osłabić niezależnej kontroli pełnego wolumenu.

Małe doładowanie przy rzeczywistym końcu ładowania, np. 99,8% → 100%,
nie jest zakazane. Nie stosuje się arbitralnego minimum 0,5/1 kWh.
Opcjonalny wariant sprzedaży może potrzebować dodatkowego zapasu ponad
zużycie instalacji: dla niego kontraktem pełnego wolumenu jest fizyczny
limit importu/SOC. Ten limit także jest zachowany w replay sprzedaży;
nadal obowiązuje porównanie z wariantem bez sprzedaży i zakaz otwierania
nowych NEUTRAL wyłącznie dla eksportu. Harmonogramy HP są niezależne.


## Obowiązujący przebieg od 0.40.77

Przepływ produkcyjny realizuje `planner_policy_service.solve_buy_policy_with_daily_recovery`,
wykorzystujący `solve_buy_policy` bez zmiany modelu fizycznego.
Zastępuje wcześniejszą sekwencję deterministycznego targetu i korekt
reachability/TOU/recovery, opisaną w starszych sekcjach tego dokumentu.
Te funkcje pomocnicze pozostają dla zgodności i porównań, ale nie sterują
już produkcyjnym wyborem zakupów.

1. Pierwsza optymalizacja całego horyzontu używa wyłącznie pierwotnych BUY
   zapisanych przez RCE. PV, dom i HP, sprawności, moc, limit przyłącza,
   skonfigurowane minimum SOC oraz dzienne/końcowe cele są w jednym modelu.
2. Niewykonalność fizyczna lub celu końcowego otwiera etap odzyskiwania.
   Przy wykonalnym planie można dodatkowo sprawdzić NEUTRAL bez flagi SELL,
   z ceną niższą od najdroższego planowanego ładowania z sieci. Taki wariant
   musi po odtworzeniu obniżyć koszt całego horyzontu o ponad 0,001 PLN
   i zachować co najmniej końcowy SOC planu bazowego. Odzyskiwanie przy SOC
   poniżej minimum zachowuje pierwszeństwo. Błąd kodu lub danych nie jest
   uprawnieniem do promowania NEUTRAL.
3. Drugi etap dopuszcza kandydatów NEUTRAL niezależnie od pory dnia i wybiera
   energię według kosztu całego horyzontu. SELL pozostaje chroniony. Samo
   rozpatrzenie kandydata nie zmienia uprawnień; publikacja obejmuje tylko
   sloty z rzeczywistym importem do baterii. Po selekcji jest pełne przeliczenie.
4. Target ekonomiczny wynika z wybranego przepływu; nie ogranicza wcześniej
   taniego BUY na podstawie założenia, że później można dokupić drożej.
   Target dotyczy tylko sieci. PV może ładować baterię do 100% także przy
   niższym skonfigurowanym limicie importu.
5. Wybrana trajektoria jest odtwarzana według reguły pełnego dostępnego
   wolumenu do targetu. Koszt replay nie może wzrosnąć. Target jest publikowany
   dla konkretnego slotu; nie jest podnoszony przez późniejszą korektę PPD.
6. Opcjonalna sprzedaż nie rozszerza NEUTRAL, nie obniża wymagań i jest
   akceptowana tylko po porównaniu całego horyzontu z wariantem bez sprzedaży.
   Niepowodzenie etapu opcjonalnego pozostawia wariant bez sprzedaży.

Minima SOC i osiągalne cele dzienne nie są obniżane dla uzyskania sukcesu.
Od 0.41.17 wyłącznie po odrzuceniu pełnego kontraktu dopuszcza się jawny
niedobór udowodnionego nieosiągalnego ekonomicznego celu dobowego. Optymistyczna
granica zakłada brak rozładowania i dostępne wycenione NEUTRAL bez SELL;
poniżej tej granicy dokładny solver weryfikuje pełną trajektorię i replay.
Pozostałe cele i rezerwa techniczna są niezmienne. Wynik zawiera żądany,
osiągalny i faktycznie wybrany SOC; jeśli nadal nie można uzyskać bezpiecznego
planu, zachowany jest błąd. Gdy zmierzony
SOC już jest niższy od minimum, model pokazuje rzeczywistą wartość i wymusza
najwcześniejszą fizycznie możliwą odbudowę. Ten jawny początkowy korytarz
odzyskiwania nie zmienia skonfigurowanego minimum. Niedobór możliwy do
uniknięcia wcześniejszym zakupem nie może być ukryty jako import na odbiory
przy rezerwie. Dopuszczalny pozostaje fizyczny niedobór mocy rozładowania
oraz reszta wynikająca z siatki SOC 0,1 punktu procentowego.

Tabela `ems_gpt_rce_windows` przechowuje pierwotne flagi niezależnie od planu.
Przy migracji brakujące wpisy są rekonstruowane z surowych cen przez tę samą
funkcję klasyfikacji co importer RCE; późniejsze rozszerzenia nie są źródłem
następnego przebiegu. Okna wykonawcze i przepływy są publikowane atomowo.

Niewykonalność całego horyzontu po opisanym odzyskiwaniu zatrzymuje publikację energii, zachowuje
ostatni zaakceptowany plan i jawny błąd; nie blokuje harmonogramu HP.
Optymalizacja odbywa się na dyskretnej siatce SOC, więc wynik nie jest
certyfikatem dokładnego optimum ciągłego.


Status: obowiązujący; uaktualniono dla wersji 0.40.72. Ten dokument jest źródłem prawdy dla implementacji,
testów, diagnostyki i odbioru produkcyjnego. Zmiana sprzeczna z kontraktem nie
może zostać scalona bez jawnej aktualizacji dokumentu i testów regresyjnych.

## 1. Jednostka planowania

- Jednostką jest slot 15-minutowy w `ems_gpt_slots`.
- Plan obejmuje wszystkie ciągłe, niezamknięte sloty z dostępną ceną RCE, a nie
  arbitralną liczbę sąsiednich slotów.
- Granicą planu jest ostatni ciągły niezamknięty slot z zatwierdzoną ceną RCE.
  Jeżeli dostępna jest część bieżącej doby i cała następna doba, oba odcinki
  tworzą jeden plan. Replan nie może kończyć się na granicy dnia ani na 96
  rekordach.
- Dla każdego slotu tego horyzontu muszą istnieć prognozy zużycia i PV. Brak
  prognozy nie oznacza zera: przy niepełnej historii składników zachowywana
  jest poprzednia kompletna prognoza tego samego slotu, w tym z ostatniej
  opublikowanej migawki planu. Prognoz z innych slotów, dni ani wykonania nie
  wolno kopiować. Pozostały `NULL` odrzuca cały przebieg.
- Przejście miesiąca nie może wyzerować prognozy PV. Przy braku kompletnego
  profilu danego miesiąca używany jest najbliższy kompletny profil historyczny,
  z cyklicznym dystansem miesięcy (grudzień sąsiaduje ze styczniem).
- Chwilowy brak źródła PV zachowuje kompletne wartości SQL dla tych samych
  slotów. Braki można odtworzyć z ostatniej poprawnej migawki opublikowanego,
  zaakceptowanego planu; nie wolno kopiować prognoz innej doby ani wykonania.
  Wykorzystanie zapisu SQL i miesiąc wybranego profilu są jawne w audycie.
- Każdy przebieg pracuje na jednej migawce danych wejściowych i publikuje cały
  zaakceptowany plan atomowo. Plan częściowy nie może zastąpić ostatniego
  poprawnego planu.
- Aktualny, rozpoczęty slot nie jest ponownie planowany. Pierwszym zmienianym
  rekordem jest następny nieotwarty slot.
- Każdy replan odczytuje bieżący SOC ponownie z `sensor.inverter_battery` i
  używa go jako stanu początkowego pierwszego nieotwartego slotu. Nie wolno
  używać SOC z poprzedniego planu ani historycznego zamknięcia doby.

## 2. Import RCE

Import i planowanie są dwoma niezależnymi etapami.

1. Pobrać ceny dla wskazanego dnia.
2. Zweryfikować oczekiwaną liczbę ciągłych slotów i komplet obu cen.
3. Wyznaczyć okna BUY/SELL na pełnym, dostępnym horyzoncie cen i zatwierdzić
   je razem z cenami jako wejście RCE. `ingestion_service.py` jest jedynym
   właścicielem zapisów `buy_window`, `sale_window` i `market_window`.
4. Dopiero kompletny zestaw zatwierdzić trwałym zdarzeniem RCE.
5. Po zatwierdzeniu uruchomić pakiet planowania na pełnym ciągłym horyzoncie.

Standardowy dzień ma 96 slotów. Dzień zmiany czasu ma liczbę wynikającą z osi
czasu. `rows == expected` jest warunkiem zatwierdzenia; stała liczba 96 nie
może być użyta jako uniwersalny warunek.

Błąd prognozy lub planera po zatwierdzeniu cen:

- nie zmienia importu RCE na `ERROR`;
- nie powoduje ponownego pobierania ani częściowego nadpisania cen;
- ma własny status i zdarzenie diagnostyczne;
- pozostawia ostatni poprawny plan, a jeśli jest on nieaktualny — blokuje nowe
  komendy wykonawcze;
- odrzucony kandydat pozostaje zapisany przez 90 dni w oddzielnej historii
  prób planera i jest dostępny w API oraz panelu tylko do odczytu; nie może
  zastąpić zaakceptowanego planu ani zasilać PPD lub wykonawcy.

## 3. Kolejność przebiegów planera

Kontrakt wymaganej trajektorii SOC jest wyznaczany bez udziału wyniku
optymalizacji ekonomicznej: najpierw obciążenie bazowe i HP, prognoza PV,
sprawności, rezerwa oraz dopuszczone przez RCE okna BUY wyznaczają wymagane SOC
i terminy uzupełnienia. Dopiero potem optymalizator wybiera przepływy i
ekonomiczne wykorzystanie zakupów w granicach tego kontraktu. Przebieg
ekonomiczny nie może obniżać wymaganych rezerw ani celu zamknięcia doby.
W każdym dozwolonym slocie BUY planer wykorzystuje maksymalny dostępny wolumen
ładowania wyłącznie do osiągnięcia wyliczonego dla tego slotu `soc_charge_target_pct`,
z zachowaniem wykonalności wymaganego SOC na końcu okna i późniejszego obciążenia
domu w tym samym oknie. Planer zachowuje alternatywne trajektorie SOC, gdy
natychmiastowe osiągnięcie sufitu uniemożliwiłoby późniejsze ładowanie wraz z
oddzielnym zasilaniem domu z sieci.
Target jest twardym sufitem zakupu, nie celem ładowania do 100%; może być dynamiczny,
gdy SOC ma pokryć prognozowane zużycie do kolejnego okna PV/BUY. Ładowanie ograniczają
też pojemność baterii, moc falownika i limit importu obiektu. Do horyzontu trafiają tylko sloty z kompletnymi cenami RCE;
brak ceny nie tworzy nieodpłatnego ani dozwolonego zakupu.
Podczas rzeczywistego ładowania baterii w BUY sieć może osobno zasilać
prognozowane zużycie domu w tym samym slocie, z zachowaniem łącznego limitu
importu obiektu. Ten przepływ pozostaje `grid_load_kwh`, nie jest liczony jako
zakup do baterii (`planned_buy_kwh` / `grid_charge_kwh`) i nie uprawnia do
importu na zużycie w slocie bez faktycznego ładowania.
Wykonawca otrzymuje najwyższy target rzeczywiście wybranego ciągu zakupów już
od pierwszego slotu tego ciągu. Wymagany SOC na końcu okna jest sprawdzany
osobno; opcjonalny szczyt wcześniejszego ładowania nie jest nowym wymogiem SOC.
Historyczny punkt odniesienia końca doby wynosi 40–45% SOC i chroni przed jego
zaniżaniem. Jeśli okno BUY kolejnej lokalnej doby przypada przed codziennym
startem CWU o 06:00, poprzedni cel dobowy jest wymagany po ostatnim ciągłym
oknie BUY przed 06:00, a nie przed północą. Wcześniejszy SOC nadal wynika z bilansu wstecznego
zużycia, PV, sprawności, rezerwy oraz fizycznej dostępności ładowania BUY, więc
plan utrzymuje energię do najbliższego PV/BUY i nie wymusza drogiego zakupu
przed tańszym oknem.
Każde przyszłe okno doby (w tym jutro po 14:00) jest uwzględniane wyłącznie,
gdy kompletne ceny RCE i prognozy znajdują się w ciągłym horyzoncie planu.
Niewykonalność celu jest raportowana jako niedobór, bez cichego obniżenia celu
do rezerwy.
Recovery osiągalności może obniżyć pośrednie ograniczenia trajektorii.
Od 0.40.54 wykonawczy sufit ciągłego BUY jest dodatkowo ograniczony fizycznym
maksimum osiągalnym na końcu tego okna, niezależnie od ścieżki ekonomicznej.
Oryginalny cel pozostaje oddzielnym żądaniem w audycie. Przy niewykonalnym
zamknięciu plan zachowuje oryginalny target w audycie, wyłącza sprzedaż baterii
i raportuje osiągalny SOC oraz różnicę do celu. Gdy nieosiągalny jest pośredni
most SOC, wymóg wykonawczy może spaść wyłącznie do wyliczonej osiągalności i
nie poniżej rezerwy technicznej; niedobór pozostaje widoczny w audycie.

Surowy bilans powyżej 100% trafia do walidatora bez wcześniejszego obcięcia;
nie stanowi żądania zakupu do pełnej baterii. Zdarzenie
`soc_charge_target_physical_limit` zapisuje liczbę takich slotów, maksymalne
surowe zapotrzebowanie oraz żądany i wykonalny target każdego ograniczonego BUY.
Wspólny wykonalny target obowiązuje od początku okna. W wybranym slocie zakup
nadal wykorzystuje pełny fizyczny wolumen do tego targetu; osiągalne cele
90–100% pozostają dopuszczone, jeśli wynikają z zapotrzebowania.

Od 0.40.55 kontrola osiągalności, tak jak dispatch, dopuszcza równoczesne
zasilanie domu z sieci i rzeczywiste ładowanie baterii w BUY. Do limitu
importu obiektu wlicza sumę obu przepływów. Samo zasilanie domu nie jest
ładowaniem i nie tworzy takiego wyjątku. Pobór domu nie może wyzerować
wykonalnej mocy ładowania, jeśli limit sieci pozostawia na nią miejsce.

Od 0.40.56 świeży pomiar SOC jest odnoszony do czasu pomiaru, a nie bezpośrednio
do początku następnego slotu. Przed optymalizacją prognozowana jest zmiana SOC
przez pozostały czas bieżącego slotu na podstawie świeżej mocy DC baterii.
Obowiązują limity fizyczne, a przy ładowaniu wyłącznie z sieci także aktywny
target. Nieaktualna lub brakująca moc nie daje kredytu za niewykonane ładowanie;
planowane rozładowanie stanowi konserwatywny wariant zastępczy.
Audyt `replan_soc_time_alignment` rozdziela pomiar, prognozę na granicę slotu
i pozostały bilans energii. Aktywny slot nie jest ponownie publikowany.

Pełny replan od 0.40.56 jest wyzwalany przez import RCE, początek okna
BUY/SELL (w poprzedzającym slocie) albo istotne zdarzenie bilansu. Nie jest
obowiązkowym przebiegiem co 15 minut. Wewnątrz ciągłego okna poprawne wykonanie
nie wyzwala nowej optymalizacji. Kontrola i wykonawca działają co minutę.
Progi i reguły deduplikacji definiuje sekcja „Harmonogram replanu” w DOCS.md:
SOC 5 p.p., prognoza na 6 godzin: co najmniej 1 kWh i 20%, po BUY niedobór
0,25 kWh lub 2 p.p. względem końcowego planu. Zagrożenie minimum, nowa
kwalifikacja HP, restart/powrót telemetrii i błędy również wyzwalają replan.
Przyczyny i kontrola końca BUY są jawne w statusie i zdarzeniach. Brak danych
wykonania nie jest interpretowany jako zerowe ładowanie.


W trakcie realizacji wybranego BUY jego zaakceptowany target jest utrzymywany
na pozostałych slotach tego samego ciągłego okna RCE BUY. Samo przesunięcie
horyzontu nie obniża progu zatrzymania ładowania. Zwiększone zapotrzebowanie
może podnieść cel, a zmieniony limit konfiguracji go ogranicza. Niedobór wobec
fizycznej osiągalności jest raportowany osobno i wyłącza sprzedaż baterii;
wykonawca nadal wykorzystuje pełny wolumen do targetu lub końca BUY. Cel nie
przechodzi przez przerwę w oknie, SELL ani do późniejszego niezależnego BUY.

Importer RCE zachowuje wyłączną odpowiedzialność za uprawnienia BUY/SELL.
Po przygotowaniu prognoz domu, HP i PV może rozszerzyć istniejącą nocną dolinę
BUY w godzinach 00:00–06:00 o sąsiednie sloty bez SELL. Wymagana pojemność
czasowa wynika z bilansu wstecznego całego dostępnego horyzontu, ze skończoną
pojemnością przyszłych BUY i rzeczywistą nadwyżką PV; nie z bazowego SOC TOU.
W kalkulacji dostępnego ładowania uwzględnia się moc baterii, pobór domu i limit
sieci, a w zapotrzebowaniu rezerwę, bufor i korektę niepewności.

Importer wybiera najtańszy opłacalny sąsiedni slot. Koszt zakupu po stratach
ładowania/rozładowania, degradacji i wymaganej marży nie może przewyższać
ważonej ceny unikanej energii poranka przed kolejnym dziennym BUY.
Otwarcie uprawnienia nie wymusza zakupu ponad dynamiczny target. Nie zmienia
SELL, cen RCE, zakończonych slotów ani dziennych uprawnień. Zmiana nocnych
uprawnień i publikacja planu należą do jednej transakcji; odrzucenie kandydata
wycofuje także jego rozszerzenie BUY. Niekompletna prognoza blokuje rozszerzenie.

Audyt pokrycia energii poranka obejmuje dostępne sloty 06:00–12:00 oraz okres
od ostatniego poprzedzającego BUY. Krótki BUY wewnątrz poranka wnosi wyłącznie
swoją fizyczną pojemność i nie zeruje dalszego zapotrzebowania. Brakujący zapas
lub istotne zasilanie domu z sieci poza rzeczywistym ładowaniem są jawnie
oznaczane `MORNING_ENERGY_SHORTFALL`. Wariant fizycznie wykonalny może nadal
zostać opublikowany jako plan awaryjny, lecz nie jako pełne pokrycie `OK`.

W prognozie bilansu obciążenie `HP_DHW` jest już zawarte w zużyciu bazowym.
Dodatkowo uwzględniany jest zaplanowany cykl `HP_HEAT_DHW`; nie należy
doliczać ponownie profilu `HP_DHW`.

Każdy pakiet wykonuje etapy w tej kolejności:

1. `RCE_RAW` — skopiowanie zatwierdzonych cen do tabeli roboczej.
2. `WINDOWS` — walidacja okien BUY/SELL zapisanych przez import RCE.
   Planer nie wyznacza ich ponownie ani nie zapisuje do `ems_gpt_slots`;
   każdy slot musi mieć dokładnie jeden stan: `BUY`, `SELL` albo
   `NEUTRAL`, bez nakładania BUY i SELL.
3. `FORECAST_LOAD` — prognoza zużycia bazowego oraz sterowalnych odbiorników.
4. `FORECAST_PV` — prognoza PV1, PV2 i sumy, z oddzielnymi korektami.
5. `ENERGY_BALANCE` — bilans fizyczny każdego slotu.
6. `BATTERY` — możliwe ładowanie i rozładowanie z ograniczeniami mocy,
   pojemności, sprawności i rezerwy technicznej.
7. `DEFICIT` — niedobór energii do następnego wykonalnego uzupełnienia PV lub
   BUY oraz wybór ekonomicznych slotów zakupu.
8. `SOC` — wynikowe `soc_target`, `soc_floor`, SOC przed i po slocie.
9. `SURPLUS` — PV pokrywa autokonsumpcję, następnie ładuje baterię do
   fizycznego maksimum 100%, niezależnie od `soc_target`. Target ogranicza
   wyłącznie import z sieci. Po osiągnięciu 100% SOC PPD może dopuścić CWU,
   potem EV; pozostała nadwyżka jest sprzedawana tylko przy cenie > 0 PLN/kWh,
   a ograniczenie produkcji jest ostatnią możliwością.
10. `PLAN DECISIONS` — planer publikuje trajektorię SOC, fizyczne przepływy,
    ilości importu/eksportu baterii i polityki użyte w bilansie.
11. `PPD` — osobny `ppd_service.py` odczytuje aktualny plan, wylicza wolny PV
    z prognozy, obciążenia bazowego i HP oraz PV→baterii, zapisuje końcowy
    podział CWU/EV/eksport/ograniczenie i tworzy okna procesów. Nie zwraca
    żadnego wejścia do targetu.
12. `VALIDATE` — kontrola całego horyzontu; dopiero potem atomowa publikacja.

Planer może wykonywać wiele przebiegów po tej samej tabeli roboczej, ale każdy
etap modyfikuje wyłącznie pola należące do niego. Planer nie zapisuje końcowego
podziału PV ani rekomendacji — te pola należą wyłącznie do PPD. Okna cenowe pozostają
niezmiennym wejściem z importu RCE przez wszystkie przebiegi planera. Jeżeli walidacja jednego slotu
nie przejdzie, kolejny przebieg może zmienić wybór przyszłego BUY/SELL lub
alokację energii. Nie wolno naprawiać błędu przez kopiowanie `soc_floor` do
`soc_target`, zakup poza BUY ani sprzedaż nadwyżki potrzebnej baterii.

### 3.1. Walidacja fallbacku kontraktu SOC

Końcowy walidator używa wymagania SOC faktycznie egzekwowanego przez ostatni
zakończony przebieg optymalizatora. Gdy fallback usuwa niewykonalny, opcjonalny
kontrakt, walidator może zejść tylko do niezależnie obliczonego minimum
bezpieczeństwa i aktywnego celu dobowego. Rezerwa techniczna, zakaz zakupu poza
BUY, limity importu oraz zakaz sprzedaży poza SELL pozostają twarde.

## 4. Bilans energii slotu

### Zakup z sieci wyłącznie do ładowania baterii

- Planer przypisuje planowany zakup wyłącznie do `grid_charge_kwh` w
  dozwolonym oknie BUY. Import ten ładuje baterię i pozostaje odrębny od
  `grid_load_kwh`.
- Zwykły, możliwy do uniknięcia import na zużycie domu jest zabroniony poza
  BUY oraz w BUY bez rzeczywistego ładowania baterii. Gdy slot BUY rzeczywiście
  ładuje baterię, osobny przepływ `grid_load_kwh` może pokryć bieżący load.
- Rzeczywisty niedobór mocy może pozostać w `grid_load_kwh` tylko wtedy, gdy
  bateria osiąga limit rozładowania w slocie albo jej SOC dochodzi do rezerwy
  technicznej (w tym gdy stan początkowy jest już poniżej rezerwy). Jest to
  fizyczny import na bieżące odbiory, a nie decyzja zakupowa planera.
- Taki residual nie może zwiększyć `planned_buy_kwh` ani `grid_charge_kwh`,
  tworzyć BUY, uzasadniać ładowania ani zachowywać baterii do późniejszej
  sprzedaży. Pozostaje jawnie zapisany jako `grid_load_kwh`; Pass 4 nadal
  odrzuca możliwy do uniknięcia grid-to-home.
- Tolerancja jednego kwantu SOC służy wyłącznie rozliczeniu zaokrągleń.
  Każdy import, wraz z ładowaniem i obciążeniem domu, nadal podlega fizycznemu
  limitowi sieci, mocy baterii, pojemności, SOC i sprawności.
- Import baterii wraz z innymi przepływami nadal musi spełniać fizyczny limit
  sieci, moc baterii, pojemność, SOC i ograniczenia sprawności.

Dla każdego slotu musi zachodzić, z jedną konwencją punktu pomiarowego:

`PV + rozładowanie baterii + import = zużycie + ładowanie baterii + eksport`

Eksport należy rozdzielić na:

- celową sprzedaż energii z baterii;
- sprzedaż nadwyżki PV.

Sprzedaż nadwyżki PV jest pozabilansowa dla wyznaczania przyszłego deficytu
baterii: nie tworzy długu energetycznego i nie zwiększa zakupu. Nadal pozostaje
częścią fizycznego bilansu slotu i wyniku finansowego.

W jednym slocie bateria nie może być jednocześnie ładowana i rozładowywana.
Ładowanie baterii podlega limitowi `battery_max_power_kw` (domyślnie 5 kW, czyli
1,25 kWh na slot 15-minutowy). Łączny pobór domu i ładowania baterii podlega
`grid_import_limit_kw` (domyślnie 12 kW, czyli 3 kWh na slot). Każdy przepływ
musi też spełniać limit czasu 0,25 h, dostępną pojemność, SOC, sprawność i progi
techniczne.

Optymalizator używa dyskretnych stanów SOC. Zmiana energii wewnętrznej baterii
w każdym slocie musi być równa różnicy SOC przed i po slocie pomnożonej przez
pojemność. Energia PV mniejsza od kwantu stanu nie może być raportowana jako
ładowanie baterii bez odpowiadającej jej zmiany SOC; pozostaje jawnie
przypisana do eksportu albo ograniczenia produkcji. Walidator odrzuca plan,
jeśli ilości przepływów i przejście SOC nie są zgodne.

## 5. `soc_target`

`soc_required_pct` jest wymaganym zapotrzebowaniem energetycznym do realnego,
wykonalnego źródła uzupełnienia: prognozowanego PV albo dopuszczonego okna BUY.
`soc_target` / `soc_charge_target_pct` jest sufitem wykonawczego ładowania z sieci.
Wymagane SOC i termin końca okna są niezależne od opcjonalnego zwiększenia
zakupu w tańszym wcześniejszym BUY w celu zastąpienia droższego późniejszego BUY.

Opcjonalny sufit jest ograniczony bilansem przyszłego zapotrzebowania bez
zakładania przyszłych zakupów, z uwzględnieniem użytecznego PV, sprawności,
wymaganych rezerw i pojemności baterii. Sama tania lub ujemna cena nie tworzy
zapotrzebowania na dodatkowy zapas. Pełny bilans horyzontu wybiera rzeczywistą
ilość zakupu. Wykonawca otrzymuje wspólny najwyższy target wybranego ciągu
zakupów od pierwszego slotu; przerwa w zakupach rozpoczyna nowy ciąg.

`soc_target` ogranicza ładowanie z sieci. Nie ogranicza ładowania z PV, które
może uzupełniać baterię do fizycznego maksimum 100%. Dopiero po osiągnięciu
100% SOC PPD może dopuścić CWU/EV na podstawie prognozowanej nadwyżki, a
executor ponownie weryfikuje rzeczywisty SOC i moc PV. Jeżeli odbiornik działa,
jego pobór naturalnie zmniejsza eksport albo ograniczenie produkcji.

Techniczne minimum SOC jest granicą awaryjną, nie celem operacyjnym. Planowana
ścieżka nie może celowo sprowadzać baterii do tej wartości ani uzależniać
wykonalności od idealnego rozpoczęcia prognozowanego PV. Target zawiera zapas
wynikający z konserwatywnej korekty zużycia i PV.

Historyczny punkt odniesienia SOC na zamknięcie doby wynosi 40–45%.
Ważona średnia rzeczywistych zamknięć 7/14/28 dni jest ograniczana do tego
pasma, aby błędne historyczne zamknięcia nie zaniżały zapasu. Jeśli okno BUY
nowej lokalnej doby przypada przed codziennym startem CWU o 06:00, cel
poprzedniej doby jest wymagany po ostatnim ciągłym oknie BUY przed 06:00,
a nie przed północą. Do tego czasu niezależny bilans bezpieczeństwa utrzymuje
zapas na prognozowane zużycie, w tym CWU, do najbliższego PV/BUY; planer nie
wymusza wcześniejszego zakupu przed tańszym oknem.

Niezależny bilans bezpieczeństwa używa skonfigurowanego `battery_min_soc_pct`
bez dodatkowej, sztywnej granicy 15%. Bufor `soc_replenishment_buffer_pct`
pozostaje osobnym zapasem do PV/BUY (domyślnie 2 p.p.); wymagany SOC uwzględnia
też przyszły deficyt domu i HP, sprawności oraz `forecast_uncertainty_weight`.
Ustawienie minimalnego SOC falownika jest niezależnym zabezpieczeniem sprzętowym.
Wymaganie końca doby jest maksimum historycznego punktu odniesienia i rezerwy
wynikającej z bilansu nocnego w dostępnym horyzoncie.

BUY odciąża wcześniejszy bilans wyłącznie o fizycznie dostępną moc i czas
ładowania poza SELL. PV odciąża go tylko o nadwyżkę po odbiorach, ograniczoną
mocą ładowania. Początek okna bez wystarczającej energii nie zeruje deficytu.
Optymalizator wybiera ekonomicznie uzasadnione zakupy spełniające ten bilans;
końcowe kontrakty SOC odejmują wyłącznie faktycznie przydzielone zakupy.

Fallback najpierw usuwa SELL_BAT; może obniżyć niewykonalne wymaganie
historyczne końca doby, także na końcu pełnego horyzontu, ale nie może
obniżyć niezależnej rezerwy bezpieczeństwa. Jeżeli po obniżeniu celu
historycznego do wymagania bezpieczeństwa ten stan nadal jest nieosiągalny,
planner odrzuca przebieg i zachowuje ostatni poprawny plan.
Niewykonalny bilans bezpieczeństwa powoduje jawny błąd i odrzucenie wariantu.
Brak cen/prognoz poza horyzontem nie stanowi potwierdzenia bezpieczeństwa
kolejnej nocy. Po rozszerzeniu horyzontu bilans musi być przeliczony.

Target obejmuje:

- prognozowane zużycie do granicy uzupełnienia;
- zaplanowane sterowalne odbiorniki;
- straty ładowania i rozładowania;
- rezerwę techniczną i niepewność prognozy;
- przyszłe PV, które faktycznie może trafić do baterii;
- energię potrzebną do wykonania zaakceptowanej przyszłej sprzedaży baterii.

Target nie jest progiem sprzedaży i nie może być kopiowany z floor. Powinien
być zwykle wyższy od floor i nigdy nie przekracza 100%. Wymaganie mostu ponad
pojemność jest fizycznie niemożliwe i nie może zostać przekształcone w cel
zakupu do 100%. Planer zachowuje techniczną rezerwę, wyłącza sprzedaż baterii
i jawnie raportuje niewykonalność, gdy bilans wymagałby możliwego do uniknięcia importu na dom poza fizycznym limitem mocy baterii lub rezerwą SOC.

Planowany zakup energii służy wyłącznie ładowaniu baterii. Planer nie może
zamieniać fizycznego `grid_load_kwh` w `planned_buy_kwh` ani kupować energii
na bieżące zużycie lub w celu zachowania baterii do późniejszej sprzedaży.
Niedobór pokrywany przez sieć po osiągnięciu limitu mocy rozładowania albo
rezerwy SOC pozostaje wyłącznie fizycznym `grid_load_kwh` i nie jest komendą
zakupu.

## 6. `soc_floor`

`soc_floor` jest wyłącznie dolną granicą celowej sprzedaży z baterii.

- Nie ogranicza naturalnego rozładowania baterii na zużycie domu; tu obowiązuje
  rezerwa techniczna BMS/konfiguracji.
- W slocie bez `SELL_BAT` ma wartość rezerwy technicznej i nie niesie targetu.
- W slocie `SELL_BAT` jest wynikiem zaakceptowanej ilości sprzedaży i końcowego
  SOC tego slotu.
- Celowa sprzedaż nie może zakończyć slotu poniżej `soc_floor` ani naruszyć
  energii zarezerwowanej przez `soc_target`.
- Dla aktywnego programu TOU floor sprzedaży obejmuje jego bazowy próg SOC oraz
  prognozowaną energię odbiorów do wejścia następnego, niższego programu. Chroni
  to przed importem domu bezpośrednio po zakończeniu sprzedaży.
- Tylko programy 5 i 6 mogą czasowo zejść poniżej bazowego progu: ten sam plan
  musi zawierać ilościowy BUY w skonfigurowanym krótkim horyzoncie i zachować
  wymagany SOC zamknięcia doby. Brak któregokolwiek warunku przywraca baseline.

## 7. Priorytet wykorzystania PV

Prognozowane i rzeczywiste PV jest alokowane w kolejności:

1. autokonsumpcja odbiorników;
2. ładowanie baterii PV do fizycznego maksimum 100%;
3. po osiągnięciu 100% SOC: CWU, następnie EV;
4. sprzedaż pozostałej nadwyżki PV wyłącznie przy cenie > 0 PLN/kWh;
5. ograniczenie produkcji jako ostatnia możliwość.

`soc_target` ogranicza wyłącznie energię ładowania z sieci i nie może
zablokować ładowania PV ponad target. CWU/EV wymagają zatwierdzenia PPD,
osiągniętego fizycznego SOC 100% i świeżej, rzeczywistej nadwyżki. Pozostała nadwyżka PV
jest sprzedawana tylko przy dodatniej cenie; cena nie zmienia kolejności
CWU → EV → sprzedaż, a przy cenie niedodatniej nadwyżkę należy ograniczyć.

Okno PPD jest wyłącznie pozwoleniem. W trybie AUTO wykonawca ponownie sprawdza
świeżą telemetrię. Poniżej 100% SOC blokuje odbiory elastyczne; po osiągnięciu
100% liczy nadwyżkę dostępną dla CWU/EV jako `PV - load`. Moc już pracujących CWU/EV jest dodawana
z powrotem wyłącznie na potrzeby histerezy. Odbiory te nie wracają do `load`,
`soc_target`, `soc_required` ani planowanej trajektorii SOC.

## 8. Ekonomiczne BUY i SELL

- Okna są wynikiem cen całego dostępnego horyzontu, sprawności, kosztu degradacji
  i ograniczeń fizycznych; nie są stałymi godzinami.
- BUY jest wybierany spośród najtańszych wykonalnych slotów przed terminem
  targetu. Jeśli jeden slot nie wystarcza, zakup rozszerza się na kolejne
  najtańsze sloty.
- Nie wolno kupować w SELL ani kupować tylko dlatego, że bieżący SOC jest niski,
  jeżeli PV przed terminem bezpiecznie pokryje deficyt.
- SELL_BAT jest dopuszczalny tylko przy cenie sprzedaży większej od zera,
  dla energii ponad wszystkie przyszłe zobowiązania i tylko gdy pełny cykl ma
  dodatni wynik netto. Warunek ceny jest sprawdzany podczas wyznaczania okna,
  optymalizacji oraz końcowej walidacji publikowanego przepływu.
- Przed publikacją SELL_BAT planer porównuje pełny plan z wariantem bez sprzedaży
  przy tej samej prognozie i wymaganym SOC. Różnica obejmuje faktyczne zakupy
  wybrane przez oba warianty, straty baterii, koszt energii pozostawionej na
  końcu horyzontu oraz import dla domu. Sprzedaż odpada, jeżeli obniża wynik
  netto lub zwiększa import na potrzeby domu ponad próg techniczny.
- Nie wolno doprowadzić sprzedażą do zakupu w droższym oknie, jeśli tańszy,
  wcześniejszy zakup lub rezygnacja z części sprzedaży daje lepszy wynik.
- Jeżeli wcześniejszy BUY zajmuje pojemność, a najbliższa nadwyżka PV byłaby
  eksportowana po cenie niższej od kosztu zakupu, planer musi porównać pełny
  wariant standardowy z wariantem PV-first. Przesunąć wolno wyłącznie energię
  ponad minimum potrzebne do bezpiecznego dotarcia do PV; publikowany jest
  wariant z lepszym wynikiem netto przy tym samym terminalnym SOC.

## 9. Replan

Replan używa ostatniego kompletnego, zatwierdzonego zestawu RCE i najświeższych
prognoz oraz SOC. Nie modyfikuje rozpoczętego ani zamkniętych slotów.

Replan jest wymagany:

- bezpośrednio po kompletnym imporcie RCE;
- po otwarciu każdego nowego slotu, jeżeli zmiana SOC/prognozy wpływa na
  wykonalność planu;
- po restarcie, gdy ostatni plan jest nieobecny, nieciągły albo starszy od
  zatwierdzonych wejść;
- po istotnej zmianie konfiguracji planera.

Przebiegi ciężkie są serializowane. Planowanie musi zakończyć się przed otwarciem
następnego slotu; przekroczenie budżetu odrzuca nowy plan. Kolejny replan może
rozpocząć się dopiero po zwolnieniu blokady. Porażka replanu nie usuwa ostatniego
poprawnego planu, ale plan nieaktualny względem aktywnego slotu lub wejść nie może
generować nowych komend.

## 10. Warunki publikacji i bezpieczeństwa

Publikacja jest dozwolona wyłącznie, gdy:

- horyzont jest ciągły, a ceny kompletne;
- liczba opublikowanych wierszy jest równa liczbie wszystkich ciągłych,
  niezamkniętych slotów wejściowych aż do końca dostępnego RCE;
- prognoza zużycia nie ma `NULL` w żadnym slocie horyzontu;
- każdy slot przechodzi bilans energii z tolerancją numeryczną;
- SOC i wszystkie przepływy są wykonalne;
- BUY/SELL/NEUTRAL oraz polityki PPD są jednoznaczne;
- `soc_target` i `soc_floor` zachowują swoje odrębne definicje;
- nie ma jednoczesnego ładowania/rozładowania ani BUY/SELL;
- nadwyżka PV jest liczona dopiero po potrzebach baterii;
- cały pakiet mieści się w budżecie czasu.

Wykonawca pozostaje domyślnie wyłączony. Publikacja planu nie jest zgodą na
sterowanie. Włączenie wykonawcy wymaga osobnej decyzji operatorskiej oraz świeżej
telemetrii, aktualnego zaakceptowanego planu i spełnionych bram bezpieczeństwa.

## 11. Kontrakt pompy ciepła

- Każdy przebieg inicjuje `heat_pump_window=0`; nie wolno kopiować wartości z
  poprzedniego opublikowanego planu.
- Aktywny profil sezonowy z panelu wyznacza tryb HP, opcjonalny próg
  rzeczywistej temperatury ogrodu, okno i wymaganą liczbę odczytów,
  okna pracy oraz czasy cykli i przerw. Przy kwalifikacji temperaturowej
  grzanie wymaga odczytów poniżej progu, a chłodzenie powyżej progu.
- Wiosna/jesień zachowuje wyjściowe nastawy dotychczasowego planera.
  Zima domyślnie obejmuje 24 h w trybie Heat+DHW. Lato domyślnie pracuje
  w DHW only i oferuje Cool+DHW w konfigurowalnych oknach. Poza nimi
  obowiązuje DHW only. Sezon jest wybierany ręcznie w panelu.
- Optymalizator zachowuje rzeczywistą kolejność kwadransów między oknami.
  Przy oknie przez północ pełny cykl jest planowany w ramach jednej doby
  pracy. Zbyt mała dostępność okien powoduje raport brakujących godzin
  i zachowanie najlepszego wykonalnego harmonogramu.
- Niezależny harmonogram jest zapisywany przed walidacją rynku i energii.
  Optymalizator SOC uwzględnia dokładnie sloty zapisane przez harmonogram.
  Tryb HP dla wykonawcy pochodzi z tego samego zapisu slotu. Chłodzenie
  jest odjęte z uczonego obciążenia domu i doliczane tylko dla zaplanowanego
  Cool+DHW. Dla starszej zachowanej prognozy o nieznanym składzie planer
  nie dolicza powtórnie chłodzenia i zapisuje ostrzeżenie.
- `BUY` nie wyznacza granic okna HP. HP może pracować w slocie `SELL`,
  ponieważ jest procesem krytycznym; w takim slocie planer blokuje
  `SELL_BAT`, a `SELL_PV` może wykorzystać wyłącznie nadwyżkę PV po load
  domu i HP. HP nie tworzy BUY ani nie zezwala na import w SELL/NEUTRAL.
- Planer nie odczytuje PPD ani override'ów. `heat_pump_window` zawsze opisuje
  rekomendowany przebieg użyty w bilansie i target.
- `AUTO`, `FORCE_ON` i `FORCE_OFF` należą do warstwy PPD/executora. Zmieniają
  decyzję efektywną, ale nie przepisują rekomendacji planera.
- Dla minionych slotów dnia planer zakłada wykonanie własnego opublikowanego
  `heat_pump_window`; rzeczywiste odstępstwo pozostaje w analityce wykonania.
- Miniony slot bez opublikowanego planu lub z `NULL` w `heat_pump_window`
  nie daje zaliczenia ogrzewania. Planowanie trwa dalej, a brak jest zapisany
  w audycie `hp_elapsed_plan_history_missing`. Nie zmienia to historii w bazie
  ani ścisłej walidacji bieżących flag BUY/SELL/HP.
- Energia HP jest dodawana do bilansu i targetu wyłącznie dla zakwalifikowanego
  profilu. HP może zwiększyć potrzebne ładowanie baterii, ale samo nie tworzy
  okna BUY.

## 12. Kontrakt granicy PPD

- `BATTERY_IMPORT`, `SELL_BAT` i `HP_HEAT_DHW` są planowane ilościowo
  wyłącznie przez planer. PPD nie posiada drugiej implementacji ekonomiki,
  okien ani targetu dla tych procesów.
- PPD kopiuje ich zamrożone decyzje do wersjonowanej macierzy procesów.
- PPD publikuje `SELL_PV` jako osobny proces. Pole decyzji opisuje politykę
  `ALLOWED/BLOCKED`, a `eligible` opisuje planowane `ON/OFF`. Cena mniejsza
  lub równa zero daje `BLOCKED + OFF`; dodatnia cena bez nadwyżki daje
  `ALLOWED + OFF`. Proces nie uruchamia skryptu sprzedaży baterii.
- `PV_CWU` i `PV_EV` są jedynymi procesami, których okna PPD może wyliczyć po
  publikacji planu; nie zmieniają one targetu. Korzystają ze wspólnego okna
  dopuszczenia od istotnej dodatniej nadwyżki planu po osiągnięciu 100% SOC;
  osobne progi mocy są stosowane dopiero przez runtime guard.
- Ich wykonanie w `AUTO` wymaga świeżej telemetrii, SOC co najmniej 100%
  i nadwyżki `PV - load`.
  CWU ma pierwszeństwo przed EV, a brak danych lub utrata nadwyżki wymusza OFF.
- Executor nakłada override na decyzję planowaną i zapisuje osobno stan
  planowany, efektywny oraz obserwowany.
- Żadna tabela wynikowa PPD ani executora nie może być wejściem planera.

## 13. Publikacja cen do Home Assistant

Zakup i sprzedaż pochodzą zawsze z tego samego aktywnego slotu i są publikowane
wyłącznie do istniejących helperów:

- `input_number.ems_gpt_cena_zakupu_biezaca`;
- `input_number.ems_gpt_cena_sprzedazy_biezaca`.

Core nie tworzy helperów ani sensorów cenowych. Brak jednej ceny blokuje oba
zapisy. Błąd sekwencyjnego zapisu HA jest jawnie raportowany i ponawiany; nie
wolno podstawiać zera ani publikować wartości pochodzących z różnych slotów.

## 13. Minimalne testy regresyjne

Każda zmiana planera musi obejmować co najmniej:

- kompletny i częściowy import RCE, w tym dzień zmiany czasu;
- błąd planera po poprawnym imporcie bez utraty statusu RCE;
- restart po imporcie i odtworzenie planu;
- replan po zmianie SOC oraz prognoz PV/zużycia;
- brak zakupu w SELL i brak zwykłego zakupu dla domu;
- zakup rozłożony na wiele slotów przy limicie 5 kW;
- ładowanie PV ponad `soc_target` aż do fizycznego maksimum 100%, przy czym
  import z sieci kończy się na target; po nim obowiązuje kolejność CWU → EV →
  sprzedaż PV przy cenie dodatniej → ograniczenie produkcji;
- sprzedaż baterii bez naruszenia targetu i floor;
- fizyczny bilans każdego slotu;
- odrzucenie całego planu przy pojedynczym niewykonalnym slocie;
- zachowanie ostatniego poprawnego planu po błędzie replanu;
- zakończenie obliczeń przed granicą kolejnego slotu;
- wyzerowanie odziedziczonego `heat_pump_window` na początku przebiegu;
- HP wyłączone przy niepełnej prognozie i temperaturze równej progowi;
- HP mieści się w oknach aktywnego profilu, także w oknie 24 h lub przez północ; brak `SELL_BAT` w slotach aktywnego HP;
- publikację cen jednego slotu wyłącznie do dwóch kanonicznych helperów.


## 10. Granica recovery i diagnostyki runtime

Jeżeli bieżący SOC jest już niższy od wymaganego mostu albo sam most
przekracza fizyczną pojemność, recovery może tymczasowo utrzymać wyłącznie
techniczną rezerwę do pierwszego przyszłego, dozwolonego BUY. Slot BUY/SELL
nigdy nie jest źródłem recovery. Sprzedaż baterii zostaje wyłączona, a
niewykonalny nadmiar jest raportowany; nie wolno zamieniać go w zakup do 100%.
Pomiar początkowy pozostaje niezmieniony, a każda osiągalna wymagana wartość
SOC jest sprawdzana na jednej wspólnej trajektorii.

Raport diagnostyczny musi uwzględniać bieżący stan modułów planera i PPD oraz
ich zatrzaśnięte błędy. Starszy opublikowany plan nie oznacza zdrowego systemu,
gdy planer jest zdegradowany lub błąd planera/PPD pozostaje zatrzaśnięty.

## 14. Doprecyzowanie SOC i fizycznego BUY — 12.10.2026 (0.40.16)

- Każdy replan zaczyna się od aktualnego, rzeczywiście zmierzonego SOC baterii; nie wolno podstawiać końcowego SOC poprzedniego planu jako stanu startowego.
- Cel SOC wynika z przyszłego bilansu obciążeń, prognoz PV i wymaganej rezerwy do kolejnej realnej możliwości uzupełnienia energii (PV albo BUY). Średnia historyczna 7/14/28 dni dotyczy celu końca doby, a nie stałego celu w każdym slocie.
- Najpierw wyznacza się wymaganą trajektorię SOC i deficyty energii, następnie fizycznie możliwe ilości ładowania w konkretnych slotach BUY. Samo oznaczenie okna BUY nie oznacza jeszcze zakupionej energii.
- Ładowanie baterii ma limit 5 kW, czyli maksymalnie 1,25 kWh na slot 15-minutowy, łącznie dla PV i sieci. Dopuszczalna moc importu z sieci 12 kW nie zwiększa limitu ładowania baterii.
- Zakup z sieci w slocie BUY wykorzystuje maksymalny dostępny wolumen tylko do `soc_charge_target_pct` tego slotu; wyższy limit fizyczny nie podnosi targetu. PV może ładować baterię poza sufitem zakupu, do 100% SOC.
- Przed publikacją walidacja sprawdza planowane kWh importu, sumę ładowania PV + sieć, ciągłość trajektorii SOC i osiągnięcie wymaganego celu przed jego terminem.
- Nie wolno po cichu obniżać wymaganego SOC ani usuwać terminów jego osiągnięcia tylko po to, aby zaakceptować niewykonalny plan. Niewykonalność musi być jawnie zgłoszona i nie może skutkować publikacją wadliwego kandydata.
- Warunek kompletności RCE dotyczy doby importowanej (zwykle 96 slotów), ale horyzont planera i jego widok obejmują wszystkie dostępne, ciągłe sloty bieżącej i następnej doby; limit 96 rekordów w UI nie jest kontraktem planowania.
- Zmiana konfiguracji planera, poza samym numerem wersji dodatku, wymaga osobnej wyraźnej zgody operatora. Zmiany wyłącznie prezentacyjne panelu nie mogą modyfikować obliczeń, wykonawcy ani PPD.
- Testy regresyjne kodu nie są równoznaczne z odbiorem produkcyjnym: po aktualizacji trzeba osobno potwierdzić wersję przebiegu planera w zapisanych slotach, okna BUY, planowane kWh zakupu i osiągalność SOC.


### Dostępny wolumen BUY ograniczony targetem SOC — 0.40.43

Slot BUY wykorzystuje maksymalną fizycznie dostępną moc ładowania baterii,
ale nigdy ponad wyliczony dla tego slotu `soc_charge_target_pct`. Target może
zmieniać się slot po slocie; nie jest zastępowany stałym 40% ani podnoszony do
100%. Ograniczają go też pojemność baterii, limit ładowania 5 kW łącznie z PV
oraz limit importu obiektu 12 kW. Po osiągnięciu targetu zakup do baterii
wynosi zero. Sloty poza BUY nigdy nie ładują baterii z sieci.

W ciągłym oknie BUY najwyższy dynamiczny `soc_charge_target_pct` wymagany w
tym oknie jest limitem ładowania już od jego pierwszego slotu. Dzięki temu
planer może wykorzystać wcześniejsze sloty BUY; target nadal nie przekracza
wyliczonego celu końca okna. `soc_required_pct` pozostaje oddzielnym minimum
mostu energetycznego w każdym slocie.

Target wynikający z mostu SOC do kolejnego PV/BUY i wymagany SOC na końcu okna
BUY pozostają odrębnymi warunkami. Jeśli wymaganego SOC nie da się osiągnąć,
planer odrzuca kandydata i zachowuje ostatni zaakceptowany plan; nie obniża celu
po cichu. Kwantyzacja SOC dopuszcza najwyżej jeden kwant zaokrąglenia.

### Zakup tylko na ładowanie

Przepływ `grid_charge_kwh` służy wyłącznie zwiększeniu SOC baterii w BUY.
Możliwy do uniknięcia `grid_load_kwh` powyżej progu technicznego jest
zabroniony poza BUY oraz w BUY bez rzeczywistego ładowania. Jeśli bateria jest
ładowana z sieci, ten slot może osobno pokryć `grid_load_kwh` domu, z zachowaniem
limitu importu obiektu. Taki load nie zwiększa `grid_charge_kwh` ani
`planned_buy_kwh`. Nieunikniony residual
odbiorów jest dozwolony wyłącznie przy limicie mocy rozładowania albo rezerwie
SOC; pozostaje fizycznym importem domu i nigdy nie staje się BUY ani ładowaniem
baterii. Poza tymi fizycznymi granicami planer zgłasza niewykonalność zamiast
ukrywać niedobór.

## Prognoza składników zużycia — 0.40.46

Jedna wersjonowana partia `COMPONENT_LOAD_V1` w tabeli
`ems_gpt_core_consumption_forecasts` zasila analitykę i wejścia planera.
`forecast_load_kwh` = dom + CWU pompy ciepła;
`forecast_heat_pump_load_kwh` = osobno zaplanowane CO. CWU nie jest doliczane
ponownie do CO. Oba składniki są następnie wejściem dotychczasowego obliczenia
targetu do PV/BUY; reguły BUY, sufitu targetu i ekonomiki nie zmieniają się.

Uczenie zużycia domu korzysta z zamkniętych slotów Core, minimalnej liczby
próbek, pokrycia oraz kompletnych źródeł. Brak kanału, nieznany stan PV_CWU
lub niespójny bilans wykluczają próbkę domu. Przy co najmniej 3 kompletnych
próbkach kwadransa używana jest ich średnia. Gdy estymator ma niską liczbę
próbek, zachowuje się wcześniejszą prognozę tego samego slotu, a następnie
prognozę z ostatniej opublikowanej migawki planu. Jeśli ich brak, 1–2
kompletne próbki lokalne mogą zasilić prognozę oznaczoną
`LOW_SAMPLE_EXACT_QUARTER`; przy ich braku używa się maksymalnie odległego
o 30 minut sąsiedniego kwadransa z kompletnymi próbkami, oznaczonego
`LOW_SAMPLE_NEAREST_QUARTER`. Prognoza o niskiej liczbie próbek przyjmuje
maksimum zaobserwowanego zużycia domu z wybranych próbek, nie zero ani ich
średnią. Źródło i liczba użytych próbek są zapisane w metadanych prognozy.
Brak jakiejkolwiek kompletnej próbki lokalnej lub sąsiedniej, brak profilu CWU
albo niepewne kanały nadal pozostawiają wartość `NULL` i blokują przebieg —
fallback nie fabrykuje danych.
Batch jest ponownie używany w obrębie slotu tylko wtedy, gdy model odpowiada
bieżącej wersji; po aktualizacji modelu poprzednia blokada otrzymuje jedną
ponowną próbę, bez ciasnej pętli przy nierozwiązanym braku danych.
Pełne próbki zachowują średni wpływ rzeczywistych zdarzeń zużycia; przy
niskiej liczbie próbek używane jest maksimum, aby pojedyncza obserwacja nie
zaniżała prognozy. Nie dodaje się arbitralnego bufora AGD.

Cykle CWU wymagają poprawnych slotów spoczynku przed i po cyklu. Luki nie są
uznawane za zakończenie cyklu. Średni profil zachowuje energię całego cyklu,
także przy różnej długości. Cykle zaczynają się od 06:00 do 21:00, co 2–3 h
zgodnie z medianą zmierzonych odstępów; przy braku odstępów używa się roboczego
założenia 2,5 h. Replan kontynuuje zaobserwowaną fazę i liczy tylko pozostałe
sloty cyklu. CWU pozostaje uwzględnione podczas pracy CO.

Model `COMPONENT_LOAD_V3` korzysta również z kompletnych próbek SQL z dni
8–30, w tym z maksimum najbliższych próbek domu przy małej liczbie obserwacji
w granicy 30 minut. Gdy każdy z dwóch zakresów historii dostarcza po jednym
pełnym cyklu CWU, profil uśrednia oba cykle. Jeśli dostępny jest tylko jeden
pełny cykl, jego profil może uzupełnić brakującą prognozę i otrzymuje oznaczenie
`LOW_SAMPLE_SINGLE_COMPLETE_CYCLE`. Wtedy pierwszeństwo ma zachowana prognoza
tego samego slotu. Nowa prognoza łącznego zużycia wymaga wiarygodnych próbek
domu i co najmniej jednego kompletnego cyklu CWU.

Gdy w granicy 30 minut brakuje kompletnych próbek domu, model
`COMPONENT_LOAD_V4` szuka najbliższego kwadransa w granicy 120 minut
w obu zakresach historii. Z równorzędnych pomiarów bierze maksimum, a CWU
wylicza dla docelowego slotu. Zapisuje źródło
`LOW_SAMPLE_WIDE_NEAREST_QUARTER`, odległość w minutach i liczbę próbek.
Zachowana prognoza tego samego slotu ma pierwszeństwo przed tym oszacowaniem.

Model `COMPONENT_LOAD_V5` kwalifikuje próbki HP_DHW na podstawie liczby
odczytów mocy CWU pompy ciepła. Prognoza HP_DHW jest zapisywana również
wtedy, gdy brakuje prognozy domu. PV_CWU i PV_EV wpływają na kwalifikowanie
pomiarów do prognozy domu. Ich telemetria nie jest wymagana do uczenia HP_DHW.

Profil CO opisuje kolejne aktywne sloty, z maksymalnie 3 h przerwy bez ponownego
naliczania rozruchu. Uczenie sesji CO również łączy takie przerwy. Przy braku
2 kompletnych sesji zachowuje się wcześniejszą dodatnią prognozę CO; jeżeli
jej brak, pozostaje historyczna moc CO z dotychczasowego planera. Aktualny wiek
profilu uwzględnia zmierzoną energię CO, bez odczytu decyzji/override'ów PPD.

Dla skonfigurowanego trybu grzewczego CO 24 h z oknem 00:00–24:00 model
`COMPONENT_LOAD_V12` zamiast sesji wyznacza osobny kontekst
`CONTINUOUS_CO_6H_24H_V1`. Używa zamkniętych, zaobserwowanych kwadransów
opublikowanego okna CO (jawne zera włącznie), których pomiar zapisano nie
wcześniej niż na końcu kwadransa i nie później niż w chwili wystawienia.
Wymaga co najmniej 22/24 próbek z 6 h, 87/96 z 24 h oraz ostatniego
pomiaru najwyżej 30 min wcześniej; nie uzupełnia luk i nie przyjmuje
całkowitego braku ciepła jako podstawy do zerowej prognozy. Energia slotu
wynosi `mean24 + (mean6 - mean24) * max(0, 1 - lead_hours/12)`.
Kontekst jest częścią bieżącego batcha, nie resetuje się o północy. Gdy horyzont planowania zaczyna się w następnym kwadransie, nadal obowiązuje chwila wystawienia bieżącego batcha i wyprzedzenie liczone od tej chwili. Wszystkie wybrane sloty muszą mieć tę samą wersję, batch_id i generated_at. Zła,
nieaktualna lub niepełna partia pozostawia dotychczasową estymację (średnia
aktywnych slotów 2 h dla bieżącego dnia albo 7/14/28 dni lub konfiguracja).
Model stosuje się wyłącznie do już wybranych okien CO; nie zmienia decyzji
harmonogramu, trybu pompy, PPD, CWU, chłodzenia ani obciążenia bazowego.

Cyrkulacja obniża temperaturę zasobnika, powodując kolejne cykle HP_CWU.
Jej wpływ jest zawarty w energii pełnych zmierzonych cykli i ich częstotliwości.
Nie dodaje się osobnego narzutu energii za straty cyrkulacji. Pobór elektryczny
samej pompy pozostaje w domu. Nie jest wymagany osobny licznik cyrkulacji.
Bieżąca telemetria nie zawiera licznika grzałki PV_CWU: slot z jej włączeniem
jest wykluczany z uczenia, ponieważ kanał DHW pompy nie mierzy grzałki.
EV jest odejmowane według oddzielnego pomiaru.

PV_CWU i PV_EV są odbiornikami realizowanymi wyłącznie z nadwyżki PV:
nie są częścią prognozy zapotrzebowania, celu SOC ani zakupów. Odczyt ich
pomiarów służy wyłącznie usunięciu ich wpływu z historycznego total load.
Nie należy utożsamiać PV_CWU z autonomicznym CWU pompy ciepła.

## Pełny wolumen wybranego BUY — 0.40.47

Dla każdej wybranej dodatniej energii zakupu przejście SOC musi osiągnąć
maksimum dostępne z jego stanu początkowego: min(pozostałe miejsce do
wyliczonego targetu, moc ładowania baterii w slocie, limit importu obiektu
po zasileniu domu, fizyczna pojemność). Wspólna moc ładowania obejmuje PV
oraz sieć; PV nadal może ładować ponad target do fizycznego maksimum.
Kwantyzacja SOC może zmniejszyć wolumen o mniej niż jeden kwant.

Przyszłe zużycie domu w tym samym oknie nie dopuszcza częściowego zakupu
przy istniejącym większym zapasie do targetu. Śladowy zakup nie może służyć
wyłącznie zalegalizowaniu importu na dom. Optymalizator zachowuje alternatywę
braku zakupu i rozładowania na load. Po osiągnięciu targetu import do baterii
ustaje; kolejne rzeczywiste ubytki mogą być uzupełniane tylko do targetu.

Reprodukcja błędu: 13 slotów BUY, bateria 15 kWh, SOC start 18,3%, target
40%, moc 5 kW, sprawność 98%, load 0,1 kWh/slot. Przed poprawką pierwsze
sloty kupowały po 0,030612 kWh. Po poprawce pierwsze trzy kupują kolejno
1,239796; 1,239796; 0,841837 kWh, osiągając 40%. Testy chronią też mały
poprawny zakup przy 39,8% → 40%, limit importu po load i zachowanie targetu
po jego wczesnym osiągnięciu. Zasady wyliczania samego targetu nie zmieniają się.

## 0.40.48 — zgłoszenie nieosiągniętego celu BUY

Pełny wolumen dodatniego zakupu i niezmieniony dynamiczny sufit BUY mogą
nie pozwolić osiągnąć dokładnie żądanego SOC na końcu okna w dyskretnej
symulacji. Target ładowania nie jest wówczas automatycznie obniżany.

Opcjonalna ścieżka `allow_buy_target_shortfall` działa wyłącznie dla wariantu
bez sprzedaży baterii i z jawną, spełnioną tablicą obowiązkowego SOC required.
Na końcu niedoszacowanego okna wybiera najwyższy osiągalny stan, zapisując
żądany target, rzeczywisty wynik, minimum i różnicę. Wszystkie dalsze sloty
muszą nadal spełnić swoje minima i wymagania końca doby. Jeśli to niemożliwe,
plan jest odrzucany. Samo zaznaczenie opcji nie znosi żadnego minimum.

Stwierdzony niedobór w przebiegu wstępnym wyłącza sprzedaż baterii w dalszych
przebiegach. Audyt `buy_charge_target_shortfall_safe_plan` zapisuje powód;
`buy_soc_target_shortfall` pokazuje ostateczny wynik. Funkcja
`validated_buy_deadline_targets` dopuszcza walidację osiągniętego wyniku tylko
po sprawdzeniu braku sprzedaży, spełnienia minimum oraz zgodności raportu
z rzeczywistymi przepływami. Sufit `soc_charge_target_pct` i wartości targetów
wykonawczych pozostają niezmienione.

Jest to jawna zmiana zasad publikacji niepełnego celu BUY: wcześniejsze
odrzucenie całego planu pozostaje dla niedoboru obowiązkowego SOC, lecz nie
dla samego nieosiągnięcia wyższego celu ładowania przy spełnionych minimach.
Publikację tej zmiany zatwierdził użytkownik 16.10.2026.

## Pre-Sell Capacity

Open adjacent BUY slots before SELL according to forecast consumption, PV and
heating demand. The night BUY bridge reserves energy for HP_HEAT_DHW before
the first later daytime BUY. If the HP-specific reserve cannot be met, report
the shortfall and continue publishing the best feasible plan; the HP requirement
must not abort the planner. Existing mandatory SOC safety validation remains
in force, and imports outside BUY remain forbidden.


## Niezakończone okna BUY

Rozszerzanie okien BUY działa wyłącznie od bieżącego slotu i pomija sloty z `actual_recorded_at`. Sloty historyczne nie mogą otrzymać nowego uprawnienia ani blokować publikacji przez konflikt zapisu.


Cutoff przekazany przez HA może zawierać strefę `Europe/Warsaw`; przed porównaniem z naiwnymi lokalnymi datami slotów należy usunąć wyłącznie metadane strefy, zachowując lokalny czas.


Przed otwarciem sąsiedniego slotu BUY należy wykluczyć sloty, które już mają `buy_window=true`; mogą one stanowić istniejącą nieciągłą część okna, ale nie są nowymi uprawnieniami.


## Fallback historii prognozy zużycia

Prognoza wykorzystuje najpierw kompletne, zakwalifikowane próbki z ostatnich 7 dni. Jeśli brakuje danych do obciążenia domu lub pełnego profilu CWU, może skorzystać z kompletnych próbek SQL z dni 8–30. Źródło historyczne jest jawnie oznaczane; niekompletne dane nigdy nie są zastępowane zerem. Zapisane zużycie HP_DHW w zamkniętym slocie kwalifikuje się na podstawie `actual_dhw_consumed_kwh` oraz jakości slotu (`actual_mode`, `execution_reason`, `sample_count`, `coverage_pct`). Prognoza HP_DHW nie wymaga, aby surowe rekordy z `ems_gpt_telemetry_snapshots` nadal były dostępne. Pełne cykle nadal korzystają z surowej telemetrii do potwierdzenia przerw spoczynkowych; gdy jej brak, model używa dodatnich, wiarygodnych energii HP_DHW zapisanych w slotach i konserwatywnej obwiedni maksymalnego poboru dla danego kwadransa. Kwadranse bez pomiaru uzupełniają starsze wiarygodne pomiary. PV_CWU i PV_EV nie są składnikami prognozy domu ani HP_DHW. Brak telemetrii EV lub stanu PV_CWU nie dyskwalifikuje kompletnego pomiaru domu i pompy; gdy zużycia nie można bezpiecznie przypisać do składnika elastycznego, pozostaje ono konserwatywnie w prognozie bazowej. Fallback HP_DHW korzysta wyłącznie z licznika pompy i pozostaje niezależny od PV_CWU. Brak wiarygodnych danych HP_DHW lub domu pozostawia lukę jawną i wymaga zachowania zaakceptowanej prognozy tego samego slotu; model nie fabrykuje zerowej prognozy.


## Ciągłość prognozy przy niedoborze SOC

Spadek lub prognozowany spadek SOC poniżej `battery_min_soc_pct` nie może skracać horyzontu ani obniżać wymaganego minimum. Jeśli istniejące okna BUY nie zapewniają osiągalnej ścieżki, przygotowanie planu ma rozszerzyć BUY o najtańsze dostępne sloty NEUTRAL przed niedoborem, niezależnie od pory dnia. Jeśli SOC jest już poniżej minimum, odzyskiwanie zaczyna się od najbliższego dostępnego slotu. Slotów SELL, zamkniętych i bez ceny nie wolno zmieniać. Jeżeli brak kwalifikującego się neutralnego slotu, planer zachowuje pełną prognozę i raportuje brak dostępnego rozwiązania.


## Ograniczanie rozszerzenia BUY

Rozszerzanie neutralnych okien BUY kończy się po osiągnięciu wykonalnej ścieżki, która nie schodzi poniżej skonfigurowanego minimum SOC. Nie wolno rozszerzać BUY tylko dlatego, że początkowy SOC nie pokrywa samodzielnie zapotrzebowania całego horyzontu — dostępna energia z późniejszych okien BUY jest częścią tej ścieżki. W kolejnym przebiegu należy cofnąć nadmiarowe sloty NEUTRAL→BUY dodane przez poprzednie odzyskiwanie, jeśli od chwili ich promocji nie odświeżono dla nich RCE.


## Audyt rozszerzeń okien BUY

Każde przygotowanie uprawnień BUY zapisuje zdarzenie `buy_window_capacity_prepared`
z polem źródła: `NIGHT_HP_RESERVE`, `PRE_SELL_CAPACITY` albo
`SOC_RESERVE_RECOVERY`. To samo podsumowanie trafia do logu dodatku, aby
wskazywało, która ścieżka zmieniła slot na BUY. Historyczne zdarzenia
`night_buy_capacity` pozostają obsługiwane przy odczycie poprzednich promocji SOC.


## Niezależność komfortu i ślad diagnostyczny (0.40.76)

Błąd obliczeń energii lub PPD nie wyłącza HP_HEAT_DHW ani bazowego HP_DHW.
Harmonogram komfortu ma osobny commit przed walidacją cen, prognoz i SOC.
Wykonawca po błędzie energii korzysta z niego, zachowując manual override.
HP ma pierwszeństwo nad SELL. Niedobór godzin ogrzewania i brak niezależnego
harmonogramu są jawnymi alarmami. Przy braku harmonogramu wykonawca
zachowuje stan pompy zamiast wymuszać OFF.
Wyniki etapów, kompletność, kontrakty i próby optymalizacji zapisuje się
poza transakcją energii; rollback nie usuwa dowodów odrzuconego przebiegu.
