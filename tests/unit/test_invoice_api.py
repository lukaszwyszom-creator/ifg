"""
Testy endpointów API faktur — używają TestClient z FastAPI (bez bazy danych).

Strategia:
- Nadpisujemy zależności DI przez app.dependency_overrides
- Mockujemy InvoiceService i IdempotencyService
- Sprawdzamy kody HTTP, strukturę odpowiedzi i poprawne skierowanie filtrów
"""
from __future__ import annotations

import os
from datetime import UTC, date, datetime
from decimal import Decimal
from unittest import mock
from unittest.mock import MagicMock
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")
os.environ.setdefault("JWT_SECRET_KEY", "test-secret-key-123")

from app.api.deps import (
    get_current_user,
    get_idempotency_service,
    get_invoice_service,
    get_payment_service,
    get_settings_service,
)
from app.core.security import AuthenticatedUser
from app.domain.enums import InvoiceStatus
from app.domain.exceptions import InvalidInvoiceError
from app.domain.models.invoice import Invoice, InvoiceItem
from app.main import app
from app.services.idempotency_service import IdempotencyService
from app.services.invoice_service import InvoiceService
from app.services.payment_service import PaymentService
from app.services.settings_service import SettingsService


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_actor() -> AuthenticatedUser:
    return AuthenticatedUser(user_id=str(uuid4()), username="tester", role="administrator")


def _make_item() -> InvoiceItem:
    return InvoiceItem(
        id=uuid4(),
        name="Usługa",
        quantity=Decimal("10"),
        unit="godz.",
        unit_price_net=Decimal("200.00"),
        vat_rate=Decimal("23"),
        net_total=Decimal("2000.00"),
        vat_total=Decimal("460.00"),
        gross_total=Decimal("2460.00"),
        sort_order=1,
    )


def _make_invoice(status: InvoiceStatus = InvoiceStatus.READY_FOR_SUBMISSION, number: str | None = None) -> Invoice:
    now = datetime.now(UTC)
    return Invoice(
        id=uuid4(),
        number_local=number,
        status=status,
        issue_date=date(2026, 4, 5),
        sale_date=date(2026, 4, 5),
        currency="PLN",
        seller_snapshot={"nip": "1234567890", "name": "Sprzedawca"},
        buyer_snapshot={"nip": "0987654321", "name": "Nabywca"},
        items=[_make_item()],
        total_net=Decimal("2000.00"),
        total_vat=Decimal("460.00"),
        total_gross=Decimal("2460.00"),
        created_by=uuid4(),
        created_at=now,
        updated_at=now,
    )


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture()
def mock_invoice_service() -> MagicMock:
    svc = MagicMock(spec=InvoiceService)
    # Domyślnie brak alokacji — pusty dict; testy mogą nadpisać.
    svc.compute_remaining_amounts.return_value = {}
    svc.compute_open_summary.return_value = {
        "total_receivables": Decimal("0"),
        "total_payables": Decimal("0"),
    }
    svc.resolve_buyer_id.return_value = None
    return svc


@pytest.fixture()
def mock_idempotency_service() -> MagicMock:
    svc = MagicMock(spec=IdempotencyService)
    svc.acquire.return_value = None  # no cached response
    return svc


@pytest.fixture()
def mock_payment_service() -> MagicMock:
    return MagicMock(spec=PaymentService)


@pytest.fixture()
def mock_settings_service() -> MagicMock:
    svc = MagicMock(spec=SettingsService)
    svc.get_settings.return_value = {
        "seller_nip": "1234567890",
        "seller_name": "Sprzedawca",
        "seller_street": "ul. Testowa",
        "seller_building_no": "1",
        "seller_postal_code": "00-001",
        "seller_city": "Warszawa",
        "seller_country": "PL",
        "seller_bank_account": "12101010450004752236000000",
    }
    svc.build_company_snapshot.return_value = {
        "nip": "1234567890",
        "name": "Sprzedawca",
        "street": "ul. Testowa",
        "building_no": "1",
        "postal_code": "00-001",
        "city": "Warszawa",
        "country": "PL",
        "bank_account": "12101010450004752236000000",
    }
    return svc


@pytest.fixture()
def actor() -> AuthenticatedUser:
    return _make_actor()


@pytest.fixture()
def client(
    mock_invoice_service,
    mock_payment_service,
    mock_idempotency_service,
    mock_settings_service,
    actor,
) -> TestClient:
    app.dependency_overrides[get_current_user] = lambda: actor
    app.dependency_overrides[get_invoice_service] = lambda: mock_invoice_service
    app.dependency_overrides[get_payment_service] = lambda: mock_payment_service
    app.dependency_overrides[get_idempotency_service] = lambda: mock_idempotency_service
    app.dependency_overrides[get_settings_service] = lambda: mock_settings_service
    _patch = mock.patch("app.services.auth_service.AuthService.bootstrap_initial_admin")
    _patch.start()
    with TestClient(app, raise_server_exceptions=True) as c:
        yield c
    _patch.stop()
    app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# GET /api/v1/invoices/
# ---------------------------------------------------------------------------

class TestListInvoices:
    def test_returns_200_with_empty_list(self, client, mock_invoice_service):
        mock_invoice_service.list_invoices.return_value = ([], 0)

        res = client.get("/api/v1/invoices/")

        assert res.status_code == 200
        body = res.json()
        assert body["total"] == 0
        assert body["items"] == []
        assert body["page"] == 1
        assert body["size"] == 20

    def test_returns_items(self, client, mock_invoice_service):
        inv = _make_invoice(InvoiceStatus.ACCEPTED, "FV/2026/001")
        mock_invoice_service.list_invoices.return_value = ([inv], 1)

        res = client.get("/api/v1/invoices/")

        assert res.status_code == 200
        items = res.json()["items"]
        assert len(items) == 1
        assert items[0]["number_local"] == "FV/2026/001"
        assert items[0]["status"] == "accepted"

    def test_passes_status_filter(self, client, mock_invoice_service):
        mock_invoice_service.list_invoices.return_value = ([], 0)

        client.get("/api/v1/invoices/?status=READY_FOR_SUBMISSION")

        call_kwargs = mock_invoice_service.list_invoices.call_args.kwargs
        assert call_kwargs["status"] == "READY_FOR_SUBMISSION"  # passed as-is (string from query param)

    def test_passes_date_filters(self, client, mock_invoice_service):
        mock_invoice_service.list_invoices.return_value = ([], 0)

        client.get("/api/v1/invoices/?issue_date_from=2026-01-01&issue_date_to=2026-03-31")

        call_kwargs = mock_invoice_service.list_invoices.call_args.kwargs
        assert call_kwargs["issue_date_from"] == date(2026, 1, 1)
        assert call_kwargs["issue_date_to"] == date(2026, 3, 31)

    def test_passes_number_filter(self, client, mock_invoice_service):
        mock_invoice_service.list_invoices.return_value = ([], 0)

        client.get("/api/v1/invoices/?number_filter=FV%2F2026")

        call_kwargs = mock_invoice_service.list_invoices.call_args.kwargs
        assert call_kwargs["number_filter"] == "FV/2026"

    def test_month_filter_expands_to_date_range(self, client, mock_invoice_service):
        mock_invoice_service.list_invoices.return_value = ([], 0)

        client.get("/api/v1/invoices/?month=2026-02")

        call_kwargs = mock_invoice_service.list_invoices.call_args.kwargs
        # Konwencja półotwarta: [first_day, first_day_of_next_month)
        assert call_kwargs["issue_date_from"] == date(2026, 2, 1)
        assert call_kwargs["issue_date_before"] == date(2026, 3, 1)
        assert call_kwargs["issue_date_to"] is None

    def test_month_with_no_data_returns_empty_list(self, client, mock_invoice_service):
        mock_invoice_service.list_invoices.return_value = ([], 0)

        res = client.get("/api/v1/invoices/?month=2026-07")

        assert res.status_code == 200
        body = res.json()
        assert body["total"] == 0
        assert body["items"] == []
        call_kwargs = mock_invoice_service.list_invoices.call_args.kwargs
        assert call_kwargs["issue_date_from"] == date(2026, 7, 1)
        assert call_kwargs["issue_date_before"] == date(2026, 8, 1)

    def test_month_december_rolls_over_year(self, client, mock_invoice_service):
        mock_invoice_service.list_invoices.return_value = ([], 0)

        client.get("/api/v1/invoices/?month=2026-12")

        call_kwargs = mock_invoice_service.list_invoices.call_args.kwargs
        assert call_kwargs["issue_date_from"] == date(2026, 12, 1)
        assert call_kwargs["issue_date_before"] == date(2027, 1, 1)

    def test_explicit_dates_take_precedence_over_month(self, client, mock_invoice_service):
        mock_invoice_service.list_invoices.return_value = ([], 0)

        client.get(
            "/api/v1/invoices/?month=2026-02"
            "&issue_date_from=2026-01-15&issue_date_to=2026-01-20"
        )

        call_kwargs = mock_invoice_service.list_invoices.call_args.kwargs
        assert call_kwargs["issue_date_from"] == date(2026, 1, 15)
        assert call_kwargs["issue_date_to"] == date(2026, 1, 20)

    def test_invalid_month_format_rejected(self, client, mock_invoice_service):
        res = client.get("/api/v1/invoices/?month=2026-2")
        assert res.status_code == 422

    def test_combining_issue_date_to_and_before_rejected(self, client, mock_invoice_service):
        # Service podnosi InvalidInvoiceError (status_code=422) przy obu parametrach.
        mock_invoice_service.list_invoices.side_effect = InvalidInvoiceError(
            "Nie można używać jednocześnie issue_date_to i issue_date_before."
        )

        res = client.get(
            "/api/v1/invoices/"
            "?issue_date_to=2026-02-28&issue_date_before=2026-03-01"
        )

        assert res.status_code == 422

    def test_view_open_passed_to_service(self, client, mock_invoice_service):
        mock_invoice_service.list_invoices.return_value = ([], 0)

        client.get("/api/v1/invoices/?view=open")

        kwargs = mock_invoice_service.list_invoices.call_args.kwargs
        assert kwargs["view"] == "open"

    def test_view_open_skips_month_expansion(self, client, mock_invoice_service):
        # Router nie rozwija month=YYYY-MM gdy view=open — service ignoruje daty.
        mock_invoice_service.list_invoices.return_value = ([], 0)

        client.get("/api/v1/invoices/?view=open&month=2026-02")

        kwargs = mock_invoice_service.list_invoices.call_args.kwargs
        assert kwargs["view"] == "open"
        assert kwargs["issue_date_from"] is None
        assert kwargs["issue_date_to"] is None
        assert kwargs["issue_date_before"] is None

    def test_invalid_view_value_rejected(self, client, mock_invoice_service):
        res = client.get("/api/v1/invoices/?view=foo")
        assert res.status_code == 422

    def test_pagination_defaults(self, client, mock_invoice_service):
        mock_invoice_service.list_invoices.return_value = ([], 0)

        client.get("/api/v1/invoices/")

        call_kwargs = mock_invoice_service.list_invoices.call_args.kwargs
        assert call_kwargs["page"] == 1
        assert call_kwargs["size"] == 20

    def test_custom_pagination(self, client, mock_invoice_service):
        mock_invoice_service.list_invoices.return_value = ([], 0)

        client.get("/api/v1/invoices/?page=3&size=10")

        call_kwargs = mock_invoice_service.list_invoices.call_args.kwargs
        assert call_kwargs["page"] == 3
        assert call_kwargs["size"] == 10

    def test_size_over_100_rejected(self, client, mock_invoice_service):
        res = client.get("/api/v1/invoices/?size=101")
        assert res.status_code == 422


# ---------------------------------------------------------------------------
# GET /api/v1/invoices/{id}
# ---------------------------------------------------------------------------

class TestGetInvoice:
    def test_returns_invoice(self, client, mock_invoice_service):
        inv = _make_invoice(InvoiceStatus.READY_FOR_SUBMISSION)
        mock_invoice_service.get_invoice.return_value = inv

        res = client.get(f"/api/v1/invoices/{inv.id}")

        assert res.status_code == 200
        body = res.json()
        assert UUID(body["id"]) == inv.id
        assert body["status"] == "ready_for_submission"

    def test_response_includes_payment_status(self, client, mock_invoice_service):
        inv = _make_invoice(InvoiceStatus.ACCEPTED, "FV/2026/001")
        mock_invoice_service.get_invoice.return_value = inv

        res = client.get(f"/api/v1/invoices/{inv.id}")

        assert res.status_code == 200
        body = res.json()
        assert "payment_status" in body
        assert body["payment_status"] == "unpaid"  # default

    def test_not_found_returns_404(self, client, mock_invoice_service):
        from app.core.exceptions import NotFoundError
        mock_invoice_service.get_invoice.side_effect = NotFoundError("nie znaleziono")

        res = client.get(f"/api/v1/invoices/{uuid4()}")

        assert res.status_code == 404


# ---------------------------------------------------------------------------
# POST /api/v1/invoices/{id}/mark-ready
# ---------------------------------------------------------------------------

class TestMarkReady:
    def test_mark_ready_returns_invoice(self, client, mock_invoice_service):
        inv = _make_invoice(InvoiceStatus.READY_FOR_SUBMISSION, "FV/2026/001")
        mock_invoice_service.mark_as_ready.return_value = inv

        res = client.post(f"/api/v1/invoices/{inv.id}/mark-ready")

        assert res.status_code == 200
        assert res.json()["status"] == "ready_for_submission"

    @pytest.mark.parametrize("status_name", ["sending", "accepted", "rejected"])
    def test_mark_ready_invalid_status_returns_409(self, client, mock_invoice_service, status_name):
        from app.domain.exceptions import InvalidStatusTransitionError

        mock_invoice_service.mark_as_ready.side_effect = InvalidStatusTransitionError(
            f"Nie można oznaczyć faktury jako gotowej dla statusu '{status_name}'."
        )

        res = client.post(f"/api/v1/invoices/{uuid4()}/mark-ready")

        assert res.status_code == 409
        assert status_name in res.json()["error"]["message"]

    def test_mark_ready_invalid_snapshot_returns_422(self, client, mock_invoice_service):
        mock_invoice_service.mark_as_ready.side_effect = InvalidInvoiceError(
            "Niekompletny snapshot sprzedawcy: wymagane pola name i nip muszą być niepuste."
        )

        res = client.post(f"/api/v1/invoices/{uuid4()}/mark-ready")

        assert res.status_code == 422
        assert "Nie można oznaczyć faktury jako gotowej" in res.json()["error"]["message"]


# ---------------------------------------------------------------------------
# PUT /api/v1/invoices/{id}
# ---------------------------------------------------------------------------

class TestUpdateInvoice:
    def test_update_invoice_with_amount_paid(
        self, client, mock_invoice_service, mock_payment_service, actor
    ):
        inv = _make_invoice()
        mock_invoice_service.update_invoice.return_value = inv
        mock_invoice_service.get_invoice.return_value = inv
        mock_payment_service.get_invoice_form_payment_amount.return_value = Decimal("300.00")
        mock_invoice_service.compute_remaining_amounts.return_value = {inv.id: Decimal("2160.00")}

        payload = {
            "buyer_id": str(uuid4()),
            "issue_date": "2026-04-06",
            "sale_date": "2026-04-06",
            "due_date": "2026-04-20",
            "payment_method": "cash",
            "amount_paid": "300.00",
            "currency": "PLN",
            "items": [{"name": "Usługa", "quantity": "1", "unit": "szt.", "unit_price_net": "100", "vat_rate": "23"}],
        }

        res = client.put(f"/api/v1/invoices/{inv.id}", json=payload)

        assert res.status_code == 200
        mock_payment_service.set_invoice_form_payment.assert_called_once()
        assert res.json()["form_paid_amount"] == "300.00"

    def test_update_returns_invoice(self, client, mock_invoice_service, mock_payment_service):
        inv = _make_invoice(InvoiceStatus.REJECTED, "01/04/2026")
        mock_invoice_service.update_invoice.return_value = inv
        mock_invoice_service.get_invoice.return_value = inv
        mock_payment_service.get_invoice_form_payment_amount.return_value = Decimal("0.00")
        mock_invoice_service.compute_remaining_amounts.return_value = {inv.id: Decimal("2460.00")}

        payload = {
            "buyer_id": str(uuid4()),
            "issue_date": "2026-04-05",
            "sale_date": "2026-04-05",
            "delivery_date": "2026-04-05",
            "currency": "PLN",
            "items": [
                {
                    "name": "Usługa",
                    "quantity": "1",
                    "unit": "szt.",
                    "unit_price_net": "100.00",
                    "vat_rate": "23",
                }
            ],
        }

        res = client.put(f"/api/v1/invoices/{inv.id}", json=payload)

        assert res.status_code == 200
        assert res.json()["status"] == "rejected"

    def test_update_blocks_analysis_status(self, client, mock_invoice_service):
        from app.domain.exceptions import InvalidStatusTransitionError

        mock_invoice_service.update_invoice.side_effect = InvalidStatusTransitionError(
            "Faktura w statusie 'Analiza' nie może być edytowana."
        )

        payload = {
            "buyer_id": str(uuid4()),
            "issue_date": "2026-04-05",
            "sale_date": "2026-04-05",
            "delivery_date": "2026-04-05",
            "currency": "PLN",
            "items": [
                {
                    "name": "Usługa",
                    "quantity": "1",
                    "unit": "szt.",
                    "unit_price_net": "100.00",
                    "vat_rate": "23",
                }
            ],
        }

        res = client.put(f"/api/v1/invoices/{uuid4()}", json=payload)

        assert res.status_code == 409
        assert "Analiza" in res.json()["error"]["message"]


class TestCreateInvoiceValidation:
    def test_create_invoice_missing_company_data_returns_422(self, client, mock_invoice_service):
        mock_invoice_service.create_invoice.side_effect = InvalidInvoiceError(
            "Brak kompletnych danych firmy w ustawieniach: wymagane seller_name i seller_nip."
        )

        payload = {
            "buyer_id": str(uuid4()),
            "issue_date": "2026-04-05",
            "sale_date": "2026-04-05",
            "currency": "PLN",
            "direction": "sale",
            "items": [
                {
                    "name": "Usługa",
                    "quantity": "1",
                    "unit": "szt.",
                    "unit_price_net": "100.00",
                    "vat_rate": "23",
                }
            ],
        }

        res = client.post("/api/v1/invoices/", json=payload)

        assert res.status_code == 422
        assert "seller_name i seller_nip" in res.json()["error"]["message"]


# ---------------------------------------------------------------------------
# GET /api/v1/invoices/{id}/pdf
# ---------------------------------------------------------------------------

class TestInvoicePdf:
    """HTTP wiring for sale PDF — renderer izolowany mockiem (bez DB transmissions)."""

    _MIN_PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n" + (b"x" * 120)

    def test_returns_pdf_content(self, client, mock_invoice_service):
        inv = _make_invoice(InvoiceStatus.ACCEPTED, "FV/2026/001")
        mock_invoice_service.get_invoice.return_value = inv
        mock_invoice_service.compute_remaining_amounts.return_value = {inv.id: Decimal("0")}

        with (
            mock.patch(
                "app.api.routers.invoices.render_invoice_pdf",
                return_value=self._MIN_PDF,
            ),
            mock.patch(
                "app.api.routers.invoices._ksef_xml_bytes_for_invoice",
                return_value=None,
            ),
        ):
            res = client.get(f"/api/v1/invoices/{inv.id}/pdf")

        assert res.status_code == 200
        assert "application/pdf" in res.headers["content-type"]
        assert res.content.startswith(b"%PDF")

    def test_pdf_response_has_payload(self, client, mock_invoice_service):
        inv = _make_invoice(InvoiceStatus.ACCEPTED, "FV/2026/001")
        mock_invoice_service.get_invoice.return_value = inv
        mock_invoice_service.compute_remaining_amounts.return_value = {inv.id: Decimal("0")}

        with (
            mock.patch(
                "app.api.routers.invoices.render_invoice_pdf",
                return_value=self._MIN_PDF,
            ),
            mock.patch(
                "app.api.routers.invoices._ksef_xml_bytes_for_invoice",
                return_value=None,
            ),
        ):
            res = client.get(f"/api/v1/invoices/{inv.id}/pdf")

        assert len(res.content) > 100

    def test_pdf_response_has_pdf_footer(self, client, mock_invoice_service):
        inv = _make_invoice(InvoiceStatus.ACCEPTED, "FV/2026/001")
        mock_invoice_service.get_invoice.return_value = inv
        mock_invoice_service.compute_remaining_amounts.return_value = {inv.id: Decimal("0")}

        with (
            mock.patch(
                "app.api.routers.invoices.render_invoice_pdf",
                return_value=self._MIN_PDF,
            ),
            mock.patch(
                "app.api.routers.invoices._ksef_xml_bytes_for_invoice",
                return_value=None,
            ),
        ):
            res = client.get(f"/api/v1/invoices/{inv.id}/pdf")

        assert b"%%EOF" in res.content


# ---------------------------------------------------------------------------
# FA(3) new fields: delivery_date, ksef_reference_number
# ---------------------------------------------------------------------------

class TestFA3FieldsInAPI:
    """Sprawdza, ze nowe pola FA(3) sa widoczne w odpowiedziach API."""

    def test_get_invoice_response_contains_delivery_date_null(self, client, mock_invoice_service):
        inv = _make_invoice()
        assert inv.delivery_date is None
        mock_invoice_service.get_invoice.return_value = inv

        res = client.get(f"/api/v1/invoices/{inv.id}")

        assert res.status_code == 200
        body = res.json()
        assert "delivery_date" in body
        assert body["delivery_date"] is None

    def test_get_invoice_response_contains_delivery_date_value(self, client, mock_invoice_service):
        from datetime import date as _date
        now = datetime.now(UTC)
        inv = Invoice(
            id=uuid4(),
            number_local=None,
            status=InvoiceStatus.READY_FOR_SUBMISSION,
            issue_date=_date(2026, 4, 6),
            sale_date=_date(2026, 4, 6),
            delivery_date=_date(2026, 4, 4),
            currency="PLN",
            seller_snapshot={"nip": "1234567890", "name": "Sprzedawca"},
            buyer_snapshot={"nip": "0987654321", "name": "Nabywca"},
            items=[_make_item()],
            total_net=Decimal("2000.00"),
            total_vat=Decimal("460.00"),
            total_gross=Decimal("2460.00"),
            created_by=uuid4(),
            created_at=now,
            updated_at=now,
        )
        mock_invoice_service.get_invoice.return_value = inv

        res = client.get(f"/api/v1/invoices/{inv.id}")

        assert res.status_code == 200
        assert res.json()["delivery_date"] == "2026-04-04"

    def test_get_invoice_response_contains_ksef_reference_number_null(self, client, mock_invoice_service):
        inv = _make_invoice()
        mock_invoice_service.get_invoice.return_value = inv

        res = client.get(f"/api/v1/invoices/{inv.id}")

        assert res.status_code == 200
        body = res.json()
        assert "ksef_reference_number" in body
        assert body["ksef_reference_number"] is None

    def test_get_invoice_response_contains_ksef_reference_number_value(self, client, mock_invoice_service):
        inv = _make_invoice()
        inv.ksef_reference_number = "9999909999-20260406-ABC12345-01"
        mock_invoice_service.get_invoice.return_value = inv

        res = client.get(f"/api/v1/invoices/{inv.id}")

        assert res.status_code == 200
        assert res.json()["ksef_reference_number"] == "9999909999-20260406-ABC12345-01"

    def test_create_invoice_with_delivery_date(self, client, mock_invoice_service, mock_idempotency_service):
        from datetime import date as _date
        inv = _make_invoice()
        mock_invoice_service.create_invoice.return_value = inv

        payload = {
            "buyer_id": str(uuid4()),
            "issue_date": "2026-04-06",
            "sale_date": "2026-04-06",
            "delivery_date": "2026-04-04",
            "currency": "PLN",
            "items": [{"name": "Usługa", "quantity": "1", "unit": "szt.", "unit_price_net": "100", "vat_rate": "23"}],
        }

        res = client.post("/api/v1/invoices/", json=payload)

        assert res.status_code == 201
        call_data = mock_invoice_service.create_invoice.call_args[0][0]
        assert call_data["delivery_date"] == _date(2026, 4, 4)

    def test_create_invoice_without_delivery_date(self, client, mock_invoice_service, mock_idempotency_service):
        inv = _make_invoice()
        mock_invoice_service.create_invoice.return_value = inv

        payload = {
            "buyer_id": str(uuid4()),
            "issue_date": "2026-04-06",
            "sale_date": "2026-04-06",
            "currency": "PLN",
            "items": [{"name": "Usługa", "quantity": "1", "unit": "szt.", "unit_price_net": "100", "vat_rate": "23"}],
        }

        res = client.post("/api/v1/invoices/", json=payload)

        assert res.status_code == 201
        call_data = mock_invoice_service.create_invoice.call_args[0][0]
        assert call_data["delivery_date"] is None

    def test_create_invoice_with_amount_paid(
        self, client, mock_invoice_service, mock_payment_service, mock_idempotency_service
    ):
        inv = _make_invoice()
        mock_invoice_service.create_invoice.return_value = inv
        mock_invoice_service.compute_remaining_amounts.return_value = {inv.id: Decimal("1460.00")}

        payload = {
            "buyer_id": str(uuid4()),
            "issue_date": "2026-04-06",
            "sale_date": "2026-04-06",
            "due_date": "2026-04-20",
            "payment_method": "cash",
            "amount_paid": "1000.00",
            "currency": "PLN",
            "items": [{"name": "Usługa", "quantity": "1", "unit": "szt.", "unit_price_net": "100", "vat_rate": "23"}],
        }

        res = client.post("/api/v1/invoices/", json=payload)

        assert res.status_code == 201
        mock_payment_service.record_invoice_initial_payment.assert_called_once()
        assert res.json()["remaining_amount"] == "1460.00"
