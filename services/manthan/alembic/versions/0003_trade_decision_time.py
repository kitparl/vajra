"""backtest_trade.decision_time: open time of the candle on which the strategy decided to enter.

Nullable: runs stored before this revision have no decision time.

Revision ID: 0003
Revises: 0002
"""

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("alter table research.backtest_trade add column decision_time timestamptz")


def downgrade() -> None:
    op.execute("alter table research.backtest_trade drop column decision_time")
