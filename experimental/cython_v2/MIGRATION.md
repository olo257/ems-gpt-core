# Cython V2 — migracja 0.41.3

## Zakres

Migracja backendu optymalizatora z 0.41.2. Nie przenosimy całego EMS-GPT do C:
polityka BUY/SELL, PPD, HA, MariaDB, executor, diagnostyka i interfejs API
pozostają bez zmiany reguł. Cython V2 wykonuje natywnie gorącą pętlę solvera
w typowanych tablicach, zapisuje poprzedniki jako 16-bitowe indeksy; korzysta
z referencyjnej normalizacji, ograniczania siatki, rekonstrukcji i wyjątków.
Kompilacja bez fast-math/FMA, z kontrolą granic buforów i zgodnością binarną
adaptera i kernela. Generator odmawia kompilacji, jeśli zmieniono zatwierdzone
źródła solvera: nowa wersja algorytmu wymaga aktualizacji i powtórzenia testów.

## Wybór silnika

| Opcja dodatku | Kolejność wyboru |
|---|---|
| auto (domyślna) | cython_v2 → cython_v1 → python |
| cython_v2 | cython_v2 → cython_v1 → python |
| cython_v1 | cython_v1 → python |
| python | python, bez importu Cythona |

Obecna opcja auto pozostaje poprawna bez ręcznej edycji konfiguracji.
Przy starcie odczytaj nazwę i powód wyboru w WebUI oraz w logu. Fallback
przy błędzie importu, ABI, fingerprintu, sygnatury lub wyniku testu.
Nie ma automatycznego ponowienia uruchomionego planowania po wyjątku lub
upływie deadline. Awaria procesu natywnego nie jest przechwytywana.
W razie problemu z V2 po wdrożeniu można w konfiguracji dodatku wybrać
cython_v1 i zrestartować dodatek (ewentualnie python). W 0.41.2 nazwą
aktywnego V1 była cython, obecnie cython_v1; WebUI rozpoznaje obie nazwy.

## Warunki dopuszczenia

- Test realnego obrazu ARM64/Alpine/Python 3.13 (bez uruchamiania dodatku).
- Regresja referencyjna i z wstrzykniętym V2; weryfikacja fallbacku także
  w rzeczywistym obrazie bez V2 i osobnym obrazie bez Cythona.
- Dokładna zgodność wyników i checkpointów dla 108 scenariuszy z magazynem
  15 kWh / 5 kW; zachowanie ograniczeń SOC, kosztów i przepływów.
- 400 porównań brzegowych z Pythonem dla każdego Cythona, w tym identyczne
  odrzucenia; kontrola propagacji deadline.
- 1000 powtórzeń i RSS, test WebUI. Zbiorcze pomiary procesu w CI, nie
  kontenera ani całościowego czasu cyklu na Raspberry Pi.

Wcześniejszy eksperyment: [ARM64, trzy warianty](https://github.com/olo257/ems-gpt-core/actions/runs/50570092592).
Dane z eksperymentu nie zastępują ponownej walidacji obrazu produkcyjnego.

## Wyniki walidacji obrazu wydania (20.12.2026)

[Wszystkie sześć zadań CI ARM64](https://github.com/olo257/ems-gpt-core/actions/runs/50571045082)
zakończyło się sukcesem. Commit kodu: `254d1fdd6ac20c6392e1b5acd4d0652368c38a3d`.

| Metryka (108 scenariuszy) | V1 | V2 |
|---|---:|---:|
| Łączny CPU [s] | 45,27 | 6,76 |
| Łączny wall time [s] | 45,27 | 6,76 |
| Maksymalny RSS procesu [MiB] | 111,28 | 24,48 |
| Identyczne wyniki i checkpointy | 108/108 | 108/108 |

Regresja: 554 testy referencyjne, 554 z V2, 554 w obrazie bez Cythona
(2 pominięte native-only); 800 porównań brzegowych z referencją, anulowanie
i fallback. Po 1000 krótkich przebiegach V2 RSS wzrósł łącznie o 8 KiB
(i pozostawał stabilny od 100. powtórzenia); V1 o 1508 KiB (stabilny po
pierwszym przebiegu). Test nie jest 48-godzinnym testem całej aplikacji.

## Po akceptacji i wydaniu (nie wykonywać na etapie testów)

1. Zachować kopię zapasową i bazę aktualnych odczytów 0.41.2.
2. Zainstalować zatwierdzone wydanie dodatku; auto wybierze V2, o ile zgodny.
3. Potwierdzić aktywny silnik, brak fallbacków, OOM, restartów i błędów PPD.
4. Porównać RAM kontenera (Supervisor) osobno z RSS procesu (WebUI),
   czas całego planowania i jego zgodność z poprzednimi cyklami przez 48 h.
5. Przy regresji użyć cython_v1 lub python i dopiero po diagnozie wrócić do V2.

Nie oznacza to, że V2 usuwa potencjalny wyciek RAM poza solverem. Nie należy
porównywać maksymalnego RSS benchmarku do bieżącego RAM kontenera 1:1.
