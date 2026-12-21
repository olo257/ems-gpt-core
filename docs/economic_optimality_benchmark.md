# Benchmark ekonomiczny 0.41.3
Przypięta baza: f020591c6456ee0a622d0f683ef20385f7b7f3ee.
576 przypadków (432 zimowe, 108 legacy, 36 stress). Porównanie przy identycznym końcowym SOC.
MILP jest relaksacją: brak pełnej reguły wolumenu BUY, priorytetu PV oraz dynamicznej wyceny GRID_FEED/FIFO. Różnica do dolnej granicy jest górnym ograniczeniem potencjalnej poprawy, nie potwierdzoną oszczędnością. Wariant relaxed dodatkowo dopuszcza neutralne BUY i bezpośrednie zasilanie.
Brak zmian kodu produkcyjnego. Wyniki w artefaktach GitHub Actions.
