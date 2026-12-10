from collections.abc import Generator
from typing import Annotated

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.exceptions import UnauthorizedError
from app.core.security import AuthenticatedUser
from app.integrations.ksef.auth import KSeFAuthProvider
from app.integrations.ksef.client import KSeFClient, RetryConfig
from app.integrations.regon.client import RegonClient
from app.integrations.regon.mapper import RegonMapper
from app.persistence.db import get_session
from app.persistence.repositories.app_settings_repository import AppSettingsRepository
from app.persistence.repositories.audit_repository import AuditRepository
from app.persistence.repositories.bank_transaction_repository import BankTransactionRepository
from app.persistence.repositories.contractor_override_repository import ContractorOverrideRepository
from app.persistence.repositories.contractor_repository import ContractorRepository
from app.persistence.repositories.idempotency_repository import IdempotencyRepository
from app.persistence.repositories.invoice_repository import InvoiceRepository
from app.persistence.repositories.job_repository import JobRepository
from app.persistence.repositories.ksef_sync_state_repository import KSeFSyncStateRepository
from app.persistence.repositories.payment_allocation_repository import PaymentAllocationRepository
from app.persistence.repositories.stock_repository import StockRepository
from app.persistence.repositories.transmission_repository import TransmissionRepository
from app.persistence.repositories.user_repository import UserRepository
from app.services.audit_service import AuditService
from app.services.auth_service import AuthService
from app.services.contractor_service import ContractorService
from app.services.idempotency_service import IdempotencyService
from app.services.invoice_service import InvoiceService
from app.services.ksef_session_service import KSeFSessionService
from app.services.ksef_transmission_journal_service import KSeFTransmissionJournalService
from app.services.ksef_sync_service import KSeFSyncService
from app.services.payment_service import PaymentService
from app.services.settings_service import SettingsService
from app.services.stock_service import StockService
from app.services.transmission_service import TransmissionService
from app.persistence.repositories.inventory_layer_repository import InventoryLayerRepository
from app.persistence.repositories.warehouse_document_repository import WarehouseDocumentRepository
from app.persistence.repositories.warehouse_item_repository import WarehouseItemRepository
from app.services.warehouse_document_service import WarehouseDocumentService
from app.services.warehouse_item_service import WarehouseItemService


http_bearer = HTTPBearer(auto_error=False)


def get_db_session() -> Generator[Session, None, None]:
    yield from get_session()


def get_settings_service(
    session: Annotated[Session, Depends(get_db_session)],
) -> SettingsService:
    return SettingsService(
        session=session,
        repository=AppSettingsRepository(session),
    )


def get_audit_service(session: Annotated[Session, Depends(get_db_session)]) -> AuditService:
    return AuditService(session=session, audit_repository=AuditRepository(session))


def get_auth_service(session: Annotated[Session, Depends(get_db_session)]) -> AuthService:
    return AuthService(session=session, user_repository=UserRepository(session))


def get_contractor_service(
    session: Annotated[Session, Depends(get_db_session)],
    audit_service: Annotated[AuditService, Depends(get_audit_service)],
) -> ContractorService:
    return ContractorService(
        session=session,
        contractor_repository=ContractorRepository(session),
        contractor_override_repository=ContractorOverrideRepository(session),
        audit_service=audit_service,
        regon_client=RegonClient(
            api_key=settings.regon_api_key,
            environment=settings.regon_environment,
            timeout_seconds=settings.request_timeout_seconds,
            wsdl_test=settings.regon_wsdl_test,
            wsdl_production=settings.regon_wsdl_production,
        ),
        regon_mapper=RegonMapper(),
    )


def get_invoice_service(
    session: Annotated[Session, Depends(get_db_session)],
    audit_service: Annotated[AuditService, Depends(get_audit_service)],
    settings_service: Annotated[SettingsService, Depends(get_settings_service)],
) -> InvoiceService:
    return InvoiceService(
        session=session,
        invoice_repository=InvoiceRepository(session),
        contractor_repository=ContractorRepository(session),
        contractor_override_repository=ContractorOverrideRepository(session),
        audit_service=audit_service,
        stock_service=StockService(
            session=session,
            stock_repository=StockRepository(session),
        ),
        payment_allocation_repository=PaymentAllocationRepository(session),
        settings_service=settings_service,
    )


def get_idempotency_service(
    session: Annotated[Session, Depends(get_db_session)],
) -> IdempotencyService:
    return IdempotencyService(
        session=session,
        idempotency_repository=IdempotencyRepository(session),
    )


def get_ksef_client() -> KSeFClient:
    return KSeFClient(
        environment=settings.ksef_environment,
        timeout_seconds=settings.ksef_timeout_seconds,
        retry_config=RetryConfig(),
    )


def get_ksef_transmission_journal_service(
    session: Annotated[Session, Depends(get_db_session)],
) -> KSeFTransmissionJournalService:
    return KSeFTransmissionJournalService(
        session=session,
        transmission_repository=TransmissionRepository(session),
    )


def get_ksef_session_service(
    session: Annotated[Session, Depends(get_db_session)],
    audit_service: Annotated[AuditService, Depends(get_audit_service)],
    journal_service: Annotated[
        KSeFTransmissionJournalService, Depends(get_ksef_transmission_journal_service)
    ],
) -> KSeFSessionService:
    return KSeFSessionService(
        session=session,
        auth_provider=KSeFAuthProvider(
            environment=settings.ksef_environment,
            timeout_seconds=settings.ksef_timeout_seconds,
            auth_redeem_timeout_seconds=settings.ksef_auth_redeem_timeout_seconds,
        ),
        ksef_client=KSeFClient(
            environment=settings.ksef_environment,
            timeout_seconds=settings.ksef_timeout_seconds,
            retry_config=RetryConfig(),
        ),
        audit_service=audit_service,
        invoice_repository=InvoiceRepository(session),
        journal_service=journal_service,
    )


def get_ksef_sync_service(
    session: Annotated[Session, Depends(get_db_session)],
    ksef_session_service: Annotated[KSeFSessionService, Depends(get_ksef_session_service)],
) -> KSeFSyncService:
    return KSeFSyncService(
        session=session,
        sync_state_repository=KSeFSyncStateRepository(session),
        settings_repository=AppSettingsRepository(session),
        ksef_session_service=ksef_session_service,
    )


def get_transmission_service(
    session: Annotated[Session, Depends(get_db_session)],
    audit_service: Annotated[AuditService, Depends(get_audit_service)],
    ksef_session_service: Annotated[KSeFSessionService, Depends(get_ksef_session_service)],
    settings_service: Annotated[SettingsService, Depends(get_settings_service)],
    invoice_service: Annotated[InvoiceService, Depends(get_invoice_service)],
    journal_service: Annotated[
        KSeFTransmissionJournalService, Depends(get_ksef_transmission_journal_service)
    ],
) -> TransmissionService:
    return TransmissionService(
        session=session,
        transmission_repository=TransmissionRepository(session),
        invoice_repository=InvoiceRepository(session),
        job_repository=JobRepository(session),
        audit_service=audit_service,
        ksef_session_service=ksef_session_service,
        settings_service=settings_service,
        invoice_service=invoice_service,
        journal_service=journal_service,
    )


def get_payment_service(
    session: Annotated[Session, Depends(get_db_session)],
    audit_service: Annotated[AuditService, Depends(get_audit_service)],
) -> PaymentService:
    return PaymentService(
        session=session,
        bank_transaction_repository=BankTransactionRepository(session),
        allocation_repository=PaymentAllocationRepository(session),
        invoice_repository=InvoiceRepository(session),
        audit_service=audit_service,
    )


def get_invoice_batch_import_service(
    session: Annotated[Session, Depends(get_db_session)],
    invoice_service: Annotated[InvoiceService, Depends(get_invoice_service)],
    payment_service: Annotated[PaymentService, Depends(get_payment_service)],
    contractor_service: Annotated[ContractorService, Depends(get_contractor_service)],
) -> "BatchImportService":
    from app.services.batch_import.batch_import_service import BatchImportService

    return BatchImportService(
        session=session,
        invoice_service=invoice_service,
        payment_service=payment_service,
        contractor_service=contractor_service,
    )


def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(http_bearer)],
    auth_service: Annotated[AuthService, Depends(get_auth_service)],
) -> AuthenticatedUser:
    if credentials is None:
        raise UnauthorizedError("Brak tokenu dostepu.")

    return auth_service.get_authenticated_user(credentials.credentials)


def get_stock_service(
    session: Annotated[Session, Depends(get_db_session)],
) -> StockService:
    return StockService(
        session=session,
        stock_repository=StockRepository(session),
    )


def get_warehouse_item_service(
    session: Annotated[Session, Depends(get_db_session)],
) -> WarehouseItemService:
    return WarehouseItemService(
        session=session,
        repository=WarehouseItemRepository(session),
    )


def get_warehouse_document_service(
    session: Annotated[Session, Depends(get_db_session)],
) -> WarehouseDocumentService:
    return WarehouseDocumentService(
        session=session,
        doc_repo=WarehouseDocumentRepository(session),
        layer_repo=InventoryLayerRepository(session),
    )

