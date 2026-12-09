from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field, field_validator


def _normalize_nip_digits(value: str) -> str:
    return "".join(character for character in str(value or "") if character.isdigit())


def _is_valid_nip_checksum(nip: str) -> bool:
    if len(nip) != 10 or not nip.isdigit():
        return False
    weights = [6, 5, 7, 2, 3, 4, 5, 6, 7]
    checksum = sum(int(digit) * weight for digit, weight in zip(nip[:9], weights, strict=True)) % 11
    if checksum == 10:
        return False
    return checksum == int(nip[9])


class ContractorManualCreateRequest(BaseModel):
    nip: str
    name: str = Field(min_length=1)
    city: str = Field(min_length=1)
    postal_code: str = Field(min_length=1)
    street: str | None = None
    building_no: str | None = None
    apartment_no: str | None = None
    country: str | None = "PL"

    @field_validator("nip")
    @classmethod
    def validate_nip(cls, value: str) -> str:
        normalized = _normalize_nip_digits(value)
        if len(normalized) != 10:
            raise ValueError("NIP musi składać się z 10 cyfr.")
        if not _is_valid_nip_checksum(normalized):
            raise ValueError("Nieprawidłowy numer NIP (błąd sumy kontrolnej).")
        return normalized

    @field_validator("name", "city", "postal_code")
    @classmethod
    def strip_required(cls, value: str) -> str:
        cleaned = (value or "").strip()
        if not cleaned:
            raise ValueError("Pole jest wymagane.")
        return cleaned

    @field_validator("street", "building_no", "apartment_no", "country", mode="before")
    @classmethod
    def empty_to_none(cls, value: object) -> object:
        if value is None:
            return None
        cleaned = str(value).strip()
        return cleaned or None


class ContractorOverrideRequest(BaseModel):
    name: str | None = None
    legal_form: str | None = None
    street: str | None = None
    building_no: str | None = None
    apartment_no: str | None = None
    postal_code: str | None = None
    city: str | None = None
    county: str | None = None
    commune: str | None = None
    voivodeship: str | None = None
    override_reason: str | None = None


class ContractorResponse(BaseModel):
    id: UUID
    nip: str
    regon: str | None = None
    krs: str | None = None
    name: str
    legal_form: str | None = None
    street: str | None = None
    building_no: str | None = None
    apartment_no: str | None = None
    postal_code: str | None = None
    city: str | None = None
    voivodeship: str | None = None
    county: str | None = None
    commune: str | None = None
    country: str | None = None
    status: str | None = None
    source: str
    source_fetched_at: datetime | None = None
    cache_valid_until: datetime | None = None
    lookup_last_status: str | None = None
    lookup_last_error: str | None = None
    has_override: bool
