from __future__ import annotations

from datetime import date
from typing import TYPE_CHECKING, Iterable
from uuid import UUID
import re

from app.domain.enums import InvoiceStatus

if TYPE_CHECKING:
    from app.domain.models.invoice import Invoice


class InvoiceNumberPolicy:
    """
    Policy odpowiedzialna za format numeru faktury oraz model draft/locked.

    Brak IO.
    Brak zależności od repozytoriów.
    Brak stanu (stateless).
    """

    _NUMBER_RE = re.compile(
        r"^(?:FV/)?(?P<seq>\d+)/(?P<month>\d{2})/(?P<year>\d{4})$",
        re.IGNORECASE,
    )

    _LOCKED_STATUSES = frozenset(
        {
            InvoiceStatus.SENDING,
            InvoiceStatus.ACCEPTED,
            InvoiceStatus.REJECTED,
        }
    )

    @staticmethod
    def generate(year: int, month: int, seq: int) -> str:
        """
        Generuje numer faktury w formacie:
        FV/{seq}/{MM}/{YYYY}

        Przykład:
        FV/12/04/2026
        """
        mm = f"{month:02d}"
        return f"FV/{seq}/{mm}/{year}"

    @classmethod
    def parse(cls, number_local: str | None) -> tuple[int, int, int] | None:
        """
        Parsuje numer lokalny do (seq, month, year).
        Akceptuje FV/{seq}/{MM}/{YYYY} oraz {seq}/{MM}/{YYYY}.
        """
        raw = (number_local or "").strip()
        if not raw:
            return None
        match = cls._NUMBER_RE.match(raw)
        if match is None:
            return None
        seq = int(match.group("seq"))
        month = int(match.group("month"))
        year = int(match.group("year"))
        if seq <= 0 or not (1 <= month <= 12):
            return None
        return seq, month, year

    @classmethod
    def is_consistent_with_issue_date(
        cls, number_local: str | None, issue_date: date
    ) -> bool:
        """True, gdy numer nie istnieje / nieparowalny albo miesiąc/rok zgadza się z datą."""
        parsed = cls.parse(number_local)
        if parsed is None:
            return True
        _seq, month, year = parsed
        return month == issue_date.month and year == issue_date.year

    @classmethod
    def is_sale_number_locked(
        cls,
        invoice: Invoice,
        *,
        has_transmission: bool = False,
    ) -> bool:
        """Numer zablokowany — nie usuwać i nie renumerować."""
        if (invoice.direction or "").strip().lower() != "sale":
            return True
        if invoice.status in cls._LOCKED_STATUSES:
            return True
        if (invoice.ksef_reference_number or "").strip():
            return True
        if has_transmission:
            return True
        return False

    @classmethod
    def can_delete_sale_draft(
        cls,
        invoice: Invoice,
        *,
        has_transmission: bool = False,
    ) -> bool:
        """Draft sale bez transmisji / statusu końcowego można usunąć."""
        if (invoice.direction or "").strip().lower() != "sale":
            return False
        if invoice.status != InvoiceStatus.READY_FOR_SUBMISSION:
            return False
        return not cls.is_sale_number_locked(
            invoice,
            has_transmission=has_transmission,
        )

    @classmethod
    def compute_draft_renumbering(
        cls,
        invoices: Iterable[Invoice],
        *,
        year: int,
        month: int,
        transmission_invoice_ids: set[UUID] | frozenset[UUID] | None = None,
    ) -> dict[UUID, str]:
        """
        Przypisz draftom wolne numery omijając sekwencje locked.

        Zwraca tylko zmiany (invoice_id → nowy number_local).
        Kolejność draftów: created_at rosnąco.
        """
        tx_ids = transmission_invoice_ids or set()
        month_invoices = [
            inv
            for inv in invoices
            if (inv.direction or "").strip().lower() == "sale"
            and inv.issue_date is not None
            and inv.issue_date.year == year
            and inv.issue_date.month == month
        ]

        def _order_key(inv: Invoice) -> tuple:
            # Prefer current seq so same-second created_at (SQLite now()) keeps
            # relative draft order stable during renumbering.
            parsed = cls.parse(inv.number_local)
            seq = parsed[0] if parsed is not None else 10**9
            return (seq, inv.created_at, str(inv.id))

        month_invoices.sort(key=_order_key)

        locked_seqs: set[int] = set()
        drafts: list[Invoice] = []
        for inv in month_invoices:
            locked = cls.is_sale_number_locked(
                inv,
                has_transmission=inv.id in tx_ids,
            )
            if locked:
                parsed = cls.parse(inv.number_local)
                if parsed is not None:
                    seq, parsed_month, parsed_year = parsed
                    if parsed_month == month and parsed_year == year:
                        locked_seqs.add(seq)
                continue
            drafts.append(inv)

        updates: dict[UUID, str] = {}
        next_seq = 1
        for draft in drafts:
            while next_seq in locked_seqs:
                next_seq += 1
            new_number = cls.generate(year, month, next_seq)
            next_seq += 1
            if (draft.number_local or "").strip() != new_number:
                updates[draft.id] = new_number
        return updates
