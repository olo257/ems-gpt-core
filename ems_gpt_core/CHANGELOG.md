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
