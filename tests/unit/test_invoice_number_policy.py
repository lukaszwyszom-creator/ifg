"""Testy InvoiceNumberPolicy."""
from datetime import date

from app.services.invoice_number_policy import InvoiceNumberPolicy


class TestInvoiceNumberPolicy:
    def test_generate_basic(self):
        result = InvoiceNumberPolicy.generate(2026, 4, 1)
        assert result == "FV/1/04/2026"

    def test_generate_double_digit_month(self):
        result = InvoiceNumberPolicy.generate(2026, 12, 99)
        assert result == "FV/99/12/2026"

    def test_generate_single_digit_month_padded(self):
        result = InvoiceNumberPolicy.generate(2026, 1, 5)
        assert result == "FV/5/01/2026"

    def test_generate_high_seq(self):
        result = InvoiceNumberPolicy.generate(2026, 6, 1000)
        assert result == "FV/1000/06/2026"

    def test_parse_with_and_without_prefix(self):
        assert InvoiceNumberPolicy.parse("FV/12/04/2026") == (12, 4, 2026)
        assert InvoiceNumberPolicy.parse("12/04/2026") == (12, 4, 2026)
        assert InvoiceNumberPolicy.parse("") is None
        assert InvoiceNumberPolicy.parse("broken") is None

    def test_consistency_with_issue_date(self):
        assert InvoiceNumberPolicy.is_consistent_with_issue_date(
            "FV/1/04/2026", date(2026, 4, 20)
        )
        assert not InvoiceNumberPolicy.is_consistent_with_issue_date(
            "FV/1/04/2026", date(2026, 5, 1)
        )
        assert InvoiceNumberPolicy.is_consistent_with_issue_date(None, date(2026, 5, 1))
