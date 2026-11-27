"""Persist per-source activation overrides."""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("sources", sa.Column("enabled", sa.Boolean()))
    op.add_column("sources", sa.Column("retry_at", sa.DateTime(timezone=True)))


def downgrade():
    op.drop_column("sources", "retry_at")
    op.drop_column("sources", "enabled")
