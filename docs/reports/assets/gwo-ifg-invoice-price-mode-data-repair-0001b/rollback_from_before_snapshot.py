#!/usr/bin/env python3
"""Rollback helper for GWO-IFG-INVOICE-PRICE-MODE-DATA-REPAIR-0001B.

Uruchamiać TYLKO na polecenie, w kontenerze api, z montowanym before_snapshot.json.

Przykład:
  BEFORE_SNAPSHOT=/path/to/before_snapshot.json python rollback_from_before_snapshot.py --apply
Bez --apply wykonuje dry-run.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from decimal import Decimal
from pathlib import Path
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm.attributes import flag_modified

from app.persistence.db import SessionLocal
from app.persistence.models.invoice import InvoiceORM
from app.persistence.models.invoice_item import InvoiceItemORM


def _dec(v: str | None) -> Decimal | None:
    if v is None:
        return None
    return Decimal(str(v))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    parser.add_argument(
        "--snapshot",
        default=os.environ.get("BEFORE_SNAPSHOT", "before_snapshot.json"),
    )
    args = parser.parse_args()
    snapshot = json.loads(Path(args.snapshot).read_text(encoding="utf-8"))

    db = SessionLocal()
    try:
        for inv in snapshot["invoices"]:
            orm = db.execute(
                select(InvoiceORM).where(InvoiceORM.id == UUID(inv["id"])).with_for_update()
            ).scalar_one()
            orm.totals_json = inv["totals_json"]
            flag_modified(orm, "totals_json")
            print("invoice", inv["number_local"], "->", inv["totals_json"])

        for it in snapshot["items"]:
            iorm = db.execute(
                select(InvoiceItemORM)
                .where(InvoiceItemORM.id == UUID(it["id"]))
                .with_for_update()
            ).scalar_one()
            iorm.price_mode = it["price_mode"]
            iorm.unit_price_gross = _dec(it["unit_price_gross"])
            iorm.unit_price_net = _dec(it["unit_price_net"])
            iorm.net_amount = _dec(it["net_amount"])
            iorm.vat_amount = _dec(it["vat_amount"])
            iorm.gross_amount = _dec(it["gross_amount"])
            iorm.quantity = _dec(it["quantity"])
            iorm.vat_rate = _dec(it["vat_rate"])
            print(
                "item",
                it["id"][:8],
                "mode",
                it["price_mode"],
                "gross",
                it["gross_amount"],
            )

        if args.apply:
            db.commit()
            print("COMMITTED rollback")
        else:
            db.rollback()
            print("DRY-RUN only (pass --apply to commit)")
        return 0
    except Exception as exc:
        db.rollback()
        print("ROLLBACK_FAILED", exc, file=sys.stderr)
        return 1
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
