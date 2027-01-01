# EMS-GPT Core

Wersja kodu: **0.41.18**.

Dokumenty obowiązujące:

- [`DOCS.md`](DOCS.md) — architektura, integracje, encje i procedura wydania;
- [`PLANNER_CONTRACT.md`](PLANNER_CONTRACT.md) — kanoniczny kontrakt planera;
- [`ENTITY_CATALOG.md`](ENTITY_CATALOG.md) — helpery i wszystkie encje HA używane przez kod;
- [`CHANGELOG.md`](CHANGELOG.md) — chronologiczna historia zmian;

Materiały dawnych wydań zostały przeniesione do [`docs/archive/`](docs/archive/)
i nie są bieżącą specyfikacją.

Planer domyślnie wybiera zweryfikowany silnik Cython V2 ARM64. V1 i Python
pozostają dostępne do awaryjnego powrotu. Szczegóły: [DOCS.md](DOCS.md#silnik-planera-od-0410)
i [procedura migracji](../experimental/cython_v2/MIGRATION.md).

Najważniejsze reguły wykonawcze:

- energia PV pokrywa najpierw load domu z HP i ładuje baterię do 100%;
  `soc_target` ogranicza tylko import z sieci, nie ładowanie z PV; po target
  obowiązuje kolejność CWU → EV → sprzedaż PV przy cenie dodatniej → curtailment;
- `PV_CWU` i `PV_EV` są poza load i poza targetem SOC; w trybie `AUTO`
  wymagają świeżej telemetrii, osiągniętego targetu i rzeczywistej nadwyżki PV;
- aktywny profil sezonowy HP określa okna ogrzewania lub chłodzenia;
- `GRID_FEED` zasila odbiory bez rozładowania baterii, gdy cena sieci
  jest niższa od kosztu energii dostępnej z baterii po stratach;
  po odrzuceniu grupy planer może zweryfikować do czterech podzbiorów,
  zachowując koszt i końcowy SOC planu bazowego;
- sprzedaż baterii wymaga dodatniej ceny sprzedaży oraz dodatniego wyniku
  ekonomicznego pełnego wariantu planu;
- PPD publikuje osobno `SELL_BAT` i `SELL_PV`; niedodatnia cena eksportu
  ustawia `NO_SELL_PV` bez blokowania CWU/EV;
- brak danych wykonawczych działa fail-safe i wyłącza odbiory elastyczne.



### Lokalne mapowanie telemetrii (0.41.8)

Przed aktualizacją przygotuj plik `/media/ems-gpt-core/entity-map.json`
w lokalnym katalogu media HA. Wymaga on schematu `schema_version: 1`,
mapy `entities` (klucze z `entity_mapping_service.ENTITY_KEYS`) oraz
`pv_forecast_entities` zawierającej po dwie encje dla `today` i
`tomorrow`. Temperatura ogrodowa nadal korzysta z istniejącej opcji
`garden_temperature_entity`. Nie udostępniaj rzeczywistych mapowań
w publicznym repozytorium. Brak lub błąd pliku zatrzymuje uruchomienie
przed inicjalizacją klientów bazy i sterowania.
