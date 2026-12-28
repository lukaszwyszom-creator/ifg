#!/usr/bin/env python3
"""Lokalny podgląd HTML e-maila z fikcyjnymi danymi. Bez danych produkcyjnych."""
from __future__ import annotations

from pathlib import Path

from app.services.purchase_email_payment_fields import BankAccountBlock, PurchasePaymentFields
from app.services.purchase_email_payment_render import render_invoices_html, wrap_email_html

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
        accounts=(BankAccountBlock(number="00000000000000000000000000"),),
        ksef_number="0000000000-20261227-ABCDEF123456-AB",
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
            accounts=(BankAccountBlock(number="11111111111111111111111111"),),
            ksef_number="0000000000-20261226-ORANGE123456-CD",
        ),
        _fields(
            seller_name="Dostawca bez rachunku i KSeF",
            invoice_number="FV/BRAK/2026",
            sale_date="25.12.2026",
            item_summary="Usługa testowa",
            gross_copy="0,00",
            due_terms=(),
            accounts=(),
            ksef_number="",
        ),
    ]
    html = wrap_email_html(
        greeting_html=(
            '<div style="font-size:14px;line-height:1.4;margin:0 0 16px 0;">'
            "Małgosiu!<br/><br/>Podgląd lokalny — dane fikcyjne.<br/><br/>Oto one!</div>"
        ),
        invoices_html=render_invoices_html(invoices),
        footer_html=(
            '<div style="font-size:13px;line-height:1.4;">---<br/><br/>'
            "Suma brutto: 1 435,66 PLN<br/>Szczegóły znajdują się w Monitorze KSeF.</div>"
        ),
    )
    path = OUT / "2026-12-28_GWO-IFG-PURCHASE-EMAIL-PAYMENT-DATA-0001.html"
    path.write_text(html, encoding="utf-8")
    print(path)


if __name__ == "__main__":
    main()
