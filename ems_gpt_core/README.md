# EMS-GPT Core

Wersja wydania: **0.41.1**.

Dokumenty obowiązujące:

- [`DOCS.md`](DOCS.md) — architektura, integracje, encje i procedura wydania;
- [`PLANNER_CONTRACT.md`](PLANNER_CONTRACT.md) — kanoniczny kontrakt planera;
- [`ENTITY_CATALOG.md`](ENTITY_CATALOG.md) — helpery i wszystkie encje HA używane przez kod;
- [`CHANGELOG.md`](CHANGELOG.md) — chronologiczna historia zmian;

Materiały dawnych wydań zostały przeniesione do [`docs/archive/`](docs/archive/)
i nie są bieżącą specyfikacją.

Planer domyślnie wybiera zweryfikowany silnik Cython ARM64; w konfiguracji
dodatku `planner_optimizer_backend: python` i restart pozwalają wymusić
referencyjny Python. Szczegóły: [DOCS.md](DOCS.md#silnik-planera-od-0410).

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


