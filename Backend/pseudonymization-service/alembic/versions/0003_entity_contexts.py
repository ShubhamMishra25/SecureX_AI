"""add entity contexts table

Revision ID: 0003
Revises: 0002
Create Date: 2026-08-15
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0003"
down_revision: Union[str, None] = "0002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "entity_contexts",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("canonical_entity_id", sa.String(length=36), nullable=False),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("context_text", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["canonical_entity_id"], ["canonical_entities.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_entity_contexts_canonical_entity_id", "entity_contexts", ["canonical_entity_id"])
    op.create_index("ix_entity_contexts_tenant_id", "entity_contexts", ["tenant_id"])


def downgrade() -> None:
    op.drop_table("entity_contexts")