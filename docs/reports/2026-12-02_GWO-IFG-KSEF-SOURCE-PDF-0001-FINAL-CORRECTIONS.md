# GWO-IFG-KSEF-SOURCE-PDF-0001 — końcowe poprawki przed etapowym wdrożeniem

Data: 2026-12-02  
Kod: `d5e4b7a736ef0560f48df32f6d34a75417327ead`  
Gałąź PR: `gwo/ifg-ksef-source-pdf-0001` (ten raport jest następnym commitem na tej gałęzi)  
PR: https://github.com/lukaszwyszom-creator/ifg/pull/9  
Produkcja: niewdrażana, DS723+ zostaje na `7ecfa95d941956171c89cc0c607c26b3bd771245`

## Co zmieniono

Generator CIRFMF 1.1.48 został. Nie przebudowano archiwum, sprzedaży ani importu księgowego.

Tryb `source` nie oddaje już skróconego PDF. Brak XML, także po nieudanym zapisie archiwum przy synchronizacji, daje HTTP 409 `missing_xml`. Przycisk listy mówi „Otwórz PDF zakupu” i przy 409 pokazuje, że nie ma zarchiwizowanego XML.

Flaga domyślna zostaje `legacy`. To jest etap samego archiwum i rollback: dotychczasowy PDF zakupów, bez kasowania tabel archiwum.

Pokrycie liczy każdą fakturę zakupową osobno: `ready` wymaga powiązania, zgodnego numeru i NIP, skrótu bajtów oraz XML, który da się odczytać. Osobno są `missing`, `unlinked`, `ambiguous`, `invalid`, `orphan` i `excluded_identity`. `archived_rows` nie jest zgodą na przełączenie flagi.

Kod QR jest wymagany. Brak URL albo brak obrazu i etykiety w tekście końcowego PDF zatrzymuje wizualizację. Suplement dopisuje tylko wyraźne teksty ze ścieżką i numerem wystąpienia. Krótkie liczby i daty nie są dowodem pokrycia.

## Dowody

- `tests/unit/test_ksef_source_pdf.py`: 22 zielone, w tym FA(1)/FA(2)/FA(3), 409 przy braku XML, flaga legacy i klasyfikacja archiwum.
- `tests/unit/test_pdf_service.py` i `tests/unit/test_ksef_purchase_sync_resume.py`: 58 zielonych.
- Test UI listy: 3 zielone.
- Obraz `docker/Dockerfile` zbudowany lokalnie. W kontenerze Node v22.23.5 złożył syntetyczną FA(3): 2 strony, PDF 39395 B, `%PDF-`, obraz QR. Obraz nie został wysłany do rejestru i został usunięty po próbie.
- Postgres z poprzedniej próby: upgrade do `r8s9t0u1v2w3` i cofnięcie do `p6q7r8s9t0u1` zostawia `invoices`. Tej próby nie powtarzano na DS723+.

Porównania prawdziwych faktur z portalem nie było. W produkcji jest 194 zakupów i 0 zarchiwizowanych XML. Takie porównanie jest warunkiem włączenia `source`, a treść faktur nie wchodzi do repozytorium.

## Plan migracji i backfillu

1. Po kolejnym review: backup bazy DS723+. Kod wdrażać z `IFG_KSEF_SOURCE_VISUALIZATION=legacy`.
2. Migracja do `r8s9t0u1v2w3` (`ksef_source_documents`, potem `ksef_source_fetch_attempts`). Cofnięcie tych dwóch rewizji usuwa tylko tabele archiwum.
3. Raport bez pobierania: `python -m app.services.ksef_source_backfill`. `activation_ready` jest wtedy fałszywe.
4. Backfill partiami: `python -m app.services.ksef_source_backfill --apply --limit 20`. Bez importu księgowego. HTTP 429 zatrzymuje partię. Inny hash nie nadpisuje pierwszych bajtów.
5. Uzgodnienie: `missing`, `unlinked`, `ambiguous`, `invalid` i `orphan` mają być zerowe dla kontekstu NIP. Potem `python -m app.services.ksef_source_backfill --render --limit 194`. `activation_ready` jest prawdziwe tylko wtedy, gdy każda uprawniona faktura ma gotowe archiwum i ta sesja złożyła jej PDF.
6. Przed flagą `source`: lokalnie porównać kilka prawdziwych, uprawnionych wizualizacji z portalem. Bez wrzucania ich treści do repozytorium.
7. Osobny krok: ustawić flagę na `source`. Rollback to powrót flagi na `legacy`, bez usuwania archiwum.

Nie włączać wizualizacji na podstawie samego `archived_rows == 194`.

## FINAL-CORRECTIONS-2

Kod: `e49894f3aa186819cb8238bf3371185fc54d1105`

Komentarze i processing instructions nie przerywają `schema_version()` ani przejścia po drzewie. Bajty XML zostają takie, jakie przyszły z KSeF. Tekst komentarza nie jest polem faktury.

Kod QR jest odczytywany z wyrenderowanej strony (PDFium + zxing). Sam znacznik `/Image` w ProcSet nie wystarcza. Obcy obraz z prawidłową etykietą URL jest odrzucany. Krótkie liczby i daty nadal nie są dowodem pokrycia każdego elementu. Porównania z portalem nie było.

Kontener z `docker/Dockerfile`: Node v22.23.5, syntetyczna FA(3) z komentarzem i processing instruction, 2 strony, PDF 39341 B, jeden odczytany QR zgodny z adresem policzonym z tych bajtów. Obraz lokalny został usunięty i nie poszedł do rejestru.

Aktywacja `source` zostaje zablokowana do osobnego review, backupu, migracji, backfillu, `--render` i porównania kilku prawdziwych faktur z portalem.
