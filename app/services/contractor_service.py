from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.exceptions import ConflictError, ExternalServiceError, NotFoundError, ValidationError
from app.core.security import AuthenticatedUser
from app.core.utils import to_uuid
from app.persistence.models.contractor import ContractorORM
from app.persistence.models.contractor_override import ContractorOverrideORM
from app.persistence.repositories.contractor_override_repository import ContractorOverrideRepository
from app.persistence.repositories.contractor_repository import ContractorRepository
from app.services.audit_service import AuditService

logger = logging.getLogger(__name__)


class ContractorService:
    def __init__(
        self,
        session: Session,
        contractor_repository: ContractorRepository,
        contractor_override_repository: ContractorOverrideRepository,
        audit_service: AuditService,
        regon_client,
        regon_mapper,
    ) -> None:
        self.session = session
        self.contractor_repository = contractor_repository
        self.contractor_override_repository = contractor_override_repository
        self.audit_service = audit_service
        self.regon_client = regon_client
        self.regon_mapper = regon_mapper

    def create_manual(self, nip: str, name: str, city: str, postal_code: str,
                       street: str | None, building_no: str | None,
                       apartment_no: str | None, actor: AuthenticatedUser,
                       country: str | None = "PL") -> dict:
        """Tworzy kontrahenta ręcznie (bez zapytania do REGON), source=manual.

        Poprawna suma kontrolna NIP nie stanowi dowodu istnienia podmiotu w KAS.
        """
        normalized_nip = self._normalize_nip(nip)
        self._validate_nip_or_raise(normalized_nip)

        cleaned_name = (name or "").strip()
        cleaned_city = (city or "").strip()
        cleaned_postal = (postal_code or "").strip()
        cleaned_street = (street or "").strip() or None
        cleaned_building = (building_no or "").strip() or None
        cleaned_apartment = (apartment_no or "").strip() or None
        cleaned_country = ((country or "PL").strip() or "PL")

        if not cleaned_name:
            raise ValidationError("Nazwa kontrahenta jest wymagana.")
        if not cleaned_city:
            raise ValidationError("Miejscowość jest wymagana.")
        if not cleaned_postal:
            raise ValidationError("Kod pocztowy jest wymagany.")
        if not cleaned_street and not cleaned_building:
            raise ValidationError("Podaj ulicę lub numer budynku.")

        existing = self.contractor_repository.get_by_nip(normalized_nip)
        if existing is not None:
            raise ConflictError(
                f"Kontrahent o NIP {normalized_nip} już istnieje w bazie IFG."
            )

        now = datetime.now(UTC)
        contractor = ContractorORM(
            nip=normalized_nip,
            name=cleaned_name,
            city=cleaned_city,
            postal_code=cleaned_postal,
            street=cleaned_street,
            building_no=cleaned_building,
            apartment_no=cleaned_apartment,
            country=cleaned_country,
            source="manual",
            source_fetched_at=now,
            # Ręczny wpis nie wygasa — REGON nie nadpisuje go automatycznie.
            cache_valid_until=now + timedelta(days=3650),
            lookup_last_status="manual",
            lookup_last_error=None,
        )
        self.contractor_repository.add(contractor)
        self.audit_service.record(
            actor_user_id=actor.user_id,
            actor_role=actor.role,
            event_type="contractor.manual_create",
            entity_type="contractor",
            entity_id=str(contractor.id),
            metadata={"nip": normalized_nip, "source": "manual"},
        )
        self.session.commit()
        self.session.refresh(contractor)
        return self._build_response(contractor, None)

    def get_by_nip(self, nip: str, actor: AuthenticatedUser, force_refresh: bool = False) -> dict:
        normalized_nip = self._normalize_nip(nip)
        self._validate_nip(normalized_nip)

        contractor = self.contractor_repository.get_by_nip(normalized_nip)
        active_override = None
        if contractor is not None:
            active_override = self.contractor_override_repository.get_active_by_contractor_id(contractor.id)

        if contractor is not None and not force_refresh and self._is_cache_fresh(contractor):
            logger.info(
                "contractor.lookup cache_hit: nip=%s force_refresh=%s source=%s",
                normalized_nip,
                force_refresh,
                contractor.source,
            )
            return self._build_response(contractor, active_override)

        logger.info(
            "contractor.lookup regon_fetch: nip=%s force_refresh=%s local_exists=%s source=%s",
            normalized_nip,
            force_refresh,
            contractor is not None,
            getattr(contractor, "source", None),
        )

        try:
            lookup_result = self.regon_client.lookup_by_nip(normalized_nip)
        except ExternalServiceError as exc:
            logger.warning(
                "contractor.lookup regon_error: nip=%s force_refresh=%s local_exists=%s error=%s",
                normalized_nip,
                force_refresh,
                contractor is not None,
                exc.message,
            )
            if contractor is None:
                raise

            contractor.lookup_last_status = "failed"
            contractor.lookup_last_error = str(exc)
            self.contractor_repository.save(contractor)
            self.session.commit()
            self.session.refresh(contractor)
            return self._build_response(contractor, active_override)

        if lookup_result is None:
            if contractor is not None:
                contractor.lookup_last_status = "not_found"
                contractor.lookup_last_error = None
                self.contractor_repository.save(contractor)
                self.session.commit()
                self.session.refresh(contractor)
                return self._build_response(contractor, active_override)

            logger.info(
                "contractor.lookup not_found: nip=%s reason=regon_empty local_exists=false",
                normalized_nip,
            )
            raise NotFoundError(
                f"Nie znaleziono kontrahenta dla NIP {normalized_nip} "
                "w bazie lokalnej ani w REGON."
            )

        # Ręcznie dodany kontrahent: REGON nie nadpisuje danych (nawet przy force_refresh).
        if contractor is not None and contractor.source == "manual":
            contractor.lookup_last_status = "regon_available_manual_kept"
            contractor.lookup_last_error = None
            self.contractor_repository.save(contractor)
            self.session.commit()
            self.session.refresh(contractor)
            logger.info(
                "contractor.lookup manual_protected: nip=%s force_refresh=%s",
                normalized_nip,
                force_refresh,
            )
            return self._build_response(contractor, active_override)

        contractor = self._upsert_from_regon(contractor=contractor, lookup_result=lookup_result)
        active_override = self.contractor_override_repository.get_active_by_contractor_id(contractor.id)
        self.audit_service.record(
            actor_user_id=actor.user_id,
            actor_role=actor.role,
            event_type="contractor.regon_sync",
            entity_type="contractor",
            entity_id=str(contractor.id),
            metadata={"nip": normalized_nip, "force_refresh": force_refresh},
        )
        self.session.commit()
        self.session.refresh(contractor)
        return self._build_response(contractor, active_override)

    def update_override(self, contractor_id: UUID, override_data: dict, actor: AuthenticatedUser) -> dict:
        contractor = self.contractor_repository.get_by_id(contractor_id)
        if contractor is None:
            raise NotFoundError("Nie znaleziono kontrahenta.")

        active_override = self.contractor_override_repository.get_active_by_contractor_id(contractor_id)
        before = self._override_snapshot(active_override)

        if active_override is None:
            active_override = ContractorOverrideORM(contractor_id=contractor_id, created_by=to_uuid(actor.user_id))
            for field_name, value in override_data.items():
                setattr(active_override, field_name, value)
            self.contractor_override_repository.add(active_override)
        else:
            for field_name, value in override_data.items():
                setattr(active_override, field_name, value)
            self.contractor_override_repository.save(active_override)

        self.audit_service.record(
            actor_user_id=actor.user_id,
            actor_role=actor.role,
            event_type="contractor.override_updated",
            entity_type="contractor",
            entity_id=str(contractor.id),
            before=before,
            after=self._override_snapshot(active_override),
        )
        self.session.commit()
        self.session.refresh(active_override)
        return self._build_response(contractor, active_override)

    def _upsert_from_regon(self, contractor: ContractorORM | None, lookup_result: dict) -> ContractorORM:
        mapped_data = self.regon_mapper.to_contractor_fields(
            lookup_result,
            fetched_at=datetime.now(UTC),
            cache_ttl_days=settings.contractor_cache_ttl_days,
        )

        if contractor is None:
            contractor = ContractorORM(**mapped_data)
            self.contractor_repository.add(contractor)
            return contractor

        for field_name, value in mapped_data.items():
            setattr(contractor, field_name, value)
        self.contractor_repository.save(contractor)
        return contractor

    def _build_response(self, contractor: ContractorORM, active_override: ContractorOverrideORM | None) -> dict:
        response = {
            "id": contractor.id,
            "nip": contractor.nip,
            "regon": contractor.regon,
            "krs": contractor.krs,
            "name": contractor.name,
            "legal_form": contractor.legal_form,
            "street": contractor.street,
            "building_no": contractor.building_no,
            "apartment_no": contractor.apartment_no,
            "postal_code": contractor.postal_code,
            "city": contractor.city,
            "voivodeship": contractor.voivodeship,
            "county": contractor.county,
            "commune": contractor.commune,
            "country": contractor.country,
            "status": contractor.status,
            "source": contractor.source,
            "source_fetched_at": contractor.source_fetched_at,
            "cache_valid_until": contractor.cache_valid_until,
            "lookup_last_status": contractor.lookup_last_status,
            "lookup_last_error": contractor.lookup_last_error,
            "has_override": active_override is not None,
        }

        if active_override is None:
            return response

        for field_name in (
            "name",
            "legal_form",
            "street",
            "building_no",
            "apartment_no",
            "postal_code",
            "city",
            "county",
            "commune",
            "voivodeship",
        ):
            override_value = getattr(active_override, field_name)
            # is not None: ręczna korekta ma pierwszeństwo także gdy REGON później wróci pusty
            if override_value is not None:
                response[field_name] = override_value

        response["source"] = "regon_with_override" if contractor.source == "regon" else contractor.source
        return response

    @staticmethod
    def _normalize_nip(nip: str) -> str:
        return "".join(character for character in nip if character.isdigit())

    @classmethod
    def _validate_nip_or_raise(cls, nip: str) -> None:
        """Walidacja formalna NIP — ValidationError (dla create / API create)."""
        if len(nip) != 10 or not nip.isdigit():
            raise ValidationError("Nieprawidłowy format NIP.")

        weights = [6, 5, 7, 2, 3, 4, 5, 6, 7]
        checksum = sum(int(digit) * weight for digit, weight in zip(nip[:9], weights, strict=True)) % 11
        if checksum == 10 or checksum != int(nip[9]):
            raise ValidationError("Nieprawidłowy numer NIP (błąd sumy kontrolnej).")

    @classmethod
    def _validate_nip(cls, nip: str) -> None:
        """Walidacja NIP na ścieżce lookup — NotFoundError (kompatybilność API)."""
        try:
            cls._validate_nip_or_raise(nip)
        except ValidationError as exc:
            raise NotFoundError(str(exc.message)) from exc

    @staticmethod
    def _is_cache_fresh(contractor: ContractorORM) -> bool:
        if contractor.source == "manual":
            return True
        return contractor.cache_valid_until is not None and contractor.cache_valid_until >= datetime.now(UTC)

    @staticmethod
    def _override_snapshot(active_override: ContractorOverrideORM | None) -> dict | None:
        if active_override is None:
            return None

        return {
            "name": active_override.name,
            "legal_form": active_override.legal_form,
            "street": active_override.street,
            "building_no": active_override.building_no,
            "apartment_no": active_override.apartment_no,
            "postal_code": active_override.postal_code,
            "city": active_override.city,
            "county": active_override.county,
            "commune": active_override.commune,
            "voivodeship": active_override.voivodeship,
            "override_reason": active_override.override_reason,
            "is_active": active_override.is_active,
        }

