"""market_history: production 1-minute candles for strategy research (0050).

Revision ID: 0006
Revises: 0005
"""

from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        create table research.market_candle (
            symbol    text not null,
            open_time timestamptz not null,
            open      numeric not null,
            high      numeric not null,
            low       numeric not null,
            close     numeric not null,
            volume    numeric not null,
            primary key (symbol, open_time)
        )
        """
    )


def downgrade() -> None:
    op.execute("drop table research.market_candle")
