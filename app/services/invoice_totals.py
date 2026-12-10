"""Kalkulacje finansowe dla faktur (czyste, bez I/O).

Wydzielone z `invoice_service.py` aby oddzielić logikę finansową
(item-level oraz totals nagłówka) od orchestration faktury.
"""
from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

from app.domain.exceptions import InvalidInvoiceError
from app.domain.models.invoice import InvoiceItem

_TWO_PLACES = Decimal("0.01")


def _q(value: Decimal) -> Decimal:
    return value.quantize(_TWO_PLACES, rounding=ROUND_HALF_UP)


def _normalize_price_mode(raw: object) -> str | None:
    """Return net|gross|None. None = legacy/unknown (do not invent)."""
    if raw is None:
        return None
    text = str(raw).strip().lower()
    if text in ("", "null", "none", "unknown", "legacy"):
        return None
    if text == "gross":
        return "gross"
    if text == "net":
        return "net"
    return None


class InvoiceTotalsCalculator:
    """Pure-functions: brak dostępu do DB, brak stanu."""

    @staticmethod
    def calculate_line_amounts(
        *,
        quantity: Decimal,
        vat_rate: Decimal,
        price_mode: str = "net",
        unit_price_net: Decimal | None = None,
        unit_price_gross: Decimal | None = None,
        line_gross_total: Decimal | None = None,
    ) -> tuple[Decimal, Decimal, Decimal, Decimal]:
        """Wylicza kwoty pozycji. Zwraca unit_price_net, net_total, vat_total, gross_total."""
        unit_price_net = unit_price_net or Decimal("0")
        unit_price_gross = unit_price_gross or Decimal("0")
        line_gross_total = line_gross_total or Decimal("0")

        if price_mode == "gross":
            if line_gross_total > Decimal("0"):
                gross_total = _q(line_gross_total)
            elif unit_price_gross > Decimal("0"):
                gross_total = _q(quantity * unit_price_gross)
            else:
                raise InvalidInvoiceError(
                    "Tryb ceny brutto wymaga unit_price_gross lub kwoty brutto pozycji."
                )

            if vat_rate > Decimal("0"):
                net_total = _q(gross_total / (Decimal("1") + vat_rate / Decimal("100")))
            else:
                net_total = gross_total
            vat_total = _q(gross_total - net_total)
            stored_unit_net = _q(net_total / quantity) if quantity > Decimal("0") else Decimal("0")
            return stored_unit_net, net_total, vat_total, gross_total

        if unit_price_net < Decimal("0"):
            raise InvalidInvoiceError("Cena jednostkowa netto nie może być ujemna.")

        net_total = _q(quantity * unit_price_net)
        vat_total = _q(net_total * vat_rate / Decimal("100"))
        gross_total = _q(net_total + vat_total)
        return unit_price_net, net_total, vat_total, gross_total

    @staticmethod
    def _legacy_inputs_match_existing(
        *,
        existing: InvoiceItem,
        quantity: Decimal,
        vat_rate: Decimal,
        unit_price_net: Decimal,
    ) -> bool:
        """Unchanged reopen of legacy line: same qty/VAT/unit net → keep stored amounts."""
        return (
            _q(existing.quantity) == _q(quantity)
            and _q(existing.vat_rate) == _q(vat_rate)
            and _q(existing.unit_price_net) == _q(unit_price_net)
        )

    @staticmethod
    def build_items(
        raw_items: list[dict],
        *,
        existing_items: list[InvoiceItem] | None = None,
    ) -> list[InvoiceItem]:
        items: list[InvoiceItem] = []
        existing = list(existing_items or [])

        for idx, raw in enumerate(raw_items):
            name = raw["name"].strip()
            if not name:
                raise InvalidInvoiceError(
                    f"Pozycja {idx + 1}: nazwa nie może być pusta."
                )

            quantity = Decimal(str(raw["quantity"]))
            vat_rate = Decimal(str(raw["vat_rate"]))
            price_mode = _normalize_price_mode(raw.get("price_mode"))

            if quantity <= 0:
                raise InvalidInvoiceError(
                    f"Pozycja {idx + 1}: ilość musi być większa od zera."
                )
            if quantity != quantity.to_integral_value():
                raise InvalidInvoiceError(
                    f"Pozycja {idx + 1}: ilość musi być liczbą całkowitą."
                )
            if vat_rate < 0 or vat_rate > 100:
                raise InvalidInvoiceError(
                    f"Pozycja {idx + 1}: stawka VAT musi być w zakresie 0–100."
                )

            unit_price_net = Decimal(str(raw.get("unit_price_net") or 0))
            unit_price_gross_raw = raw.get("unit_price_gross")
            unit_price_gross = (
                Decimal(str(unit_price_gross_raw))
                if unit_price_gross_raw not in (None, "")
                else Decimal("0")
            )

            existing_item = existing[idx] if idx < len(existing) else None

            # Legacy / unknown mode: preserve stored amounts when reopen inputs match.
            if price_mode is None and existing_item is not None:
                if InvoiceTotalsCalculator._legacy_inputs_match_existing(
                    existing=existing_item,
                    quantity=quantity,
                    vat_rate=vat_rate,
                    unit_price_net=unit_price_net
                    if unit_price_net > 0
                    else existing_item.unit_price_net,
                ):
                    items.append(
                        InvoiceItem(
                            id=existing_item.id,
                            name=name,
                            quantity=existing_item.quantity,
                            unit=raw.get("unit", existing_item.unit or "szt."),
                            unit_price_net=existing_item.unit_price_net,
                            vat_rate=existing_item.vat_rate,
                            net_total=existing_item.net_total,
                            vat_total=existing_item.vat_total,
                            gross_total=existing_item.gross_total,
                            sort_order=idx + 1,
                            isbn=raw.get("isbn") or existing_item.isbn,
                            price_mode=existing_item.price_mode,
                            unit_price_gross=existing_item.unit_price_gross,
                            vat_amount_pln=existing_item.vat_amount_pln,
                        )
                    )
                    continue
                # Explicit unit_price_net change without mode → NET (user edited price).
                # Qty-only change on legacy with clean stored gross → keep GROSS basis.
                # Never apply old unit_gross to a newly supplied different unit_price_net.
                existing_unit_net = _q(existing_item.unit_price_net)
                incoming_unit_net = (
                    _q(unit_price_net) if unit_price_net > Decimal("0") else existing_unit_net
                )
                if (
                    unit_price_net > Decimal("0")
                    and incoming_unit_net != existing_unit_net
                ):
                    price_mode = "net"
                elif existing_item.quantity > 0 and existing_item.gross_total > 0:
                    derived_unit_gross = _q(
                        existing_item.gross_total / existing_item.quantity
                    )
                    if (
                        _q(derived_unit_gross * existing_item.quantity)
                        == _q(existing_item.gross_total)
                        and incoming_unit_net == existing_unit_net
                    ):
                        price_mode = "gross"
                        unit_price_gross = derived_unit_gross
                    else:
                        price_mode = "net"
                else:
                    price_mode = "net"

            if price_mode is None:
                price_mode = "net"

            if price_mode == "gross":
                if unit_price_gross <= Decimal("0") and unit_price_net > Decimal("0"):
                    unit_price_gross = unit_price_net
                if unit_price_gross < Decimal("0"):
                    raise InvalidInvoiceError(
                        f"Pozycja {idx + 1}: cena jednostkowa brutto nie może być ujemna."
                    )
            elif unit_price_net < Decimal("0"):
                raise InvalidInvoiceError(
                    f"Pozycja {idx + 1}: cena jednostkowa nie może być ujemna."
                )

            # Explicit unchanged save with known mode: keep amounts if calc inputs identical.
            if (
                existing_item is not None
                and existing_item.price_mode == price_mode
                and _q(existing_item.quantity) == _q(quantity)
                and _q(existing_item.vat_rate) == _q(vat_rate)
            ):
                same_basis = False
                if price_mode == "gross":
                    prev_gross = existing_item.unit_price_gross
                    if prev_gross is None and existing_item.quantity > 0:
                        prev_gross = _q(
                            existing_item.gross_total / existing_item.quantity
                        )
                    same_basis = prev_gross is not None and _q(prev_gross) == _q(
                        unit_price_gross
                    )
                else:
                    same_basis = _q(existing_item.unit_price_net) == _q(unit_price_net)
                if same_basis:
                    items.append(
                        InvoiceItem(
                            id=existing_item.id,
                            name=name,
                            quantity=existing_item.quantity,
                            unit=raw.get("unit", existing_item.unit or "szt."),
                            unit_price_net=existing_item.unit_price_net,
                            vat_rate=existing_item.vat_rate,
                            net_total=existing_item.net_total,
                            vat_total=existing_item.vat_total,
                            gross_total=existing_item.gross_total,
                            sort_order=idx + 1,
                            isbn=raw.get("isbn") or existing_item.isbn,
                            price_mode=price_mode,
                            unit_price_gross=(
                                unit_price_gross
                                if price_mode == "gross"
                                else existing_item.unit_price_gross
                            ),
                            vat_amount_pln=existing_item.vat_amount_pln,
                        )
                    )
                    continue

            stored_unit_net, net_total, vat_total, gross_total = (
                InvoiceTotalsCalculator.calculate_line_amounts(
                    quantity=quantity,
                    vat_rate=vat_rate,
                    price_mode=price_mode,
                    unit_price_net=unit_price_net,
                    unit_price_gross=unit_price_gross,
                )
            )

            items.append(
                InvoiceItem(
                    id=existing_item.id if existing_item is not None else None,
                    name=name,
                    quantity=quantity,
                    unit=raw.get("unit", "szt."),
                    unit_price_net=stored_unit_net,
                    vat_rate=vat_rate,
                    net_total=net_total,
                    vat_total=vat_total,
                    gross_total=gross_total,
                    sort_order=idx + 1,
                    isbn=raw.get("isbn") or None,
                    price_mode=price_mode,
                    unit_price_gross=(
                        _q(unit_price_gross) if price_mode == "gross" else None
                    ),
                )
            )

        return items

    @staticmethod
    def calculate_totals(
        items: list[InvoiceItem],
    ) -> tuple[Decimal, Decimal, Decimal]:
        total_net = sum(i.net_total for i in items)
        total_vat = sum(i.vat_total for i in items)
        total_gross = sum(i.gross_total for i in items)
        return (
            _q(Decimal(str(total_net))),
            _q(Decimal(str(total_vat))),
            _q(Decimal(str(total_gross))),
        )
