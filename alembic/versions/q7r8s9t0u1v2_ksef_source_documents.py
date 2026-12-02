"""ksef_source_documents

Addytywne archiwum niezmienionych bajtów XML faktur zakupowych z KSeF.
Nie modyfikuje invoices, transmissions ani rozrachunków.

Revision ID: q7r8s9t0u1v2
Revises: p6q7r8s9t0u1
Create Date: 2026-12-02 00:00:00.000000
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "q7r8s9t0u1v2"
down_revision = "p6q7r8s9t0u1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "ksef_source_documents",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("invoice_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("context_nip", sa.String(length=10), nullable=False),
        sa.Column("ksef_number", sa.String(length=64), nullable=False),
        sa.Column("xml_content", sa.LargeBinary(), nullable=False),
        sa.Column("xml_sha256", sa.String(length=64), nullable=False),
        sa.Column("schema_version", sa.String(length=32), nullable=False),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("source", sa.String(length=16), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["invoice_id"], ["invoices.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "context_nip", "ksef_number", name="uq_ksef_source_documents_nip_number"
        ),
        sa.UniqueConstraint("invoice_id", name="uq_ksef_source_documents_invoice_id"),
    )
    op.create_index(
        "ix_ksef_source_documents_ksef_number", "ksef_source_documents", ["ksef_number"]
    )
    op.create_index(
        "ix_ksef_source_documents_xml_sha256", "ksef_source_documents", ["xml_sha256"]
    )


def downgrade() -> None:
    op.drop_index(
        "ix_ksef_source_documents_xml_sha256", table_name="ksef_source_documents"
    )
    op.drop_index(
        "ix_ksef_source_documents_ksef_number", table_name="ksef_source_documents"
    )
    op.drop_table("ksef_source_documents")
