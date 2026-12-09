from __future__ import annotations

from datetime import date
import re


class InvoiceNumberPolicy:
    """
    Policy odpowiedzialna wyłącznie za format numeru faktury.

    Brak IO.
    Brak zależności od repozytoriów.
    Brak stanu (stateless).
    """

    _NUMBER_RE = re.compile(
        r"^(?:FV/)?(?P<seq>\d+)/(?P<month>\d{2})/(?P<year>\d{4})$",
        re.IGNORECASE,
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
