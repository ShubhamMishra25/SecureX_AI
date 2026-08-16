"""initial entity registry schema

Revision ID: 0001
Revises:
Create Date: 2026-08-15
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0001"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "canonical_entities",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("entity_type", sa.String(length=50), nullable=False),
        sa.Column("confidence_score", sa.Float(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_canonical_entities_tenant_id", "canonical_entities", ["tenant_id"])

    op.create_table(
        "entity_aliases",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("canonical_entity_id", sa.String(length=36), nullable=False),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("raw_text", sa.String(length=500), nullable=False),
        sa.Column("normalized_text", sa.String(length=500), nullable=False),
        sa.Column("source_document_id", sa.String(length=36), nullable=True),
        sa.Column("confidence_score", sa.Float(), nullable=False),
        sa.ForeignKeyConstraint(["canonical_entity_id"], ["canonical_entities.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("idx_alias_normalized", "entity_aliases", ["tenant_id", "normalized_text"])

    op.create_table(
        "pseudonym_mappings",
        sa.Column("canonical_entity_id", sa.String(length=36), nullable=False),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("pseudonym", sa.String(length=100), nullable=False),
        sa.Column("reversible", sa.Boolean(), nullable=False),
        sa.Column("encrypted_original", sa.LargeBinary(), nullable=True),
        sa.ForeignKeyConstraint(["canonical_entity_id"], ["canonical_entities.id"]),
        sa.PrimaryKeyConstraint("canonical_entity_id"),
    )
    op.create_index("idx_pseudonym_tenant", "pseudonym_mappings", ["tenant_id", "pseudonym"], unique=True)

    op.create_table(
        "entity_document_links",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("canonical_entity_id", sa.String(length=36), nullable=False),
        sa.Column("document_id", sa.String(length=36), nullable=False),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("mention_count", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["canonical_entity_id"], ["canonical_entities.id"]),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_table(
        "alias_review_queue",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("candidate_text", sa.String(length=500), nullable=False),
        sa.Column("matched_canonical_id", sa.String(length=36), nullable=True),
        sa.Column("confidence", sa.Float(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("reviewer", sa.String(length=100), nullable=True),
        sa.ForeignKeyConstraint(["matched_canonical_id"], ["canonical_entities.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_alias_review_queue_tenant_id", "alias_review_queue", ["tenant_id"])


def downgrade() -> None:
    op.drop_table("alias_review_queue")
    op.drop_table("entity_document_links")
    op.drop_table("pseudonym_mappings")
    op.drop_table("entity_aliases")
    op.drop_table("canonical_entities")
