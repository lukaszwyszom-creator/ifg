"""Ograniczony backfill brakującego XML zakupów.

Domyślnie tylko liczy braki per faktura. `archived_rows` nie włącza wizualizacji.
`--apply` pobiera XML już dostępnym, autoryzowanym API i nie uruchamia importu
księgowego ani wysyłki do KSeF. `--render` składa PDF już zarchiwizowanych
faktur i nie pobiera XML.

  python -m app.services.ksef_source_backfill --limit 20
  python -m app.services.ksef_source_backfill --apply --limit 20
  python -m app.services.ksef_source_backfill --render --limit 20
"""

from __future__ import annotations

import argparse
import json

from app.core.config import settings
from app.core.security import AuthenticatedUser
from app.integrations.ksef.auth import KSeFAuthProvider
from app.integrations.ksef.client import KSeFClient, RetryConfig
from app.persistence.db import session_scope
from app.persistence.repositories.audit_repository import AuditRepository
from app.persistence.repositories.invoice_repository import InvoiceRepository
from app.persistence.repositories.ksef_source_document_repository import (
    empty_coverage,
)
from app.persistence.repositories.transmission_repository import TransmissionRepository
from app.services.audit_service import AuditService
from app.services.ksef_session_service import KSeFSessionService
from app.services.ksef_source_archive import KSeFSourceArchiveService
from app.services.ksef_source_pdf import reconcile_archived_pdfs
from app.services.ksef_source_xml import normalize_nip
from app.services.ksef_transmission_journal_service import (
    KSeFTransmissionJournalService,
)


def coverage(context_nip: str) -> dict[str, int]:
    nip = normalize_nip(context_nip)
    if not nip:
        return empty_coverage()
    with session_scope() as db:
        return KSeFSourceArchiveService(db).coverage(nip)


def apply_backfill(*, context_nip: str, limit: int) -> dict:
    nip = normalize_nip(context_nip)
    with session_scope() as db:
        journal = KSeFTransmissionJournalService(
            session=db,
            transmission_repository=TransmissionRepository(db),
        )
        service = KSeFSessionService(
            session=db,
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
            audit_service=AuditService(
                session=db, audit_repository=AuditRepository(db)
            ),
            invoice_repository=InvoiceRepository(db),
            journal_service=journal,
        )
        auth = service.purchase_auth.ensure_purchase_auth(nip)
        archive = KSeFSourceArchiveService(db)
        return archive.backfill_missing(
            context_nip=nip,
            download_xml=lambda number: service.ksef_client.get_purchase_invoice_xml(
                auth.access_token,
                number,
            ),
            limit=limit,
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Backfill XML źródłowego KSeF dla zakupów"
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Pobierz brakujące XML (domyślnie sam raport)",
    )
    parser.add_argument(
        "--render",
        action="store_true",
        help="Złóż PDF już zarchiwizowanych faktur. Nie pobiera XML.",
    )
    parser.add_argument("--limit", type=int, default=20)
    parser.add_argument("--nip", default=None)
    args = parser.parse_args(argv)
    nip = normalize_nip(args.nip or settings.seller_nip)
    if not nip:
        print(json.dumps({"error": "missing_context_nip"}))
        return 2
    if args.apply and args.render:
        print(json.dumps({"error": "apply_and_render_are_separate"}))
        return 2
    if args.render:
        _print_render(nip, args.limit)
        return 0
    if not args.apply:
        _print_coverage(nip)
        return 0
    result = apply_backfill(context_nip=nip, limit=args.limit)
    public = {key: value for key, value in result.items() if key != "context_nip"}
    public["mode"] = "apply"
    public["activation_ready"] = False
    print(json.dumps(public))
    return 0


def _print_coverage(nip: str) -> None:
    report = coverage(nip)
    report["mode"] = "dry-run"
    report["activation_ready"] = False
    print(json.dumps(report))


def _print_render(nip: str, limit: int) -> None:
    with session_scope() as db:
        report = reconcile_archived_pdfs(
            db,
            actor=AuthenticatedUser(
                user_id="ksef-source-reconcile",
                username="reconcile",
                role="operator",
            ),
            company_nip=nip,
            environment=settings.ksef_environment,
            limit=max(1, min(int(limit), 500)),
        )
    report["mode"] = "render"
    report["activation_ready"] = _activation_ready(report)
    print(json.dumps(report))


def _activation_ready(report: dict) -> bool:
    pending = report.get("render_pending", 0)
    blockers = (
        report.get("missing", 0)
        + report.get("unlinked", 0)
        + report.get("ambiguous", 0)
        + report.get("invalid", 0)
        + report.get("orphan", 0)
        + report.get("render_failed", 0)
        + pending
    )
    eligible = report.get("eligible", 0)
    return bool(
        eligible > 0
        and report.get("ready") == eligible
        and report.get("render_checked") == eligible
        and blockers == 0
    )


if __name__ == "__main__":
    raise SystemExit(main())
