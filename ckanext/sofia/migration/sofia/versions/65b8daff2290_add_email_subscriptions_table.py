"""Add email subscriptions table

Revision ID: 65b8daff2290
Revises:
Create Date: 2026-11-09 08:25:41.080169

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '65b8daff2290'
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "sofia_subscription",
        sa.Column("id", sa.UnicodeText, primary_key=True),
        sa.Column("user_id", sa.UnicodeText,
                  sa.ForeignKey("user.id", ondelete="CASCADE"), nullable=False),
        # group, organization, tag or access_level
        sa.Column("filter_type", sa.UnicodeText, nullable=False),
        sa.Column("filter_value", sa.UnicodeText, nullable=False),
        sa.Column("created", sa.DateTime, nullable=False),
        sa.UniqueConstraint("user_id", "filter_type", "filter_value",
                            name="sofia_subscription_unique"),
    )
    op.create_index("idx_sofia_subscription_filter", "sofia_subscription",
                    ["filter_type", "filter_value"])


def downgrade():
    op.drop_index("idx_sofia_subscription_filter", table_name="sofia_subscription")
    op.drop_table("sofia_subscription")
