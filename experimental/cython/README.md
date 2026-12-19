# EMS-GPT Core — eksperymentalny optymalizator Cython

**Nie jest to wydanie produkcyjne.** Gałąź testowa bazuje na przetestowanym Pythonie
z PR #268, commit GitHub `d6916662c80bcfce47b619efdbc56df22b4d51c2` (solver blob
`eeb266989918965cce2f37313216f7a82d557b37`). Kandydat zawiera wieloetapowy
Dockerfile i automatyczny wybór zgodnego modułu Cython z awaryjnym Pythonem.
Nie zmienia schematu MariaDB ani wersji dodatku. Instalacja produkcyjna i
gałąź main nie są modyfikowane. Szczegóły: ARM64.md.

Generator `ems_gpt_core/build/planner_cython.py` (wywoływany przez `build.py`) wyprowadza kod .pyx bezpośrednio z funkcji
`optimize_energy_horizon` oraz kontroli fizycznie nieuniknionego importu.
Typuje liczby w krytycznej pętli, zachowuje kolejność stanów i tolerancje
porównań, kompiluje bez fast-math i FMA, a pozostałą część algorytmu pozostawia
zgodną z implementacją Python. Wygenerowany moduł ma zgodną sygnaturę.
Nie zmienia rozdzielczości SOC (0,1 pp w benchmarku), polityk ani ograniczeń.

## Odtworzenie eksperymentu

1. Użyj gałęzi testowej `experiment/cython-arm64-20261219`. Zawiera ona także
   plik `benchmarks/planner_performance.py`, definiujący 108 scenariuszy z PR #268.
2. Zainstaluj Cython 3.1.6 i setuptools w odizolowanym środowisku Python;
   potrzebny jest kompilator C i nagłówki zgodne z używaną wersją CPython.
3. Z katalogu głównego repozytorium uruchom:

```bash
python -m pip install 'Cython==3.1.6' setuptools
CC=gcc LDSHARED='gcc -shared' python experimental/cython/build.py
python experimental/cython/equivalence.py
python experimental/cython/regression.py
python experimental/cython/benchmark.py --workers 1 --output results.json
```

Benchmark może korzystać z większej liczby procesów, ale CPU i wall-clock
powinny być analizowane osobno. `regression.py` podmienia funkcję wyłącznie
w testowanym procesie; `benchmark.py` jawnie przekazuje solver do polityki
BUY/SELL/GRID_FEED. Nie należy kopiować binarnego modułu x86_64 do Raspberry Pi.

## Zakres pomiarów

- 108 scenariuszy, horyzont 24/48 h, trzy sezony, trzy poziomy cen SELL, trzy
  profile PV i dwa początkowe poziomy SOC.
- Bateria 15 kWh / 5 kW, rezerwa 15%, końcowy SOC min. 40%, marża zakupu
  0,59 PLN/kWh, ogrzewanie zimą przez 24 h.
- Porównanie całych wyników polityki i sekwencji etapów; nie tylko funkcji celu.
  Audyt sprawdza uprawnienia BUY/SELL, GRID_FEED, moce, obsługę odbiorów i SOC.
- Pomiar par na tej samej maszynie, kolejność Python/Cython naprzemienna
  zależnie od początkowego SOC; jeden przebieg każdej wersji na scenariusz.
- CPU procesu obejmuje politykę oraz solver, nie pełen scheduler i MariaDB.
  Test lokalny x86_64, CPython 3.12.16; Raspberry Pi 5/ARM64 i produkcyjny
  Alpine/CPython 3.13 wymagają osobnej kompilacji, regresji i pomiarów.

Kandydat ARM64 zawiera warunkowy import, fallback i wieloetapowe budowanie
obrazu. Dopiero po pomiarze ARM64 i akceptacji można rozważyć wydanie produkcyjne
oraz pomiar na Raspberry Pi 5. Bez scalania i publikacji.
