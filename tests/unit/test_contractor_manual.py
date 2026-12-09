"""GWO-IFG-CONTRACTOR-MANUAL-0001 — create_manual + ochrona przed nadpisaniem REGON."""
from __future__ import annotations

from datetime import UTC, datetime
from unittest.mock import MagicMock
from uuid import uuid4

import pytest

from app.core.exceptions import ConflictError, ExternalServiceError, ValidationError
from app.core.security import AuthenticatedUser
from app.persistence.models.contractor import ContractorORM
from app.services.contractor_service import ContractorService


def _make_service(regon_client=None):
    session = MagicMock()
    session.commit = MagicMock()
    session.refresh = MagicMock()
    contractor_repo = MagicMock()
    override_repo = MagicMock()
    audit_service = MagicMock()
    regon_mapper = MagicMock()
    service = ContractorService(
        session=session,
        contractor_repository=contractor_repo,
        contractor_override_repository=override_repo,
        audit_service=audit_service,
        regon_client=regon_client or MagicMock(),
        regon_mapper=regon_mapper,
    )
    return service, contractor_repo, override_repo, session, audit_service, regon_mapper


def _actor():
    return AuthenticatedUser(user_id=uuid4(), username="tester", role="operator")


VALID_NIP = "5260250995"  # Poczta Polska — poprawna suma kontrolna


class TestCreateManual:
    def test_creates_manual_contractor_with_source_and_cache(self):
        service, repo, override_repo, session, audit, _ = _make_service()
        repo.get_by_nip.return_value = None
        override_repo.get_active_by_contractor_id.return_value = None

        def add_side_effect(contractor: ContractorORM) -> ContractorORM:
            contractor.id = uuid4()
            return contractor

        repo.add.side_effect = add_side_effect
        session.refresh.side_effect = lambda obj: None

        result = service.create_manual(
            nip="526-025-09-95",
            name="  Firma Ręczna Sp. z o.o. ",
            city="Bydgoszcz",
            postal_code="85-307",
            street="Kossaka",
            building_no="72",
            apartment_no=None,
            actor=_actor(),
        )

        repo.add.assert_called_once()
        created = repo.add.call_args[0][0]
        assert created.nip == VALID_NIP
        assert created.name == "Firma Ręczna Sp. z o.o."
        assert created.source == "manual"
        assert created.country == "PL"
        assert created.cache_valid_until is not None
        assert created.lookup_last_status == "manual"
        assert result["source"] == "manual"
        assert result["nip"] == VALID_NIP
        audit.record.assert_called_once()
        assert audit.record.call_args.kwargs["event_type"] == "contractor.manual_create"

    def test_rejects_invalid_checksum(self):
        service, repo, *_ = _make_service()
        with pytest.raises(ValidationError, match="sumy kontrolnej"):
            service.create_manual(
                nip="1234567890",
                name="X",
                city="Y",
                postal_code="00-001",
                street="Ulica",
                building_no="1",
                apartment_no=None,
                actor=_actor(),
            )
        repo.add.assert_not_called()

    def test_rejects_duplicate_nip(self):
        service, repo, override_repo, *_ = _make_service()
        existing = MagicMock(spec=ContractorORM)
        existing.id = uuid4()
        existing.nip = VALID_NIP
        existing.name = "Istniejący"
        existing.source = "manual"
        existing.regon = None
        existing.krs = None
        existing.legal_form = None
        existing.street = "A"
        existing.building_no = "1"
        existing.apartment_no = None
        existing.postal_code = "00-001"
        existing.city = "Warszawa"
        existing.voivodeship = None
        existing.county = None
        existing.commune = None
        existing.country = "PL"
        existing.status = None
        existing.source_fetched_at = datetime.now(UTC)
        existing.cache_valid_until = datetime.now(UTC)
        existing.lookup_last_status = "manual"
        existing.lookup_last_error = None
        repo.get_by_nip.return_value = existing
        override_repo.get_active_by_contractor_id.return_value = None

        with pytest.raises(ConflictError, match="już istnieje"):
            service.create_manual(
                nip=VALID_NIP,
                name="Inna",
                city="Warszawa",
                postal_code="00-001",
                street="A",
                building_no="1",
                apartment_no=None,
                actor=_actor(),
            )

    def test_requires_street_or_building(self):
        service, repo, *_ = _make_service()
        repo.get_by_nip.return_value = None
        with pytest.raises(ValidationError, match="ulicę lub numer"):
            service.create_manual(
                nip=VALID_NIP,
                name="Firma",
                city="Bydgoszcz",
                postal_code="85-307",
                street=None,
                building_no=None,
                apartment_no=None,
                actor=_actor(),
            )


class TestManualRegonOverwriteProtection:
    def test_manual_cache_is_always_fresh_without_regon_call(self):
        regon_client = MagicMock()
        service, repo, override_repo, *_ = _make_service(regon_client)
        manual = MagicMock(spec=ContractorORM)
        manual.id = uuid4()
        manual.nip = VALID_NIP
        manual.name = "Ręczny"
        manual.source = "manual"
        manual.cache_valid_until = None  # nawet bez TTL
        manual.regon = None
        manual.krs = None
        manual.legal_form = None
        manual.street = "Kossaka"
        manual.building_no = "72"
        manual.apartment_no = None
        manual.postal_code = "85-307"
        manual.city = "Bydgoszcz"
        manual.voivodeship = None
        manual.county = None
        manual.commune = None
        manual.country = "PL"
        manual.status = None
        manual.source_fetched_at = datetime.now(UTC)
        manual.lookup_last_status = "manual"
        manual.lookup_last_error = None
        repo.get_by_nip.return_value = manual
        override_repo.get_active_by_contractor_id.return_value = None

        result = service.get_by_nip(VALID_NIP, _actor())

        regon_client.lookup_by_nip.assert_not_called()
        assert result["source"] == "manual"
        assert result["name"] == "Ręczny"

    def test_force_refresh_does_not_overwrite_manual_fields(self):
        regon_client = MagicMock()
        regon_client.lookup_by_nip.return_value = {
            "Nip": VALID_NIP,
            "Nazwa": "Z REGON — NIE NADPISUJ",
            "Miejscowosc": "Warszawa",
        }
        service, repo, override_repo, session, _, regon_mapper = _make_service(regon_client)
        manual = MagicMock(spec=ContractorORM)
        manual.id = uuid4()
        manual.nip = VALID_NIP
        manual.name = "Ręczny oryginał"
        manual.source = "manual"
        manual.cache_valid_until = None
        manual.regon = None
        manual.krs = None
        manual.legal_form = None
        manual.street = "Kossaka"
        manual.building_no = "72"
        manual.apartment_no = None
        manual.postal_code = "85-307"
        manual.city = "Bydgoszcz"
        manual.voivodeship = None
        manual.county = None
        manual.commune = None
        manual.country = "PL"
        manual.status = None
        manual.source_fetched_at = datetime.now(UTC)
        manual.lookup_last_status = "manual"
        manual.lookup_last_error = None
        repo.get_by_nip.return_value = manual
        override_repo.get_active_by_contractor_id.return_value = None
        session.refresh.side_effect = lambda obj: None

        result = service.get_by_nip(VALID_NIP, _actor(), force_refresh=True)

        regon_mapper.to_contractor_fields.assert_not_called()
        assert manual.name == "Ręczny oryginał"
        assert manual.source == "manual"
        assert manual.lookup_last_status == "regon_available_manual_kept"
        assert result["name"] == "Ręczny oryginał"
        assert result["source"] == "manual"

    def test_regon_outage_returns_existing_manual(self):
        regon_client = MagicMock()
        regon_client.lookup_by_nip.side_effect = ExternalServiceError("REGON timeout")
        service, repo, override_repo, session, *_ = _make_service(regon_client)
        manual = MagicMock(spec=ContractorORM)
        manual.id = uuid4()
        manual.nip = VALID_NIP
        manual.name = "Ręczny"
        manual.source = "manual"
        manual.cache_valid_until = None
        # force path by calling with force_refresh — but cache fresh for manual skips REGON
        # use force_refresh True to hit REGON path
        for field in (
            "regon", "krs", "legal_form", "street", "building_no", "apartment_no",
            "postal_code", "city", "voivodeship", "county", "commune", "country", "status",
            "source_fetched_at", "lookup_last_status", "lookup_last_error",
        ):
            if not hasattr(manual, field) or getattr(manual, field) is MagicMock:
                setattr(manual, field, None)
        manual.street = "A"
        manual.building_no = "1"
        manual.postal_code = "00-001"
        manual.city = "Warszawa"
        manual.country = "PL"
        manual.source_fetched_at = datetime.now(UTC)
        manual.lookup_last_status = "manual"
        manual.lookup_last_error = None
        repo.get_by_nip.return_value = manual
        override_repo.get_active_by_contractor_id.return_value = None
        session.refresh.side_effect = lambda obj: None

        result = service.get_by_nip(VALID_NIP, _actor(), force_refresh=True)

        assert result["name"] == "Ręczny"
        assert result["source"] == "manual"
        assert manual.lookup_last_status == "failed"
