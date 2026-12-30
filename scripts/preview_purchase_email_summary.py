#!/usr/bin/env python3
"""Lokalny podgląd HTML e-maila z zestawieniem faktur. Dane fikcyjne."""
from __future__ import annotations

from pathlib import Path

from app.services.purchase_email_payment_fields import BankAccountBlock, PurchasePaymentFields
from app.services.purchase_email_payment_render import (
    render_message_invoices_html,
    wrap_email_html,
)
from app.services.purchase_sync_email_notifier import PurchaseSyncEmailNotifier

OUT = Path(__file__).resolve().parents[1] / "docs/reports/previews"
OUT.mkdir(parents=True, exist_ok=True)


def _fields(**kwargs) -> PurchasePaymentFields:
    defaults = dict(
        seller_name="PGE Obrót S.A.",
        invoice_number="FV/123/2026",
        sale_date="27.12.2026",
        item_summary="Energia elektryczna",
        gross_copy="1245,67",
        currency="PLN",
        due_terms=("10.01.2027",),
        accounts=(BankAccountBlock(number="61109010140000071219812874"),),
        ksef_number="1234567890-20261227-ABCDEF123456-AB",
        xml_status="ok",
    )
    defaults.update(kwargs)
    return PurchasePaymentFields(**defaults)


def main() -> None:
    invoices = [
        _fields(),
        _fields(
            seller_name="Orange Polska S.A.",
            invoice_number="FV/456/2026",
            sale_date="26.12.2026",
            item_summary="Telekomunikacja",
            gross_copy="189,99",
            due_terms=("09.01.2027",),
            accounts=(BankAccountBlock(number="02114020040000300201355387"),),
            ksef_number="1234567890-20261226-ORANGE123456-CD",
        ),
        _fields(
            seller_name="Orlen S.A. oraz bardzo długa nazwa sprzedawcy do sprawdzenia zawijania wiersza",
            invoice_number="FV/789/2026",
            sale_date="26.12.2026",
            item_summary="Paliwo i bardzo długa nazwa usługi albo towaru do sprawdzenia zawijania",
            gross_copy="350,00",
            due_terms=("12.01.2027",),
            accounts=(BankAccountBlock(number="50102010260000110203456789"),),
            ksef_number="1234567890-20261226-ORLEN1234567-EF",
        ),
    ]
    intro = (
        "Małgosiu!\n\n"
        "Synchronizacja zakupów z KSeF o godzinie 14:00 została zakończona pomyślnie! "
        "Masz 3 nowe zakupki na fakturę!\n\n"
        "Oto one!\n\n"
    )
    html = wrap_email_html(
        greeting_html=(
            '<div style="font-size:14px;line-height:1.4;margin:0 0 16px 0;">'
            + PurchaseSyncEmailNotifier._html_intro(intro, "14:00")
            + "</div>"
        ),
        invoices_html=render_message_invoices_html(invoices),
        footer_html=(
            '<div style="font-size:13px;line-height:1.4;">---<br/><br/>'
            "Podgląd lokalny — dane fikcyjne.<br/>"
            "Szczegóły znajdują się w Monitorze KSeF.</div>"
        ),
    )
    path = OUT / "2026-12-30_GWO-IFG-PURCHASE-EMAIL-SUMMARY-0002.html"
    path.write_text(html, encoding="utf-8")
    print(path)


if __name__ == "__main__":
    main()
