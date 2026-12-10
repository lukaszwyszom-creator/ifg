"""invoice batch import tables + invoices.import_batch_id

Revision ID: t0u1v2w3x4y5
Revises: s9t0u1v2w3x4
Create Date: 2026-12-10

GWO-IFG-BATCH-INVOICE-IMPORT-0001
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "t0u1v2w3x4y5"
down_revision = "s9t0u1v2w3x4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "invoice_import_profiles",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("is_default", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("column_map_json", postgresql.JSONB(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index("ix_invoice_import_profiles_name", "invoice_import_profiles", ["name"])

    op.create_table(
        "invoice_import_batches",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("public_id", sa.String(64), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("filename", sa.String(512), nullable=False),
        sa.Column("file_sha256", sa.String(64), nullable=False),
        sa.Column("sheet_name", sa.String(256), nullable=True),
        sa.Column("detected_format", sa.String(16), nullable=False),
        sa.Column("profile_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("invoice_import_profiles.id"), nullable=True),
        sa.Column("column_map_json", postgresql.JSONB(), nullable=False),
        sa.Column("series_params_json", postgresql.JSONB(), nullable=False),
        sa.Column("validation_summary_json", postgresql.JSONB(), nullable=True),
        sa.Column("commit_summary_json", postgresql.JSONB(), nullable=True),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("committed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.UniqueConstraint("public_id", name="uq_invoice_import_batches_public_id"),
    )
    op.create_index("ix_invoice_import_batches_file_sha256", "invoice_import_batches", ["file_sha256"])
    op.create_index("ix_invoice_import_batches_status", "invoice_import_batches", ["status"])
    op.create_index("ix_invoice_import_batches_created_at", "invoice_import_batches", ["created_at"])

    op.create_table(
        "invoice_import_rows",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "batch_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("invoice_import_batches.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("source_row_number", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("included", sa.Boolean(), nullable=False, server_default="true"),
        sa.Column("merge_group_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("locality", sa.String(255), nullable=True),
        sa.Column("contractor_name", sa.String(512), nullable=True),
        sa.Column("nip", sa.String(32), nullable=True),
        sa.Column("quantity", sa.Numeric(18, 4), nullable=True),
        sa.Column("excel_gross", sa.Numeric(18, 2), nullable=True),
        sa.Column("computed_gross", sa.Numeric(18, 2), nullable=True),
        sa.Column("computed_net", sa.Numeric(18, 2), nullable=True),
        sa.Column("computed_vat", sa.Numeric(18, 2), nullable=True),
        sa.Column("payment_raw", sa.String(255), nullable=True),
        sa.Column("payment_method", sa.String(16), nullable=True),
        sa.Column("due_date", sa.Date(), nullable=True),
        sa.Column("amount_paid", sa.Numeric(18, 2), nullable=True),
        sa.Column("excel_balance", sa.Numeric(18, 2), nullable=True),
        sa.Column("notes", sa.String(1024), nullable=True),
        sa.Column("fv_mark", sa.String(64), nullable=True),
        sa.Column("buyer_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("contractors.id"), nullable=True),
        sa.Column("invoice_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("invoices.id"), nullable=True),
        sa.Column("validation_messages_json", postgresql.JSONB(), nullable=True),
        sa.Column("raw_json", postgresql.JSONB(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index("ix_invoice_import_rows_batch_id", "invoice_import_rows", ["batch_id"])
    op.create_index("ix_invoice_import_rows_status", "invoice_import_rows", ["status"])
    op.create_index("ix_invoice_import_rows_merge_group", "invoice_import_rows", ["merge_group_id"])

    op.add_column(
        "invoices",
        sa.Column(
            "import_batch_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("invoice_import_batches.id"),
            nullable=True,
        ),
    )
    op.create_index("ix_invoices_import_batch_id", "invoices", ["import_batch_id"])


def downgrade() -> None:
    op.drop_index("ix_invoices_import_batch_id", table_name="invoices")
    op.drop_column("invoices", "import_batch_id")
    op.drop_table("invoice_import_rows")
    op.drop_table("invoice_import_batches")
    op.drop_table("invoice_import_profiles")
