# Rollback GWO-IFG-INVOICE-PRICE-MODE-DATA-REPAIR-0001B

Źródło: `before_snapshot.json` (pełny snapshot BEFORE).

## Procedura

1. STOP — nie wysyłać FV do KSeF.
2. W kontenerze `api` (produkcja), w transakcji:
   - dla każdej pozycji z backupu przywrócić:
     `price_mode`, `unit_price_gross`, `unit_price_net`, `net_amount`, `vat_amount`, `gross_amount`, `quantity`, `vat_rate`
   - dla każdej faktury przywrócić `totals_json`
3. Nie ruszać `payment_allocations`.
4. Zweryfikować FV/17 BEFORE = 2285.80 / 114.29 / 2400.09 oraz `price_mode IS NULL`.
5. COMMIT tylko po weryfikacji SELECT.

Skrypt pomocniczy: `rollback_from_before_snapshot.py` (do uruchomienia wyłącznie na polecenie).
