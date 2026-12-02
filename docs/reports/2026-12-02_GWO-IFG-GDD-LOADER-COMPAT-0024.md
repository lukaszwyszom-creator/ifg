# GWO-IFG-GDD-LOADER-COMPAT-0024

Data: 2026-12-02

## STATUS

PASS

## VERDICT

LOADER_BACKWARD_COMPATIBLE

## Zakres

Loader GDD akceptuje typy już zapisane w `docs/guardian/deferred_decisions.json`. Stare wpisy nie były przepisywane. GDD-0024 dopisuje odłożoną niezgodność trzech faktur zakupowych. Runtime DS723, flaga wizualizacji, baza i KSeF pozostają bez zmian.

## Kontrakt

Pole `type` w `docs/guardian/core/GUARDIAN_DEFERRED_DECISIONS.md`: Architecture, UX, Performance, Refactor, Technical Debt, Process, Reliability, Observability, Other.

`DeferredDecision.from_dict` woła `coerce_decision_type`. Nieznany typ przerywa odczyt całego rejestru. Nieznane pola, takie jak `lamus_status`, nadal są zachowywane.

## Typy w rejestrze

Architecture, UX, Performance, Refactor, Technical Debt, Process, Reliability, Observability.

## Przyczyna

Enum loadera kończył się na `Other`. GDD-0021 i GDD-0022 mają typ `Reliability`, a GDD-0023 typ `Observability`, więc `load_store` rzucał `unknown GDD type`.

## Dowód

`deferred validate` → `GDD registry valid.`

`deferred list --type Reliability` zwraca GDD-0021 i GDD-0022 z oryginalnym typem.

`deferred show GDD-0024` zwraca typ `Technical Debt`.

Testy `tests.unit.test_guardian_deferred_decisions` i `tests.unit.test_guardian_gdd_integrity`: 28 passed. Test rejestru porównuje typ każdego wpisu z JSON-em i nie zmienia starych wartości.

## RELEASE STATE

- [ ] LOCAL_REVIEW_REQUIRED
- [x] READY_FOR_DEPLOY
- [ ] DEPLOYED_TO_DS723
- [ ] PRODUCTION_VERIFIED

`READY_FOR_DEPLOY` oznacza gotowy PR. Deploy na DS723 nie został wykonany. Produkcyjny SHA pozostaje `4364768a26d9f2da3afe5627b9ab281fafd624d3`.
